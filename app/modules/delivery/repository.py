"""
Слой доступа к данным модуля delivery в монолите — после ЛР № 6.

Раньше здесь был DeliveryRepository, который ходил в таблицу deliveries.
Теперь доставками владеет отдельный микросервис (delivery_service/), а монолит
видит его через абстракцию DeliveryGateway — так же, как раньше видел базу
через абстракцию репозитория. DeliveryService не знает, что за этим интерфейсом:

    GrpcDeliveryGateway  (grpc_client.py)   — сетевые вызовы к микросервису;
    LocalDeliveryGateway (local_gateway.py) — та же логика в процессе монолита
                                              (DELIVERY_MODE=monolith, путь отката).

Ошибки реализации переводят в доменные: NotFoundError, ForbiddenError,
RuleViolationError, а сбои сети — в UpstreamUnavailableError / UpstreamTimeoutError.
"""
from abc import ABC, abstractmethod

from app.entities import Delivery


class DeliveryGateway(ABC):

    @abstractmethod
    async def assign_courier(self, order_id: int, courier_id: int) -> Delivery:
        """Назначает курьера и возвращает созданную доставку."""

    @abstractmethod
    async def start_route(self, delivery_id: int) -> Delivery:
        """Курьер выехал: in_progress -> on_the_way."""

    @abstractmethod
    async def complete_delivery(self, delivery_id: int) -> str:
        """Завершает доставку, возвращает новый статус."""

    @abstractmethod
    async def get_delivery(self, delivery_id: int) -> Delivery:
        """Доставка по id; NotFoundError, если её нет."""

    @abstractmethod
    async def get_by_order(self, order_id: int) -> Delivery:
        """Доставка заказа; NotFoundError, если её нет."""

    @abstractmethod
    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        """Доставки курьера, новые первыми."""
