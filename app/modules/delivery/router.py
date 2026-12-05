"""
Транспортный слой модуля delivery. Эндпоинты асинхронные:
пока сервис ждёт ответ микросервиса доставки, сервер обслуживает другие запросы.

Адреса и ответы не изменились после выноса delivery в gRPC-микросервис (ЛР № 6):
клиенты монолита переезда не заметили. Новые коды ответа — 503 (сервис доставки
недоступен) и 504 (не ответил вовремя), их выставляет translate_domain_errors.

RBAC (роль) проверяется здесь через require_role,
права на конкретную доставку — в DeliveryService.
"""
from fastapi import APIRouter, Depends

from app.api.errors import translate_domain_errors
from app.core.dependencies import get_current_user, require_role
from app.entities import Role, User
from app.modules.delivery.dependencies import get_delivery_service
from app.modules.delivery.service import DeliveryService
from app.schemas import DeliveryAssign, DeliveryResponse

router = APIRouter()


@router.post("/assign")
async def assign_courier(
    payload: DeliveryAssign,
    current_user: User = Depends(require_role(Role.ADMIN)),
    service: DeliveryService = Depends(get_delivery_service),
):
    """Назначение курьера — работа диспетчера (admin)."""
    with translate_domain_errors():
        delivery_id = await service.assign_courier(payload.order_id, payload.courier_id)

    return {"status": "success", "delivery_id": delivery_id}


@router.get("/my", response_model=list[DeliveryResponse])
async def my_deliveries(
    current_user: User = Depends(require_role(Role.COURIER)),
    service: DeliveryService = Depends(get_delivery_service),
):
    return await service.list_courier_deliveries(current_user)


@router.get("/{delivery_id}", response_model=DeliveryResponse)
async def get_delivery(
    delivery_id: int,
    current_user: User = Depends(get_current_user),
    service: DeliveryService = Depends(get_delivery_service),
):
    with translate_domain_errors():
        return await service.get_delivery(delivery_id, current_user)


@router.patch("/{delivery_id}/on-the-way", response_model=DeliveryResponse)
async def start_route(
    delivery_id: int,
    current_user: User = Depends(require_role(Role.COURIER, Role.ADMIN)),
    service: DeliveryService = Depends(get_delivery_service),
):
    """Курьер забрал заказ и выехал: статус on_the_way (его увидят подписчики TrackDelivery)."""
    with translate_domain_errors():
        return await service.start_route(delivery_id, current_user)


@router.patch("/{delivery_id}/complete")
async def complete_delivery(
    delivery_id: int,
    current_user: User = Depends(require_role(Role.COURIER, Role.ADMIN)),
    service: DeliveryService = Depends(get_delivery_service),
):
    with translate_domain_errors():
        await service.complete_delivery(delivery_id, current_user)

    return {"status": "success"}
