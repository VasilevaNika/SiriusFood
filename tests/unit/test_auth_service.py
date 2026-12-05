"""Unit-тесты AuthService без СУБД и без HTTP."""
import pytest

from app.core.jwt import ACCESS, decode_token
from app.core.security import hash_password
from app.entities import User
from app.entities.errors import ForbiddenError, UnauthorizedError
from app.modules.auth.repository import MemoryAuthRepository
from app.modules.auth.service import AuthService


@pytest.fixture
def service(storage) -> AuthService:
    storage.users[1] = User(id=1, email="s@sirius.ru", password_hash=hash_password("s3cret-pass"))
    return AuthService(MemoryAuthRepository(storage))


def test_login_issues_tokens_for_user(service, storage):
    pair = service.login("s@sirius.ru", "s3cret-pass")

    assert decode_token(pair.access_token, ACCESS).user_id == 1
    assert len(storage.refresh_tokens) == 1
    # В хранилище — хеш, а не сам refresh-токен.
    assert pair.refresh_token not in storage.refresh_tokens


@pytest.mark.parametrize(("email", "password"), [("s@sirius.ru", "bad"), ("no@sirius.ru", "s3cret-pass")])
def test_login_with_bad_credentials(service, email, password):
    with pytest.raises(UnauthorizedError):
        service.login(email, password)


def test_blocked_user_cannot_log_in(service, storage):
    storage.users[1].is_blocked = True

    with pytest.raises(ForbiddenError):
        service.login("s@sirius.ru", "s3cret-pass")


def test_refresh_is_single_use(service):
    pair = service.login("s@sirius.ru", "s3cret-pass")
    new_pair = service.refresh(pair.refresh_token)

    with pytest.raises(UnauthorizedError):
        service.refresh(pair.refresh_token)
    # Повтор старого токена завершил и новую сессию.
    with pytest.raises(UnauthorizedError):
        service.refresh(new_pair.refresh_token)
