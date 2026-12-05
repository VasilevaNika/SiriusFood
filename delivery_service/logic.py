"""
Бизнес-логика доставки — теперь она живёт в микросервисе.

Правила те же, что были в монолите (ЛР № 2–3): курьера назначают только на
оплаченный заказ, назначить можно только незаблокированного пользователя с ролью
courier, у курьера не больше одной активной доставки, завершённую доставку нельзя
завершить повторно. Добавились статус «в пути» и отслеживание.

Чего здесь НЕТ: проверки «чья это доставка» для конкретного пользователя (IDOR).
Личность пользователя (JWT) знает монолит, поэтому он и решает, можно ли
текущему пользователю вызывать метод; микросервис доверяет монолиту и слушает
только внутренний адрес (127.0.0.1).

Класс не знает про gRPC: его вызывают и gRPC-сервер (servicer.py), и монолит
напрямую в режиме DELIVERY_MODE=monolith (откат по Strangler Fig).
"""
import asyncio
from collections.abc import AsyncIterator

from app.entities import Delivery, DeliveryStatus, OrderStatus, Role
from app.entities.errors import ForbiddenError, NotFoundError, RuleViolationError
from delivery_service.notifier import DeliveryNotifier
from delivery_service.repository import DeliveryRepository
from delivery_service.tracking import StatusHub

EVENT_COURIER_ASSIGNED = "courier_assigned"
EVENT_ROUTE_STARTED = "route_started"
EVENT_DELIVERY_COMPLETED = "delivery_completed"

STATUS_DESCRIPTIONS = {
    DeliveryStatus.PENDING: "Доставка создана, ждём курьера",
    DeliveryStatus.IN_PROGRESS: "Курьер назначен и забирает заказ",
    DeliveryStatus.ON_THE_WAY: "Курьер в пути",
    DeliveryStatus.COMPLETED: "Заказ доставлен",
    DeliveryStatus.CANCELLED: "Доставка отменена",
}


class DeliveryLogic:

    def __init__(self, repository: DeliveryRepository, notifier: DeliveryNotifier, hub: StatusHub):
        self.repository = repository
        self.notifier = notifier
        self.hub = hub

    async def assign_courier(self, order_id: int, courier_id: int) -> Delivery:
        order = await self.repository.get_order(order_id)
        if order is None:
            raise NotFoundError("Заказ не найден")
        if order.status != OrderStatus.PAID:
            raise RuleViolationError("Курьера можно назначить только на оплаченный заказ")

        courier = await self.repository.get_user(courier_id)
        if courier is None:
            raise NotFoundError("Курьер не найден")
        if courier.role != Role.COURIER:
            raise RuleViolationError("Назначить можно только пользователя с ролью courier")
        if courier.is_blocked:
            raise ForbiddenError("Курьер заблокирован и не может быть назначен")

        # Один курьер — одна активная доставка.
        if await self.repository.has_active_delivery(courier_id):
            raise RuleViolationError("У курьера уже есть активная доставка")

        delivery = Delivery(
            id=None,
            order_id=order_id,
            courier_id=courier_id,
            status=DeliveryStatus.IN_PROGRESS,
            customer_id=order.user_id,
        )
        delivery.id = await self.repository.add_delivery(delivery)
        await self.repository.commit()

        await self._changed(EVENT_COURIER_ASSIGNED, delivery)
        return delivery

    async def start_route(self, delivery_id: int) -> Delivery:
        delivery = await self.get_delivery(delivery_id)
        delivery.start_route()
        await self.repository.save_delivery(delivery)
        await self.repository.commit()
        await self._changed(EVENT_ROUTE_STARTED, delivery)
        return delivery

    async def complete_delivery(self, delivery_id: int) -> Delivery:
        """Завершает доставку и переводит заказ в статус delivered."""
        delivery = await self.get_delivery(delivery_id)
        delivery.complete()
        await self.repository.save_delivery(delivery)
        await self.repository.set_order_status(delivery.order_id, OrderStatus.DELIVERED)
        await self.repository.commit()
        await self._changed(EVENT_DELIVERY_COMPLETED, delivery)
        return delivery

    async def get_delivery(self, delivery_id: int) -> Delivery:
        delivery = await self.repository.get_delivery(delivery_id)
        if delivery is None:
            raise NotFoundError("Доставка не найдена")
        return delivery

    async def get_by_order(self, order_id: int) -> Delivery:
        delivery = await self.repository.get_by_order(order_id)
        if delivery is None:
            raise NotFoundError("Для этого заказа доставки нет")
        return delivery

    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        return await self.repository.list_by_courier(courier_id)

    async def chat_role(self, delivery_id: int, user_id: int) -> str:
        """Кем пользователь приходится доставке в чате: courier или customer."""
        delivery = await self.get_delivery(delivery_id)
        if user_id == delivery.courier_id:
            return Role.COURIER
        if user_id == delivery.customer_id:
            return "customer"
        raise ForbiddenError("Писать в чат доставки могут только её курьер и покупатель")

    async def track(self, delivery_id: int, simulate: bool, step_seconds: float) -> AsyncIterator[Delivery]:
        """
        Поток статусов доставки: сначала текущий, затем каждое изменение,
        пока доставка не завершится. simulate=True — «виртуальный курьер»:
        сервис сам проводит доставку по шагам с паузой step_seconds.
        """
        delivery = await self.get_delivery(delivery_id)
        # Подписываемся ДО того, как отдать текущий статус, — иначе изменение,
        # случившееся между чтением и подпиской, потерялось бы.
        with self.hub.subscribe(delivery_id) as updates:
            yield delivery
            if delivery.is_finished:
                return
            courier = asyncio.create_task(self._drive(delivery_id, step_seconds)) if simulate else None
            try:
                while True:
                    delivery = await updates.get()
                    yield delivery
                    if delivery.is_finished:
                        return
            finally:
                if courier is not None:
                    courier.cancel()

    async def _drive(self, delivery_id: int, step_seconds: float) -> None:
        """Виртуальный курьер для демонстрации: in_progress -> on_the_way -> completed."""
        await asyncio.sleep(step_seconds)
        if (await self.get_delivery(delivery_id)).status == DeliveryStatus.IN_PROGRESS:
            await self.start_route(delivery_id)
            await asyncio.sleep(step_seconds)
        if not (await self.get_delivery(delivery_id)).is_finished:
            await self.complete_delivery(delivery_id)

    async def _changed(self, event: str, delivery: Delivery) -> None:
        self.hub.publish(delivery)
        await self.notifier.publish(event, delivery)
