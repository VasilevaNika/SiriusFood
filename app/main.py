"""
Точка входа приложения: инициализация FastAPI и подключение модулей.
Схема базы данных создаётся и меняется миграциями Alembic: alembic upgrade head.
"""
import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.core.observability import configure, observe_request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, settings
from app.modules.auth.router import router as auth_router
from app.modules.users.router import router as users_router
from app.modules.loyalty.router import router as loyalty_router
from app.modules.menu.router import router as menu_router
from app.modules.orders.router import kitchen_router, router as orders_router
from app.modules.delivery.grpc_client import GrpcDeliveryGateway
from app.modules.delivery.router import router as delivery_router
from app.modules.tracking.router import router as tracking_router
from app.modules.tracking.subscriptions import OrderSubscriptions
from app.modules.menu.dependencies import warm_up_menu_cache


def create_app(config: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(instance: FastAPI):
        configure("sirius-api")
        # Cache warm-up (ЛР № 4): меню попадает в Redis до первого запроса.
        if config.CACHE_ENABLED and config.CACHE_WARMUP:
            await run_in_threadpool(warm_up_menu_cache)
        # Клиент микросервиса доставки (ЛР № 6): один канал HTTP/2 на всё приложение.
        # Подключение ленивое — монолит стартует, даже если микросервис ещё не запущен.
        instance.state.delivery_gateway = GrpcDeliveryGateway.from_settings()
        instance.state.checkout_slots = asyncio.Semaphore(8)
        instance.state.order_subscriptions = OrderSubscriptions(config.REDIS_URL)
        subscriber = asyncio.create_task(instance.state.order_subscriptions.run())
        try:
            yield
        finally:
            subscriber.cancel()
            await asyncio.gather(subscriber, return_exceptions=True)
            await instance.state.delivery_gateway.close()

    # Secure by Default: в продакшене (DEBUG=False) Swagger, ReDoc и схема OpenAPI
    # выключены — они подробно раскрывают структуру API.
    application = FastAPI(
        title="Sirius.Food API",
        lifespan=lifespan,
        docs_url="/docs" if config.DEBUG else None,
        redoc_url=None,
        openapi_url="/openapi.json" if config.DEBUG else None,
    )

    @application.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    if config.DEBUG and os.getenv("OBSERVABILITY_DEMO") == "true":
        @application.get("/_demo/observability-error")
        def observability_error():
            raise RuntimeError("Observability demonstration")

    @application.middleware("http")
    async def checkout_backpressure(request, call_next):
        # Queue bursts before authentication and SQL run in the worker pool.
        if request.method == "POST" and request.url.path == "/orders/create":
            async with request.app.state.checkout_slots:
                return await call_next(request)
        return await call_next(request)

    application.middleware("http")(observe_request)

    # CORS: браузер разрешит запросы с других сайтов только для доменов из
    # ALLOWED_ORIGINS. По умолчанию список пуст — чужим сайтам доступ закрыт.
    application.add_middleware(
        CORSMiddleware,
        allow_origins=config.ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )

    application.include_router(auth_router)
    application.include_router(tracking_router)
    application.include_router(loyalty_router)
    application.include_router(users_router, prefix="/users", tags=["users"])
    application.include_router(menu_router, prefix="/menu", tags=["menu"])
    application.include_router(orders_router, prefix="/orders", tags=["orders"])
    application.include_router(kitchen_router)
    application.include_router(delivery_router, prefix="/delivery", tags=["delivery"])
    return application


app = create_app(settings)
