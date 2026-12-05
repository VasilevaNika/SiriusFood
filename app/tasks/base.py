"""
Базовый класс задач с ретраями и Dead Letter Queue.

Ретраи с экспоненциальной задержкой: если внешний сервис временно недоступен
(ExternalServiceError), задача повторяется через 1, 2, 4 секунды — максимум
3 повтора. Сразу повторять бессмысленно: сервис не успеет «подняться»,
а лавина повторов от всех воркеров только добьёт его.

Dead Letter Queue: если и после всех повторов задача падает, она не теряется —
та же задача с теми же аргументами кладётся в очередь dlq с пометкой, почему
она умерла. Обычный воркер слушает только default, поэтому в dlq задачи лежат,
пока их не разберут: python -m app.tasks.dlq list / requeue.
"""
import logging
from datetime import datetime, timezone

from celery import Task

from app.core.celery_app import DEAD_LETTER_QUEUE
from app.integrations.errors import ExternalServiceError

logger = logging.getLogger(__name__)


class OrderTask(Task):
    autoretry_for = (ExternalServiceError,)
    max_retries = 3
    retry_backoff = 1          # задержка 1 × 2^n: 1, 2, 4 секунды
    retry_backoff_max = 600    # но не больше 10 минут
    # Случайный разброс задержки отключён, чтобы на защите в логах было видно
    # ровно 1 → 2 → 4 с. В продакшене его включают (retry_jitter=True): иначе
    # тысячи задач, упавших одновременно, и повторятся одновременно.
    retry_jitter = False

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        """Вызывается, когда задача упала окончательно (ретраи кончились или ошибка не из autoretry_for)."""
        logger.error("Задача %s[%s] перемещена в DLQ: %r", self.name, task_id, exc)
        self.app.send_task(
            self.name,
            args=args,
            kwargs=kwargs,
            queue=DEAD_LETTER_QUEUE,
            headers={
                "x-dead-letter-reason": f"{type(exc).__name__}: {exc}",
                "x-original-task-id": task_id,
                "x-failed-at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "x-retries": self.request.retries,
            },
        )
