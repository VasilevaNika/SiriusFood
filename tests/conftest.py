"""
Общие фикстуры тестов.

Тесты не требуют ни PostgreSQL, ни Redis: приложение запускается
с STORAGE_BACKEND=memory (in-memory реализации репозиториев),
а Redis для rate limiting заменяется на fakeredis.

Микросервис доставки (ЛР № 6) на время тестов запускается настоящим gRPC-сервером
в фоновом потоке на случайном порту, и все HTTP-тесты доставки идут через сеть:
монолит -> gRPC -> микросервис. Хранилище у них общее (memory_db), как общая БД.
"""
import os

os.environ["STORAGE_BACKEND"] = "memory"
# Прогрев кеша при старте обращался бы к настоящему Redis; в тестах он проверяется отдельно.
os.environ["CACHE_WARMUP"] = "false"
os.environ.setdefault("SECRET_KEY", "test-secret-key-only-for-pytest-0123456789abcdef")
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ["DELIVERY_MODE"] = "microservice"

import fakeredis  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.jwt import create_access_token  # noqa: E402
from app.core.memory_db import MemoryDatabase, memory_db  # noqa: E402
from app.core.redis import get_redis  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.orders.dependencies import get_order_follow_up  # noqa: E402
from app.modules.orders.followup import OrderFollowUp  # noqa: E402
from delivery_service.server import RunningServer, start_in_thread  # noqa: E402


class RecordingFollowUp(OrderFollowUp):
    """Вместо Celery: запоминает, для каких заказов были бы поставлены фоновые задачи."""

    def __init__(self):
        self.order_ids: list[int] = []

    def order_created(self, order_id: int) -> None:
        self.order_ids.append(order_id)


@pytest.fixture
def storage() -> MemoryDatabase:
    """Отдельная чистая «база» в памяти для unit-тестов сервисов."""
    return MemoryDatabase()


@pytest.fixture
def fake_redis() -> fakeredis.FakeRedis:
    """Чистый «Redis» в памяти на каждый тест."""
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def follow_up() -> RecordingFollowUp:
    return RecordingFollowUp()


@pytest.fixture(scope="session")
def delivery_server() -> RunningServer:
    """Микросервис доставки — настоящий gRPC-сервер на 127.0.0.1:<случайный порт>."""
    server = start_in_thread("127.0.0.1:0")
    settings.DELIVERY_GRPC_TARGET = server.target
    settings.DELIVERY_TRACK_STEP_SECONDS = 0.05  # демо-трекинг в тестах — без двухсекундных пауз
    yield server
    server.stop()


@pytest.fixture
def client(fake_redis, follow_up, delivery_server) -> TestClient:
    """HTTP-клиент к приложению с очищенным общим хранилищем."""
    memory_db.clear()
    app.dependency_overrides[get_redis] = lambda: fake_redis
    app.dependency_overrides[get_order_follow_up] = lambda: follow_up
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    memory_db.clear()


PASSWORD = "correct-horse-1"


def bearer(user_id: int) -> dict[str, str]:
    """Заголовок Authorization с access-токеном пользователя."""
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.fixture
def make_user(client):
    """
    Регистрирует пользователя через API, при необходимости меняет роль и баланс
    и возвращает (id, заголовки с токеном).
    """

    def factory(email: str, role: str = "student", balance: float = 0.0):
        response = client.post("/users/register", json={"email": email, "password": PASSWORD})
        user_id = response.json()["user_id"]
        memory_db.users[user_id].role = role
        memory_db.users[user_id].balance = balance
        return user_id, bearer(user_id)

    return factory
