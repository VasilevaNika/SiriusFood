"""
Идемпотентность фоновых задач: повторный запуск не должен создавать второй чек
или отправлять второе письмо.

Когда задача выполняется повторно:
  * ретрай после сбоя (часть работы могла уже выполниться);
  * воркер умер, не успев подтвердить задачу (task_acks_late) — Redis отдаст её снова;
  * одну и ту же задачу поставили дважды (двойной клик, повтор запроса).

Схема: ключ idem:<операция>:<id заказа> в Redis.
    SET key "processing" NX EX 300   — «занять» операцию; NX = только если ключа нет,
                                       поэтому из двух параллельных копий пройдёт одна;
    работа выполнена → SET key "done" EX 7 дней;
    работа упала      → DEL key, чтобы ретрай мог попробовать снова.
"""
from typing import Callable, TypeVar

from redis import Redis

from app.core import redis as redis_module

T = TypeVar("T")

PROCESSING_TTL = 300          # если воркер умер с «processing», ключ сам исчезнет
DONE_TTL = 7 * 24 * 3600      # помним выполненную операцию неделю

PROCESSING = "processing"
DONE = "done"


def idempotency_key(operation: str, order_id: int) -> str:
    return f"idem:{operation}:{order_id}"


def run_once(key: str, action: Callable[[], T], redis: Redis | None = None) -> tuple[bool, T | None]:
    """
    Выполняет action, только если операция с этим ключом ещё не выполнялась
    и не выполняется прямо сейчас. Возвращает (выполнено_сейчас, результат).
    """
    redis = redis or redis_module.redis_client
    if not redis.set(key, PROCESSING, nx=True, ex=PROCESSING_TTL):
        return False, None  # уже сделано или делается другим воркером
    try:
        result = action()
    except BaseException:
        redis.delete(key)  # освобождаем — ретрай выполнит операцию заново
        raise
    redis.set(key, DONE, ex=DONE_TTL)
    return True, result
