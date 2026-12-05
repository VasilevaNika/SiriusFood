"""Сущность «Заказ»."""
from dataclasses import dataclass
from datetime import datetime

from app.entities.errors import RuleViolationError


class OrderStatus:
    PROCESSING = "processing"  # оформлен и оплачен с баланса, кухня ещё не подтвердила
    PAID = "paid"              # подтверждён кухней, можно назначать курьера
    DELIVERED = "delivered"
    CANCELLED = "cancelled"

    # Кухня работает с заказами в этих статусах.
    IN_KITCHEN = (PROCESSING, PAID)


@dataclass
class Order:
    id: int | None
    user_id: int  # владелец заказа (customer)
    item_id: int
    quantity: int
    status: str = OrderStatus.PROCESSING
    amount: float = 0.0  # сколько списано с баланса
    created_at: datetime | None = None  # время оформления (UTC); ставит хранилище

    def is_owned_by(self, user_id: int) -> bool:
        return self.user_id == user_id

    def cancel(self) -> None:
        """Отменить можно только заказ, который кухня ещё не подтвердила."""
        if self.status != OrderStatus.PROCESSING:
            raise RuleViolationError(f"Заказ в статусе «{self.status}» отменить нельзя")
        self.status = OrderStatus.CANCELLED

    def confirm_by_kitchen(self) -> None:
        """Кухня подтверждает заказ — его можно передавать курьеру."""
        if self.status != OrderStatus.PROCESSING:
            raise RuleViolationError(f"Заказ в статусе «{self.status}» подтвердить нельзя")
        self.status = OrderStatus.PAID
