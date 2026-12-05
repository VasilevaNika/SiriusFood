"""
Ограничение частоты запросов (rate limiting) на Redis.

Почему Redis, а не словарь в памяти приложения: если приложение запущено
в нескольких репликах, у каждой был бы свой счётчик, и злоумышленник получил бы
«лимит × число реплик» попыток. Redis хранит один общий счётчик для всех.

Алгоритм — скользящее окно (sliding window log): для каждого клиента в Redis
лежит отсортированное множество (ZSET) с временами его запросов. На каждый запрос
удаляем записи старше окна, добавляем текущую и считаем, сколько осталось.
В отличие от фиксированного окна, нельзя сделать 5 попыток в конце минуты
и ещё 5 в начале следующей.
"""
import logging
import time
import uuid

from fastapi import Depends, HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.redis import get_redis

logger = logging.getLogger(__name__)


def rate_limit(max_requests: int, window_seconds: int, scope: str):
    """
    Dependency: не больше max_requests запросов за window_seconds с одного IP.
    scope — имя счётчика: эндпоинты с одинаковым scope делят общий лимит
    (так /auth/login и /auth/token нельзя чередовать, чтобы обойти ограничение).
    Возбуждает HTTPException 429 с заголовком Retry-After.
    """

    def checker(request: Request, redis: Redis = Depends(get_redis)) -> None:
        client_ip = request.client.host if request.client else "unknown"
        key = f"rate_limit:{scope}:{client_ip}"
        now = time.time()

        try:
            pipe = redis.pipeline()  # MULTI/EXEC: все команды выполняются одной транзакцией
            pipe.zremrangebyscore(key, 0, now - window_seconds)
            pipe.zadd(key, {f"{now}:{uuid.uuid4().hex}": now})
            pipe.zcard(key)
            pipe.zrange(key, 0, 0, withscores=True)
            pipe.expire(key, window_seconds)
            _, _, count, oldest, _ = pipe.execute()
        except RedisError:
            if settings.RATE_LIMIT_FAIL_OPEN:
                logger.warning("Redis недоступен, лимит для %s не проверен", key)
                return
            # Secure by Default: без счётчика защиты от перебора нет — лучше отказать.
            raise HTTPException(503, "Сервис временно недоступен")

        if count > max_requests:
            oldest_time = oldest[0][1] if oldest else now
            retry_after = max(1, int(oldest_time + window_seconds - now) + 1)
            raise HTTPException(
                429,
                "Слишком много запросов. Попробуйте позже",
                headers={"Retry-After": str(retry_after)},
            )

    return checker


# Готовые лимиты для чувствительных эндпоинтов.
login_rate_limit = rate_limit(settings.LOGIN_RATE_LIMIT, settings.LOGIN_RATE_WINDOW, "login")
register_rate_limit = rate_limit(10, 3600, "register")
refresh_rate_limit = rate_limit(20, 60, "refresh")
