"""
Сборка слоёв модуля menu для FastAPI (Depends).

Здесь решается, из чего собрать репозиторий:
    хранилище — SqlMenuRepository (PostgreSQL) или MemoryMenuRepository;
    сверху     — CachedMenuRepository (Redis), если CACHE_ENABLED=True.
MenuService в обоих случаях получает просто MenuRepository.
"""
import logging

from fastapi import Depends
from redis import Redis
from sqlalchemy.orm import Session

from app.core.config import settings, uses_memory_storage
from app.core.memory_db import memory_db
from app.core.redis import get_redis, redis_client
from app.database import SessionLocal, get_db
from app.modules.menu.cache import CachedMenuRepository, MenuCache
from app.modules.menu.repository import (
    MemoryMenuRepository,
    MenuRepository,
    SqlMenuRepository,
)
from app.modules.menu.service import MenuService

logger = logging.getLogger(__name__)


def build_menu_cache(redis: Redis) -> MenuCache:
    return MenuCache(
        redis,
        menu_ttl=settings.MENU_CACHE_TTL,
        category_ttl=settings.CATEGORY_CACHE_TTL,
    )


def get_menu_repository(
    db: Session = Depends(get_db),
    redis: Redis = Depends(get_redis),
) -> MenuRepository:
    storage: MenuRepository = (
        MemoryMenuRepository(memory_db) if uses_memory_storage() else SqlMenuRepository(db)
    )
    if not settings.CACHE_ENABLED:
        return storage
    return CachedMenuRepository(storage, build_menu_cache(redis))


def get_menu_service(
    repository: MenuRepository = Depends(get_menu_repository),
) -> MenuService:
    return MenuService(repository)


def warm_up_menu_cache(redis: Redis = redis_client) -> int:
    """
    Прогрев кеша при старте приложения (вызывается из app/main.py).
    Если Redis или БД недоступны — пишем в лог и стартуем без прогрева:
    кеш заполнится сам при первых запросах.
    """
    try:
        if uses_memory_storage():
            storage: MenuRepository = MemoryMenuRepository(memory_db)
            return CachedMenuRepository(storage, build_menu_cache(redis)).warm_up()
        with SessionLocal() as db:
            repository = CachedMenuRepository(SqlMenuRepository(db), build_menu_cache(redis))
            written = repository.warm_up()
        logger.info("Кеш меню прогрет: %s ключей", written)
        return written
    except Exception as error:  # noqa: BLE001 — прогрев не должен мешать старту
        logger.warning("Прогрев кеша меню пропущен: %s", error)
        return 0
