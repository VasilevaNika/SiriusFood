"""Unit-тесты UserService без СУБД."""
import pytest

from app.core.security import verify_password
from app.entities import User
from app.entities.errors import (
    AccessDeniedError,
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
)
from app.modules.users.repository import MemoryUserRepository
from app.modules.users.service import UserService


@pytest.fixture
def service(storage) -> UserService:
    return UserService(MemoryUserRepository(storage))


def test_register_creates_user_with_zero_balance(service):
    user = service.register("new@sirius.ru", "s3cret-pass", "89990001122")

    assert user.id == 1
    assert user.balance == 0.0
    assert user.is_blocked is False
    assert user.role == "student"


def test_register_stores_only_password_hash(service, storage):
    service.register("hash@sirius.ru", "s3cret-pass")

    stored = storage.users[1]
    assert stored.password_hash != "s3cret-pass"
    assert stored.password_hash.startswith("$2b$")
    assert verify_password("s3cret-pass", stored.password_hash)


def test_register_duplicate_email(service):
    service.register("dup@sirius.ru", "s3cret-pass")

    with pytest.raises(RuleViolationError, match="уже зарегистрирован"):
        service.register("dup@sirius.ru", "s3cret-pass")


def test_top_up_returns_new_balance(service, storage):
    storage.users[1] = User(id=1, email="a@sirius.ru", balance=100.0)

    assert service.top_up(1, 250.0, storage.users[1]) == 350.0
    assert storage.users[1].balance == 350.0


def test_top_up_unknown_user(service):
    admin = User(id=7, email="admin@sirius.ru", role="admin")
    with pytest.raises(NotFoundError):
        service.top_up(42, 100.0, admin)


def test_top_up_someone_else_is_denied(service, storage):
    storage.users[1] = User(id=1, email="a@sirius.ru")
    stranger = User(id=2, email="b@sirius.ru")

    with pytest.raises(AccessDeniedError):
        service.top_up(1, 100.0, stranger)
    assert storage.users[1].balance == 0.0


def test_change_role_and_block(service, storage):
    storage.users[1] = User(id=1, email="a@sirius.ru")
    admin = User(id=2, email="admin@sirius.ru", role="admin")

    assert service.change_role(1, "courier", admin).role == "courier"
    assert service.set_blocked(1, True, admin).is_blocked is True
    assert storage.users[1].role == "courier"

    with pytest.raises(RuleViolationError):
        service.change_role(2, "student", admin)


def test_top_up_blocked_user(service, storage):
    storage.users[1] = User(id=1, email="a@sirius.ru", is_blocked=True)

    with pytest.raises(ForbiddenError, match="заблокирован"):
        service.top_up(1, 100.0, storage.users[1])


def test_top_up_over_limit(service, storage):
    storage.users[1] = User(id=1, email="a@sirius.ru")

    with pytest.raises(RuleViolationError, match="50000"):
        service.top_up(1, 50000.01, storage.users[1])
