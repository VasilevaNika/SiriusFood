"""
Слой бизнес-логики модуля delivery в монолите (асинхронный). Без fastapi, sqlalchemy и grpc.

После ЛР № 6 правила доставки (оплаченный заказ, роль курьера, одна активная
доставка) выполняет микросервис. В монолите остаётся то, что зависит от
текущего пользователя, — а его знает только монолит (JWT):
    * курьер работает только со своими доставками;
    * студент видит только доставку своего заказа (защита от IDOR).

Сервис получает DeliveryGateway через конструктор и не знает, по сети идут
вызовы (gRPC) или выполняются в этом же процессе: это решает dependencies.py.
"""
from app.entities import Delivery, User
from app.modules.delivery.exceptions import DeliveryAccessDeniedError
from app.modules.delivery.repository import DeliveryGateway


class DeliveryService:

    def __init__(self, gateway: DeliveryGateway):
        self.gateway = gateway

    async def assign_courier(self, order_id: int, courier_id: int) -> int:
        """Назначает курьера на заказ и возвращает id доставки. Роль admin проверил роутер."""
        delivery = await self.gateway.assign_courier(order_id, courier_id)
        return delivery.id

    async def start_route(self, delivery_id: int, current_user: User) -> Delivery:
        """Курьер выехал. Отметить может только назначенный курьер (или администратор)."""
        await self._get_for_courier(delivery_id, current_user)
        return await self.gateway.start_route(delivery_id)

    async def complete_delivery(self, delivery_id: int, current_user: User) -> None:
        """
        Завершает доставку (заказ станет delivered).
        Завершить может только назначенный курьер (или администратор).
        """
        await self._get_for_courier(delivery_id, current_user)
        await self.gateway.complete_delivery(delivery_id)

    async def get_delivery(self, delivery_id: int, current_user: User) -> Delivery:
        """Доставку видят администратор, её курьер и владелец заказа."""
        delivery = await self.gateway.get_delivery(delivery_id)
        if current_user.is_admin or current_user.id in (delivery.courier_id, delivery.customer_id):
            return delivery
        raise DeliveryAccessDeniedError()

    async def list_courier_deliveries(self, current_user: User) -> list[Delivery]:
        """Курьер видит только свои доставки."""
        return await self.gateway.list_by_courier(current_user.id)

    async def _get_for_courier(self, delivery_id: int, current_user: User) -> Delivery:
        delivery = await self.gateway.get_delivery(delivery_id)
        if not current_user.is_admin and delivery.courier_id != current_user.id:
            raise DeliveryAccessDeniedError()
        return delivery
