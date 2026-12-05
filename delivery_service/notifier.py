"""
Уведомления о доставках (асинхронные). Переехали в микросервис вместе с логикой:
события теперь публикует тот, кто меняет статус доставки.

Логика сообщает «курьер назначен» / «курьер выехал» / «доставка завершена»
через абстракцию DeliveryNotifier. Реальная реализация публикует событие в канал Redis Pub/Sub —
его может слушать, например, мобильное приложение курьера или бот.
"""
import json
import logging
from abc import ABC, abstractmethod

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.entities import Delivery
from app.core.order_events import CHANNEL, signal

logger = logging.getLogger(__name__)

DELIVERY_EVENTS_CHANNEL = "sirius:delivery-events"


class DeliveryNotifier(ABC):

    @abstractmethod
    async def publish(self, event: str, delivery: Delivery) -> None:
        """Отправляет событие о доставке. Ошибки отправки не должны ломать сценарий."""


class RedisDeliveryNotifier(DeliveryNotifier):

    def __init__(self, redis: Redis):
        self.redis = redis

    async def publish(self, event: str, delivery: Delivery) -> None:
        message = json.dumps(
            {
                "event": event,
                "delivery_id": delivery.id,
                "order_id": delivery.order_id,
                "courier_id": delivery.courier_id,
                "status": delivery.status,
            }
        )
        try:
            await self.redis.publish(DELIVERY_EVENTS_CHANNEL, message)
            await self.redis.publish(CHANNEL, signal(delivery.order_id))
        except (RedisError, OSError):
            # Доставка уже сохранена в БД — недоступность Redis не повод отвечать ошибкой.
            logger.warning("Не удалось опубликовать событие %s для доставки %s", event, delivery.id)


class MemoryDeliveryNotifier(DeliveryNotifier):
    """Складывает события в список — удобно проверять в тестах."""

    def __init__(self):
        self.events: list[tuple[str, int]] = []

    async def publish(self, event: str, delivery: Delivery) -> None:
        self.events.append((event, delivery.id))
