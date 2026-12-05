"""
Зависимости FastAPI для аутентификации и авторизации по ролям.

Это транспортный слой: здесь допустимы HTTPException и коды HTTP.
  get_current_user — «кто ты?» (аутентификация по JWT, 401);
  require_role     — «пускать ли твою роль к этому эндпоинту?» (RBAC, 403).
Права на конкретный объект («твой ли это заказ?») проверяют сервисы.
"""
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from app.core.jwt import ACCESS, decode_token
from app.entities import User
from app.entities.errors import UnauthorizedError
from app.modules.users.dependencies import get_user_repository
from app.modules.users.repository import UserRepository

# Токен берётся из заголовка Authorization: Bearer <token>.
# tokenUrl — куда Swagger отправляет логин и пароль из окна Authorize.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

_BEARER = {"WWW-Authenticate": "Bearer"}


def get_current_user(
    token: str = Depends(oauth2_scheme),
    users: UserRepository = Depends(get_user_repository),
) -> User:
    """
    Извлекает текущего пользователя из access-токена.
    401 — токена нет, подпись неверна, срок истёк или вместо access прислан refresh.
    403 — пользователь заблокирован.
    """
    try:
        claims = decode_token(token, ACCESS)
    except UnauthorizedError as error:
        raise HTTPException(401, error.message, headers=_BEARER) from error

    try:
        user = users.get_by_id(claims.user_id)
    finally:
        # Authentication returns a detached domain object. Release the SQL
        # connection before FastAPI schedules the endpoint in its thread pool.
        users.release_read()
    if user is None:
        raise HTTPException(401, "Пользователь не найден", headers=_BEARER)
    if user.is_blocked:
        raise HTTPException(403, "Пользователь заблокирован")
    return user


def require_role(*allowed_roles: str):
    """
    Dependency для проверки роли. Пример: Depends(require_role("cook", "admin")).
    Возбуждает HTTPException 403, если роль пользователя не из списка.
    """

    def checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(403, "Недостаточно прав для этого действия")
        return current_user

    return checker
