"""
Общий клиент Redis для всего приложения.

Redis используется для двух задач:
  * счётчики rate limiting (app/core/rate_limit.py, ЛР № 3);
  * кеш меню (app/modules/menu/cache.py, ЛР № 4).

Клиент один на процесс: внутри у него пул соединений, и создавать
новое подключение на каждый запрос не нужно.
"""
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import settings

# decode_responses=True — Redis возвращает str, а не bytes: удобно для JSON.
# Короткие таймауты: если Redis «завис», запрос не должен ждать его десятки секунд.
redis_client = Redis.from_url(
    settings.REDIS_URL,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)


def get_redis() -> Redis:
    """Клиент Redis для Depends. В тестах подменяется на fakeredis через dependency_overrides."""
    return redis_client


def check_redis_connection(client: Redis | None = None) -> bool:
    """True, если Redis отвечает на PING."""
    try:
        return bool((client or redis_client).ping())
    except RedisError:
        return False
