"""
Сборка слоёв модуля orders для FastAPI (Depends).

Здесь — и только здесь — выбирается конкретная реализация репозитория
(по переменной STORAGE_BACKEND) и передаётся в сервис. Роутер получает
готовый OrderService и не знает, какое хранилище под ним.
"""
from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import settings, uses_memory_storage
from app.core.memory_db import memory_db
from app.database import get_db
from app.modules.orders.repository import (
    MemoryOrderRepository,
    OrderRepository,
    SqlOrderRepository,
)
from app.modules.orders.followup import OrderFollowUp
from app.modules.orders.service import OrderService
from app.tasks.followup import CeleryOrderFollowUp, InlineOrderFollowUp


def get_order_repository(db: Session = Depends(get_db)) -> OrderRepository:
    if uses_memory_storage():
        return MemoryOrderRepository(memory_db)
    return SqlOrderRepository(db)


def get_order_follow_up() -> OrderFollowUp:
    """BACKGROUND_JOBS=celery — фоновые задачи; sync — всё внутри запроса (замер «до»)."""
    if settings.BACKGROUND_JOBS == "sync":
        return InlineOrderFollowUp()
    return CeleryOrderFollowUp()


def get_order_service(
    repository: OrderRepository = Depends(get_order_repository),
    follow_up: OrderFollowUp = Depends(get_order_follow_up),
) -> OrderService:
    return OrderService(repository, follow_up)
