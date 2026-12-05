"""
Периодические задачи — их по расписанию ставит Celery Beat (ЛР № 5).

Расписание — в app/core/celery_app.py (beat_schedule):
    collect_order_stats          — раз в минуту: сколько заказов сегодня и на какую сумму;
    purge_expired_refresh_tokens — каждую ночь в 03:00: чистка таблицы refresh_tokens.

Beat сам ничего не выполняет: он только кладёт задачу в очередь в нужное время,
а выполняет её обычный воркер. Поэтому Beat должен быть запущен в ОДНОМ экземпляре,
иначе каждая задача ставилась бы столько раз, сколько запущено Beat.
"""
import logging
from datetime import datetime, timedelta, timezone

from app.core import redis as redis_module
from app.core.celery_app import celery_app
from app.core.config import uses_memory_storage
from app.core.memory_db import memory_db
from app.database import SessionLocal
from app.modules.auth.repository import MemoryAuthRepository, SqlAuthRepository
from app.modules.orders.repository import MemoryOrderRepository, SqlOrderRepository

logger = logging.getLogger(__name__)

STATS_TTL = 8 * 24 * 3600  # статистику за день храним неделю с запасом


def stats_key(day: str) -> str:
    return f"stats:orders:{day}"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@celery_app.task(name="maintenance.collect_order_stats")
def collect_order_stats() -> dict:
    """
    Считает заказы за текущие сутки (UTC) и пишет в Redis hash stats:orders:<дата>.
    Посмотреть: redis-cli HGETALL stats:orders:2026-11-06
    """
    now = _utc_now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)  # сутки целиком: [00:00, 00:00 следующего дня)
    if uses_memory_storage():
        count, revenue = MemoryOrderRepository(memory_db).order_stats(day_start, day_end)
    else:
        with SessionLocal() as db:
            count, revenue = SqlOrderRepository(db).order_stats(day_start, day_end)

    stats = {
        "orders": count,
        "revenue": round(revenue, 2),
        "average_check": round(revenue / count, 2) if count else 0,
        "updated_at": now.isoformat(timespec="seconds"),
    }
    key = stats_key(day_start.date().isoformat())
    redis = redis_module.redis_client
    redis.hset(key, mapping=stats)
    redis.expire(key, STATS_TTL)
    logger.info("Статистика заказов за %s: %s", day_start.date(), stats)
    return stats


@celery_app.task(name="maintenance.purge_expired_refresh_tokens")
def purge_expired_refresh_tokens(grace_days: int = 1) -> int:
    """
    Удаляет записи refresh-токенов, истёкших больше grace_days назад: они уже
    ни на что не годятся, а таблица растёт с каждым входом и обменом токена.
    """
    before = _utc_now() - timedelta(days=grace_days)
    if uses_memory_storage():
        repository = MemoryAuthRepository(memory_db)
        deleted = repository.delete_expired_refresh_tokens(before)
    else:
        with SessionLocal() as db:
            repository = SqlAuthRepository(db)
            deleted = repository.delete_expired_refresh_tokens(before)
            repository.commit()
    logger.info("Удалено просроченных refresh-токенов: %s", deleted)
    return deleted
