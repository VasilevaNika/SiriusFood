"""
Приложение Celery (ЛР № 5).

    Producer — FastAPI: OrderService ставит задачи в очередь;
    Broker   — Redis: задачи лежат в списках (очередях) default и dlq;
    Worker   — отдельный процесс, забирает задачи из default и выполняет;
    Beat     — «будильник»: по расписанию ставит периодические задачи.

Запуск (каждый — в своём терминале):
    celery -A app.core.celery_app worker -Q default -l info    # Linux
    celery -A app.core.celery_app worker -Q default -l info --pool=threads --concurrency=8   # Windows
    celery -A app.core.celery_app beat -l info
    celery -A app.core.celery_app flower                        # http://localhost:5555
"""
from celery import Celery
from celery.schedules import crontab
from kombu import Exchange, Queue

from app.core.config import settings

DEFAULT_QUEUE = "default"
DEAD_LETTER_QUEUE = "dlq"

celery_app = Celery(
    "sirius_food",
    broker=settings.CELERY_BROKER_URL or settings.REDIS_URL,
    backend=settings.CELERY_RESULT_BACKEND or settings.REDIS_URL,
    include=["app.tasks.orders", "app.tasks.maintenance"],
)

celery_app.conf.update(
    # JSON вместо pickle: pickle при чтении может выполнить произвольный код,
    # а в очередь теоретически может написать кто-то посторонний.
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    result_expires=3600,  # результаты задач в Redis живут час

    # Очереди. В dlq попадают задачи, которые упали после всех ретраев
    # (см. app/tasks/base.py). Обычный воркер слушает только default,
    # поэтому «мёртвые» задачи лежат в dlq, пока их не разберут вручную.
    task_queues=(
        Queue(DEFAULT_QUEUE, Exchange(DEFAULT_QUEUE), routing_key=DEFAULT_QUEUE),
        Queue(DEAD_LETTER_QUEUE, Exchange(DEAD_LETTER_QUEUE), routing_key=DEAD_LETTER_QUEUE),
    ),
    task_default_queue=DEFAULT_QUEUE,
    task_default_exchange=DEFAULT_QUEUE,
    task_default_routing_key=DEFAULT_QUEUE,

    # Надёжность: задача подтверждается (ack) только ПОСЛЕ выполнения.
    # Если воркер умрёт посередине, задача не потеряется — Redis отдаст её
    # другому воркеру. Поэтому задачи обязаны быть идемпотентными.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # не набирать задач впрок: долгие задачи не держат очередь

    # Если брокер недоступен — не висеть минутами, а быстро сообщить об ошибке.
    task_publish_retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
    broker_connection_retry_on_startup=True,

    # События для Flower: видно отправку, старт, ретраи и завершение задач.
    worker_send_task_events=True,
    task_send_sent_event=True,
    task_track_started=True,

    # Celery Beat — периодические задачи.
    beat_schedule={
        "order-stats-every-minute": {
            "task": "maintenance.collect_order_stats",
            "schedule": float(settings.ORDER_STATS_INTERVAL),
        },
        "purge-refresh-tokens-nightly": {
            "task": "maintenance.purge_expired_refresh_tokens",
            "schedule": crontab(hour=3, minute=0),  # каждую ночь в 03:00 UTC
        },
    },
)
