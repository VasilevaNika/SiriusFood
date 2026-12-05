"""
Инфраструктурный слой модуля orders (круг Interface Adapters).

OrderRepository — абстрактный интерфейс: что сервису нужно от хранилища.
Реализации, взаимозаменяемые без правок service.py и router.py:
  SqlOrderRepository    — SQLAlchemy/PostgreSQL. Единственное место модуля,
                          которое знает про таблицы и ORM-модели;
  MemoryOrderRepository — словари в памяти процесса (тесты, демо без СУБД).
"""
from abc import ABC, abstractmethod
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.core.config import settings
from app.events.contract import CANCELLED, PAID, READY, enqueue
from app.core.memory_db import MemoryDatabase
from app.entities import MenuItem, Order, OrderStatus, User
from app.entities.errors import RuleViolationError
from app.modules.loyalty.repository import LoyaltyRepository
from app.modules.loyalty.rules import cash_due, ZERO
from app.core.order_events import publish_order
from app.modules.users.repository import user_from_row


class OrderRepository(ABC):
    """Операции с данными, нужные сценариям работы с заказами."""

    @abstractmethod
    def get_user_by_id(self, user_id: int) -> User | None:
        """Пользователь по идентификатору или None."""

    @abstractmethod
    def get_menu_item_by_id(self, item_id: int) -> MenuItem | None:
        """Блюдо по идентификатору или None."""

    @abstractmethod
    def update_user_balance(self, user_id: int, new_balance: float) -> None:
        """Записывает новый баланс пользователя (без фиксации транзакции)."""

    @abstractmethod
    def save_order(self, order: Order) -> int:
        """Добавляет заказ (без фиксации транзакции) и возвращает его id."""

    @abstractmethod
    def get_order(self, order_id: int) -> Order | None:
        """Заказ по id или None."""

    @abstractmethod
    def update_order_status(self, order_id: int, status: str) -> None:
        """Меняет статус заказа."""

    @abstractmethod
    def list_by_user(self, user_id: int) -> list[Order]:
        """Заказы пользователя, новые первыми."""

    @abstractmethod
    def list_by_statuses(self, statuses: tuple[str, ...]) -> list[Order]:
        """Заказы в указанных статусах, старые первыми (очередь кухни)."""

    @abstractmethod
    def order_stats(self, since: datetime, until: datetime) -> tuple[int, float]:
        """Сколько заказов оформлено за период и на какую сумму (отменённые не считаются)."""

    def lock_user(self, user_id: int) -> None:
        """Serialize checkout when the adapter supports transactions."""

    def lock_order(self, order_id: int) -> None:
        """Serialize updates to an existing order."""

    def checkout_quote(self, user_id, total, promo_code, points):
        if promo_code:
            raise RuleViolationError("Промокоды доступны в PostgreSQL")
        return cash_due(total, points, ZERO), None

    def reserve_discounts(self, order_id, user_id, promo, points):
        """Persist promo and points in the same transaction as checkout."""

    def record_paid(self, order_id: int) -> None:
        """Persist notification in the current transaction when supported."""

    @abstractmethod
    def commit(self) -> None:
        """Фиксирует все изменения одной транзакцией."""


