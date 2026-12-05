"""
Путь отката по Strangler Fig: DELIVERY_MODE=monolith (ЛР № 6).

Та же логика доставки (delivery_service/logic.py) выполняется прямо в процессе
монолита, без сети. Нужна на время переезда: если с микросервисом что-то не так,
монолит переключают обратно одной переменной окружения, без отката кода. Когда
новый путь проверен, этот файл и переменную удаляют — «душитель» дожимает монолит.

Это единственное место монолита, которое импортирует пакет delivery_service.
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.entities import Delivery
from app.modules.delivery.repository import DeliveryGateway
from delivery_service.logic import DeliveryLogic
from delivery_service.runtime import DeliveryRuntime


class LocalDeliveryGateway(DeliveryGateway):

    def __init__(self, logic: DeliveryLogic):
        self.logic = logic

    async def assign_courier(self, order_id: int, courier_id: int) -> Delivery:
        return await self.logic.assign_courier(order_id, courier_id)

    async def start_route(self, delivery_id: int) -> Delivery:
        return await self.logic.start_route(delivery_id)

    async def complete_delivery(self, delivery_id: int) -> str:
        return (await self.logic.complete_delivery(delivery_id)).status

    async def get_delivery(self, delivery_id: int) -> Delivery:
        return await self.logic.get_delivery(delivery_id)

    async def get_by_order(self, order_id: int) -> Delivery:
        return await self.logic.get_by_order(order_id)

    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        return await self.logic.list_by_courier(courier_id)


@asynccontextmanager
async def local_gateway() -> AsyncIterator[LocalDeliveryGateway]:
    """Шлюз на время одного HTTP-запроса: своя сессия БД и свой клиент Redis."""
    runtime = DeliveryRuntime()
    try:
        async with runtime.logic() as logic:
            yield LocalDeliveryGateway(logic)
    finally:
        await runtime.close()
