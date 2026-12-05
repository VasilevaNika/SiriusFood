"""Доменные исключения модуля auth. Все они превращаются в HTTP 401."""
from app.entities.errors import UnauthorizedError


class InvalidCredentialsError(UnauthorizedError):
    """Неверный email или пароль. Специально не уточняем, что именно неверно."""

    def __init__(self):
        super().__init__("Неверный email или пароль")


class InvalidRefreshTokenError(UnauthorizedError):
    """Refresh-токен неизвестен, отозван или истёк."""

    def __init__(self, message: str = "Недействительный refresh-токен"):
        super().__init__(message)
