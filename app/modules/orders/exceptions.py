"""Доменные исключения модуля orders."""
from app.entities.errors import AccessDeniedError, NotFoundError


class OrderNotFoundError(NotFoundError):
    """Заказ не найден."""

    def __init__(self):
        super().__init__("Заказ не найден")


class OrderAccessDeniedError(AccessDeniedError):
    """Пользователь не имеет прав на этот заказ (защита от IDOR)."""

    def __init__(self):
        super().__init__("Нет доступа к этому заказу")
