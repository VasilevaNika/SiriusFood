"""Доменные исключения модуля delivery."""
from app.entities.errors import AccessDeniedError


class DeliveryAccessDeniedError(AccessDeniedError):
    """Чужая доставка: курьер не назначен на неё, студент не владелец заказа (IDOR)."""

    def __init__(self):
        super().__init__("Нет доступа к этой доставке")
