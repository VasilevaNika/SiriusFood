"""
Хеширование паролей (bcrypt) и refresh-токенов (SHA-256).
"""
import hashlib

from passlib.context import CryptContext

# bcrypt — медленный алгоритм с солью: одинаковые пароли дают разные хеши,
# а перебор паролей по украденной базе обходится очень дорого.
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Хеш случайной строки: с ним сравнивается пароль, когда email не найден (см. AuthService).
_DUMMY_HASH = pwd_context.hash("no-such-user-dummy-password")


def hash_password(password: str) -> str:
    """Возвращает bcrypt-хеш пароля."""
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str | None) -> bool:
    """
    Проверяет соответствие пароля хешу.
    Для пустого хеша или заглушки «!» из миграции всегда False.
    """
    if not hashed or not pwd_context.identify(hashed):
        return False
    return pwd_context.verify(plain, hashed)


def burn_password_check(plain: str) -> None:
    """
    Тратит столько же времени, сколько настоящая проверка пароля.
    Вызывается, если пользователь не найден: иначе по скорости ответа
    можно было бы узнать, какие email зарегистрированы.
    """
    pwd_context.verify(plain, _DUMMY_HASH)


def hash_token(token: str) -> str:
    """
    SHA-256 от refresh-токена — для хранения в БД.
    bcrypt тут не нужен: токен длинный и случайный, подобрать его нельзя,
    а детерминированный хеш позволяет найти запись по индексу.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
