"""
Что делать после оформления заказа: PDF-чек, письмо, SMS (ЛР № 5).

OrderFollowUp — интерфейс (порт) для слоя бизнес-логики. OrderService знает
только правило «после оформления заказа нужно выслать чек и уведомления»,
а КАК это выполняется — сразу или в фоне через Celery — решает
dependencies.py, подставляя нужную реализацию (app/tasks/followup.py).
Поэтому service.py не импортирует ни Celery, ни Redis.
"""
from abc import ABC, abstractmethod


class OrderFollowUp(ABC):

    @abstractmethod
    def order_created(self, order_id: int) -> None:
        """Заказ оформлен и сохранён: запустить генерацию чека и уведомления."""


class NoFollowUp(OrderFollowUp):
    """Ничего не делать (unit-тесты, консольные утилиты)."""

    def order_created(self, order_id: int) -> None:
        pass
