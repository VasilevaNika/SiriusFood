"""
Настройки приложения: читаются из переменных окружения и файла .env.

Secure by Default:
  * SECRET_KEY и DATABASE_URL обязательны — без них приложение не стартует;
  * короткий или «учебный» SECRET_KEY отклоняется при старте;
  * DEBUG выключен (Swagger скрыт), список ALLOWED_ORIGINS пуст (CORS закрыт).
"""
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

STORAGE_POSTGRES = "postgres"
STORAGE_MEMORY = "memory"

MIN_SECRET_KEY_LENGTH = 32
WEAK_SECRET_KEYS = {"your-super-secret-key-change-in-production", "secret", "changeme"}


class Settings(BaseSettings):
    """Настройки приложения, загружаемые из .env."""

    SECRET_KEY: str
    DATABASE_URL: str
    REDIS_URL: str = "redis://localhost:6379"
    DEBUG: bool = False
    ALLOWED_ORIGINS: list[str] = []

    # postgres — SQLAlchemy/PostgreSQL, memory — данные в памяти процесса (ЛР № 2).
    STORAGE_BACKEND: Literal["postgres", "memory"] = STORAGE_POSTGRES

    ACCESS_TOKEN_MINUTES: int = 15
    REFRESH_TOKEN_DAYS: int = 7

    # Лимит попыток входа: не больше LOGIN_RATE_LIMIT за LOGIN_RATE_WINDOW секунд с одного IP.
    LOGIN_RATE_LIMIT: int = 5
    LOGIN_RATE_WINDOW: int = 60
    # Если Redis недоступен: False — отвечать 503 (безопасно), True — пропускать без лимита.
    RATE_LIMIT_FAIL_OPEN: bool = False

    # Кеш меню в Redis (ЛР № 4). CACHE_ENABLED=False — все чтения идут в БД (замер «до»).
    CACHE_ENABLED: bool = True
    MENU_CACHE_TTL: int = 300      # menu:all — 5 минут
    CATEGORY_CACHE_TTL: int = 600  # menu:category:{id} — 10 минут
    CACHE_WARMUP: bool = True      # заполнить кеш при старте приложения

    # Фоновые задачи (ЛР № 5).
    # celery — PDF, email и SMS ставятся в очередь Redis и выполняются воркером;
    # sync   — выполняются прямо в запросе (так было «до», для замера baseline).
    BACKGROUND_JOBS: Literal["celery", "sync"] = "celery"
    CELERY_BROKER_URL: str | None = None   # по умолчанию — REDIS_URL
    CELERY_RESULT_BACKEND: str | None = None
    ORDER_STATS_INTERVAL: int = 60         # Celery Beat: статистика заказов раз в минуту

    # Заглушки внешних сервисов: сколько секунд «работают» и падают ли иногда.
    FAKE_PDF_SECONDS: float = 2.0
    FAKE_EMAIL_SECONDS: float = 1.0
    FAKE_SMS_SECONDS: float = 1.0
    FAKE_FAILURES: bool = True

    # Микросервис доставки (ЛР № 6).
    # microservice — монолит вызывает delivery по gRPC (новый путь, Strangler Fig);
    # monolith     — старая логика выполняется прямо в процессе монолита (путь отката).
    DELIVERY_MODE: Literal["microservice", "monolith"] = "microservice"
    DELIVERY_GRPC_TARGET: str = "127.0.0.1:50051"   # куда подключается монолит
    DELIVERY_GRPC_LISTEN: str = "127.0.0.1:50051"   # где слушает микросервис
    DELIVERY_GRPC_TIMEOUT: float = 3.0              # deadline одного вызова, с
    DELIVERY_GRPC_READ_RETRIES: int = 2             # повторы только для чтений при UNAVAILABLE
    DELIVERY_BREAKER_FAILURES: int = 3              # столько сбоев подряд — и цепь размыкается
    DELIVERY_BREAKER_RESET_SECONDS: float = 15.0    # через сколько пробовать снова
    DELIVERY_TRACK_STEP_SECONDS: float = 2.0        # пауза между статусами в демо-трекинге

    EVENTS_ENABLED: bool = True
    RABBITMQ_URL: str = "amqp://sirius:sirius@127.0.0.1:5673/"
    EVENTS_FORCE_NO_COURIER: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("SECRET_KEY")
    @classmethod
    def secret_key_is_strong(cls, value: str) -> str:
        if value in WEAK_SECRET_KEYS or len(value) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"SECRET_KEY должен быть случайной строкой не короче {MIN_SECRET_KEY_LENGTH} "
                "символов. Сгенерируйте: python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        return value


settings = Settings()


def uses_memory_storage() -> bool:
    return settings.STORAGE_BACKEND == STORAGE_MEMORY
