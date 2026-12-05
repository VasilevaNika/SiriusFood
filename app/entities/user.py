"""Сущность «Пользователь» и связанные с ней бизнес-правила."""
from dataclasses import dataclass, field

from app.entities.errors import ForbiddenError, RuleViolationError
from app.entities.role import Role

# Максимальная сумма одного пополнения баланса, руб.
MAX_TOP_UP_AMOUNT = 50000


@dataclass
class User:
    id: int | None
    email: str
    phone: str | None = None
    balance: float = 0.0
    is_blocked: bool = False
    role: str = Role.STUDENT
    # repr=False — хеш не попадёт в логи, если объект где-то напечатают.
    password_hash: str | None = field(default=None, repr=False)

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    def charge(self, amount: float) -> None:
        """Списывает деньги с баланса. Уйти в минус нельзя."""
        if self.balance < amount:
            raise RuleViolationError("Недостаточно средств на балансе студента")
        self.balance -= amount

    def refund(self, amount: float) -> None:
        """Возвращает деньги на баланс (например, при отмене заказа)."""
        self.balance += amount

    def top_up(self, amount: float) -> None:
        """Пополняет баланс с учётом блокировки и лимита одного пополнения."""
        if self.is_blocked:
            raise ForbiddenError("Пользователь заблокирован. Пополнение невозможно")
        if amount > MAX_TOP_UP_AMOUNT:
            raise RuleViolationError(
                f"Максимальная сумма пополнения — {MAX_TOP_UP_AMOUNT} рублей"
            )
        self.balance += amount
