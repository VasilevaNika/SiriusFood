"""Сущность «Доставка»."""
from dataclasses import dataclass

from app.entities.errors import RuleViolationError


class DeliveryStatus:
    PENDING = "pending"
    IN_PROGRESS = "in_progress"  # курьер назначен, забирает заказ
    ON_THE_WAY = "on_the_way"    # курьер выехал к покупателю (ЛР № 6)
    COMPLETED = "completed"
    CANCELLED = "cancelled"

    # Пока доставка в одном из этих статусов, курьер занят.
    ACTIVE = (IN_PROGRESS, ON_THE_WAY)
    FINISHED = (COMPLETED, CANCELLED)


@dataclass
class Delivery:
    id: int | None
    order_id: int
    courier_id: int | None
    status: str = DeliveryStatus.PENDING
    # Владелец заказа. Хранилище подставляет его при чтении: по нему проверяют,
    # может ли студент видеть доставку, и пускают его в чат с курьером.
    customer_id: int | None = None

    @property
    def is_finished(self) -> bool:
        return self.status in DeliveryStatus.FINISHED

    def start_route(self) -> None:
        """Курьер забрал заказ и выехал. Выехать можно только с назначенной доставки."""
        if self.status != DeliveryStatus.IN_PROGRESS:
            raise RuleViolationError(f"Доставка в статусе «{self.status}»: выехать нельзя")
        self.status = DeliveryStatus.ON_THE_WAY

    def complete(self) -> None:
        """Завершает доставку. Завершённую или отменённую завершить нельзя."""
        if self.status == DeliveryStatus.COMPLETED:
            raise RuleViolationError("Доставка уже завершена")
        if self.status == DeliveryStatus.CANCELLED:
            raise RuleViolationError("Отменённую доставку нельзя завершить")
        self.status = DeliveryStatus.COMPLETED
