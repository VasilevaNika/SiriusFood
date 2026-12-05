"""
Сборка слоёв модуля delivery для FastAPI (Depends).

Здесь — и только здесь — решается, куда идут вызовы доставки (Strangler Fig):
    DELIVERY_MODE=microservice — в микросервис по gRPC (один клиент на всё
                                 приложение, создаётся при старте в app/main.py);
    DELIVERY_MODE=monolith     — старая логика в процессе монолита (путь отката).
"""
from collections.abc import AsyncIterator

from fastapi import Depends, Request

from app.core.config import settings
from app.modules.delivery.repository import DeliveryGateway
from app.modules.delivery.service import DeliveryService


async def get_delivery_gateway(request: Request) -> AsyncIterator[DeliveryGateway]:
    if settings.DELIVERY_MODE == "microservice":
        yield request.app.state.delivery_gateway
        return
    # Импорт внутри функции: в режиме microservice монолит вообще не загружает
    # код микросервиса и не трогает таблицу deliveries.
    from app.modules.delivery.local_gateway import local_gateway

    async with local_gateway() as gateway:
        yield gateway


def get_delivery_service(gateway: DeliveryGateway = Depends(get_delivery_gateway)) -> DeliveryService:
    return DeliveryService(gateway)
