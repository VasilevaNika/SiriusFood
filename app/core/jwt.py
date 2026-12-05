"""
Выпуск и проверка JWT.

access-токен живёт 15 минут: если его украдут, он быстро «сгорит».
refresh-токен живёт 7 дней и годится только для получения новой пары токенов.
Payload JWT не зашифрован (это просто Base64), поэтому в нём только id пользователя,
тип и сроки — никаких паролей, email или баланса.
"""
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt

from app.core.config import settings
from app.entities.errors import UnauthorizedError

ALGORITHM = "HS256"
ACCESS = "access"
REFRESH = "refresh"


@dataclass(frozen=True)
class TokenClaims:
    """Проверенное содержимое токена."""
    user_id: int
    token_type: str
    expires_at: datetime  # UTC без tzinfo — так его хранит колонка DateTime


def _issue(user_id: int, token_type: str, lifetime: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": token_type,
        "iat": now,
        "exp": now + lifetime,
        # Случайный id делает уникальным каждый токен, даже выданный в ту же секунду.
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def create_access_token(user_id: int) -> str:
    """Короткоживущий access-токен (по умолчанию 15 минут)."""
    return _issue(user_id, ACCESS, timedelta(minutes=settings.ACCESS_TOKEN_MINUTES))


def create_refresh_token(user_id: int) -> str:
    """Долгоживущий refresh-токен (по умолчанию 7 дней)."""
    return _issue(user_id, REFRESH, timedelta(days=settings.REFRESH_TOKEN_DAYS))


def decode_token(token: str, expected_type: str) -> TokenClaims:
    """
    Проверяет подпись, срок действия и тип токена.
    Алгоритм указан явно: токен с alg=none или чужим алгоритмом будет отклонён.
    Любая проблема — UnauthorizedError (транспортный слой превратит её в 401).
    """
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
        if payload.get("type") != expected_type:
            raise UnauthorizedError("Неверный тип токена")
        return TokenClaims(
            user_id=int(payload["sub"]),
            token_type=payload["type"],
            expires_at=datetime.fromtimestamp(payload["exp"], tz=timezone.utc).replace(tzinfo=None),
        )
    except (JWTError, KeyError, ValueError, TypeError) as error:
        raise UnauthorizedError("Недействительный токен") from error
