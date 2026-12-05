"""Сущность «Блюдо в меню»."""
from dataclasses import dataclass

from app.entities.errors import RuleViolationError


@dataclass
class MenuItem:
    id: int | None
    name: str
    price: float
    is_available: bool = True
    category_id: int | None = None  # блюдо может быть и без категории

    def ensure_orderable(self) -> None:
        """Заказать можно только блюдо, которое сейчас есть в наличии."""
        if not self.is_available:
            raise RuleViolationError("Блюдо недоступно")

    def change_price(self, new_price: float) -> None:
        """Цена блюда всегда положительная."""
        if new_price <= 0:
            raise RuleViolationError("Цена должна быть положительной")
        self.price = new_price

    def cost_of(self, quantity: int) -> float:
        """Стоимость quantity порций."""
        return self.price * quantity