def utc_now() -> datetime:
    """Текущее время UTC без tzinfo — так хранят время колонки DateTime проекта."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _menu_item_from_row(row: models.MenuItem) -> MenuItem:
    return MenuItem(id=row.id, name=row.name, price=row.price, is_available=row.is_available)


def _order_from_row(row: models.Order) -> Order:
    return Order(
        id=row.id,
        user_id=row.user_id,
        item_id=row.item_id,
        quantity=row.quantity,
        status=row.status,
        amount=row.amount,
        created_at=row.created_at,
    )


class SqlOrderRepository(OrderRepository):
    """
    Реализация на SQLAlchemy ORM. Бизнес-правил здесь нет —
    только чтение и запись строк таблиц users, menu_items, orders.
    """

    def __init__(self, db: Session):
        self.db = db
        self.loyalty = LoyaltyRepository(db)
        self.changed_orders = set()

    def lock_user(self, user_id: int) -> None:
        self.db.execute(select(models.User.id).where(models.User.id == user_id).with_for_update())

    def lock_order(self, order_id: int) -> None:
        self.db.execute(select(models.Order.id).where(models.Order.id == order_id).with_for_update())

    def checkout_quote(self, user_id, total, promo_code, points):
        return self.loyalty.quote(user_id, total, promo_code, points)

    def reserve_discounts(self, order_id, user_id, promo, points):
        self.loyalty.reserve(order_id, user_id, promo, points)

    def get_user_by_id(self, user_id: int) -> User | None:
        row = self.db.query(models.User).filter(models.User.id == user_id).first()
        return user_from_row(row) if row else None

    def get_menu_item_by_id(self, item_id: int) -> MenuItem | None:
        row = self.db.query(models.MenuItem).filter(models.MenuItem.id == item_id).first()
        return _menu_item_from_row(row) if row else None

    def update_user_balance(self, user_id: int, new_balance: float) -> None:
        self.db.query(models.User).filter(models.User.id == user_id).update(
            {models.User.balance: new_balance}
        )

    def save_order(self, order: Order) -> int:
        row = models.Order(
            user_id=order.user_id,
            item_id=order.item_id,
            quantity=order.quantity,
            status=order.status,
            amount=order.amount,
            created_at=order.created_at or utc_now(),
        )
        self.db.add(row)
        # flush отправляет INSERT и получает id, но транзакция ещё открыта.
        self.db.flush()
        return row.id

    def record_paid(self, order_id: int) -> None:
        if settings.EVENTS_ENABLED:
            order = self.db.get(models.Order, order_id)
            enqueue(self.db, PAID, order_id, total=order.amount)

    def get_order(self, order_id: int) -> Order | None:
        row = self.db.query(models.Order).filter(models.Order.id == order_id).first()
        return _order_from_row(row) if row else None

    def update_order_status(self, order_id: int, status: str) -> None:
        self.db.query(models.Order).filter(models.Order.id == order_id).update(
            {models.Order.status: status}
        )
        self.changed_orders.add(order_id)
        if settings.EVENTS_ENABLED:
            topic = {OrderStatus.PAID: READY, OrderStatus.CANCELLED: CANCELLED}.get(status)
            if topic:
                enqueue(self.db, topic, order_id)

    def list_by_user(self, user_id: int) -> list[Order]:
        rows = (
            self.db.query(models.Order)
            .filter(models.Order.user_id == user_id)
            .order_by(models.Order.id.desc())
            .all()
        )
        return [_order_from_row(row) for row in rows]

    def list_by_statuses(self, statuses: tuple[str, ...]) -> list[Order]:
        rows = (
            self.db.query(models.Order)
            .filter(models.Order.status.in_(statuses))
            .order_by(models.Order.id)
            .all()
        )
        return [_order_from_row(row) for row in rows]

    def order_stats(self, since: datetime, until: datetime) -> tuple[int, float]:
        count, revenue = (
            self.db.query(func.count(models.Order.id), func.coalesce(func.sum(models.Order.amount), 0.0))
            .filter(
                models.Order.created_at >= since,
                models.Order.created_at < until,
                models.Order.status != OrderStatus.CANCELLED,
            )
            .one()
        )
        return count, float(revenue)

    def commit(self) -> None:
        self.db.commit()
        for order_id in self.changed_orders:
            publish_order(order_id)
        self.changed_orders.clear()


class MemoryOrderRepository(OrderRepository):
    """Реализация в памяти процесса: для тестов и демо без PostgreSQL."""

    def __init__(self, storage: MemoryDatabase):
        self.storage = storage

    def get_user_by_id(self, user_id: int) -> User | None:
        return self.storage.snapshot(self.storage.users.get(user_id))

    def get_menu_item_by_id(self, item_id: int) -> MenuItem | None:
        return self.storage.snapshot(self.storage.menu_items.get(item_id))

    def update_user_balance(self, user_id: int, new_balance: float) -> None:
        self.storage.users[user_id].balance = new_balance

    def save_order(self, order: Order) -> int:
        stored = self.storage.snapshot(order)
        stored.id = self.storage.next_id("orders")
        stored.created_at = stored.created_at or utc_now()
        self.storage.orders[stored.id] = stored
        return stored.id

    def get_order(self, order_id: int) -> Order | None:
        return self.storage.snapshot(self.storage.orders.get(order_id))

    def update_order_status(self, order_id: int, status: str) -> None:
        self.storage.orders[order_id].status = status

    def list_by_user(self, user_id: int) -> list[Order]:
        orders = [o for o in self.storage.orders.values() if o.user_id == user_id]
        return [self.storage.snapshot(o) for o in sorted(orders, key=lambda o: -o.id)]

    def list_by_statuses(self, statuses: tuple[str, ...]) -> list[Order]:
        orders = [o for o in self.storage.orders.values() if o.status in statuses]
        return [self.storage.snapshot(o) for o in sorted(orders, key=lambda o: o.id)]

    def order_stats(self, since: datetime, until: datetime) -> tuple[int, float]:
        orders = [
            o for o in self.storage.orders.values()
            if since <= o.created_at < until and o.status != OrderStatus.CANCELLED
        ]
        return len(orders), float(sum(o.amount for o in orders))

    def commit(self) -> None:
        # В памяти изменения применяются сразу, фиксировать нечего.
        pass
