"""
Транспортный слой модуля orders (круг Frameworks & Drivers).

Роутер принимает HTTP-запрос, проверяет токен и роль, делает техническую проверку,
вызывает сервис и переводит доменные ошибки в HTTP-статусы.
Ни SQL, ни бизнес-правил здесь нет.
"""
from fastapi import APIRouter, Depends, HTTPException

from app.api.errors import translate_domain_errors
from app.core.dependencies import get_current_user, require_role
from app.entities import Role, User
from app.modules.orders.dependencies import get_order_service
from app.modules.orders.service import OrderService
from app.core.observability import log
from app.schemas import OrderCreate, OrderResponse

router = APIRouter()
kitchen_router = APIRouter(prefix="/kitchen", tags=["kitchen"])


@router.post("/create")
def create_order(
    payload: OrderCreate,
    current_user: User = Depends(require_role(Role.STUDENT)),
    service: OrderService = Depends(get_order_service),
):
    # Техническая валидация входных данных.
    if payload.quantity <= 0:
        raise HTTPException(status_code=400, detail="Количество должно быть больше нуля")

    with translate_domain_errors():
        order_id = service.create_order(
            # Владелец заказа — тот, чей токен, а не тот, кого указали в запросе.
            user_id=current_user.id,
            item_id=payload.item_id,
            quantity=payload.quantity,
            promo_code=payload.promo_code,
            loyalty_points=payload.loyalty_points,
        )

    log.info("order_created", order_id=order_id)
    return {"status": "success", "order_id": order_id}


@router.get("/my", response_model=list[OrderResponse])
def my_orders(
    current_user: User = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return service.list_my_orders(current_user)


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    with translate_domain_errors():
        return service.get_order(order_id, current_user)


@router.post("/{order_id}/cancel")
def cancel_order(
    order_id: int,
    current_user: User = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    # OrderNotFoundError → 404, OrderAccessDeniedError → 403, нарушение правил → 400.
    with translate_domain_errors():
        service.cancel_order(order_id, current_user)
    return {"status": "success"}


@kitchen_router.get("/orders", response_model=list[OrderResponse])
def kitchen_orders(
    current_user: User = Depends(require_role(Role.COOK, Role.ADMIN)),
    service: OrderService = Depends(get_order_service),
):
    """Очередь заказов для кухни. Студенту и курьеру — 403."""
    return service.get_kitchen_orders()


@kitchen_router.post("/orders/{order_id}/confirm")
def confirm_order(
    order_id: int,
    current_user: User = Depends(require_role(Role.COOK, Role.ADMIN)),
    service: OrderService = Depends(get_order_service),
):
    """Кухня подтверждает заказ (статус paid) — теперь можно назначить курьера."""
    with translate_domain_errors():
        order = service.confirm_order(order_id)
    return {"status": "success", "order_status": order.status}
