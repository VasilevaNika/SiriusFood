"""
Сборка зависимостей микросервиса: что общее на весь процесс, а что — на один вызов.

Общее (создаётся один раз при старте сервера):
    StatusHub — подписчики TrackDelivery;
    ChatRooms — комнаты чата;
    notifier  — публикация событий в Redis (один async-клиент на процесс).
На один gRPC-вызов: сессия БД и репозиторий — как Depends(get_db) в FastAPI.
"""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from redis.asyncio import Redis

from app.core.config import settings, uses_memory_storage
from app.core.memory_db import memory_db
from app.database import SessionLocal
from delivery_service.chat import ChatRooms
from delivery_service.logic import DeliveryLogic
from delivery_service.notifier import DeliveryNotifier, MemoryDeliveryNotifier, RedisDeliveryNotifier
from delivery_service.repository import MemoryDeliveryRepository, SqlDeliveryRepository
from delivery_service.tracking import StatusHub

# В режиме memory события складываются сюда (удобно смотреть в тестах).
memory_notifier = MemoryDeliveryNotifier()


class DeliveryRuntime:

    def __init__(self, hub: StatusHub | None = None, rooms: ChatRooms | None = None):
        self.hub = hub or StatusHub()
        self.rooms = rooms or ChatRooms()
        self._redis: Redis | None = None

    @property
    def notifier(self) -> DeliveryNotifier:
        if uses_memory_storage():
            return memory_notifier
        if self._redis is None:
            # Async-клиент привязан к event loop, поэтому создаётся лениво — уже внутри него.
            self._redis = Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1)
        return RedisDeliveryNotifier(self._redis)

    @asynccontextmanager
    async def logic(self) -> AsyncIterator[DeliveryLogic]:
        """Логика с отдельной сессией БД на время одного вызова."""
        if uses_memory_storage():
            yield DeliveryLogic(MemoryDeliveryRepository(memory_db), self.notifier, self.hub)
            return
        db = SessionLocal()
        try:
            yield DeliveryLogic(SqlDeliveryRepository(db), self.notifier, self.hub)
        finally:
            db.close()

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
