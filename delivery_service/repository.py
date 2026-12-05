"""
Хранилище микросервиса доставки (асинхронное).

Модуль переехал сюда из монолита (app/modules/delivery/repository.py) — это и есть
«вырезание» по Strangler Fig: таблицей deliveries теперь владеет микросервис,
монолит к ней больше не обращается.

DeliveryRepository — абстракция (ABC) с async-методами.
SqlDeliveryRepository — PostgreSQL через SQLAlchemy. Драйвер psycopg2 синхронный,
поэтому каждый запрос уходит в пул потоков (asyncio.to_thread): event loop
gRPC-сервера не блокируется, пока база отвечает.
MemoryDeliveryRepository — в памяти процесса (тесты, STORAGE_BACKEND=memory).

Компромисс учебного проекта: БД у монолита и микросервиса общая, поэтому сервис
читает orders и users (статус заказа, роль курьера, владелец заказа). В «идеальном»
микросервисе у него была бы своя база, а эти данные приходили бы событиями.
"""
import asyncio
from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from app import models
from app.core.shipment_snapshot import write_shipment_status
from app.core.memory_db import MemoryDatabase
from app.entities import Delivery, DeliveryStatus, Order, User


class DeliveryRepository(ABC):

    @abstractmethod
    async def get_order(self, order_id: int) -> Order | None:
        """Заказ по id или None."""

    @abstractmethod
    async def get_user(self, user_id: int) -> User | None:
        """Пользователь (курьер) по id или None."""

    @abstractmethod
    async def has_active_delivery(self, courier_id: int) -> bool:
        """Есть ли у курьера доставка в статусе in_progress или on_the_way."""

    @abstractmethod
    async def add_delivery(self, delivery: Delivery) -> int:
        """Добавляет доставку и возвращает её id."""

    @abstractmethod
    async def get_delivery(self, delivery_id: int) -> Delivery | None:
        """Доставка по id или None (с заполненным customer_id)."""

    @abstractmethod
    async def get_by_order(self, order_id: int) -> Delivery | None:
        """Последняя доставка заказа или None."""

    @abstractmethod
    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        """Доставки курьера, новые первыми."""

    @abstractmethod
    async def save_delivery(self, delivery: Delivery) -> None:
        """Сохраняет изменённый статус доставки."""

    @abstractmethod
    async def set_order_status(self, order_id: int, status: str) -> None:
        """Меняет статус заказа (если заказ существует)."""

    @abstractmethod
    async def commit(self) -> None:
        """Фиксирует изменения."""


def _delivery_from_row(row: models.Delivery) -> Delivery:
    return Delivery(
        id=row.id,
        order_id=row.order_id,
        courier_id=row.courier_id,
        status=row.status,
        customer_id=row.order.user_id if row.order is not None else None,
    )


def _user_from_row(row: models.User) -> User:
    # Микросервису нужны только роль и блокировка курьера — без пароля и баланса.
    # row.role — связанная строка таблицы roles, имя роли — в её поле name.
    return User(id=row.id, email=row.email, role=row.role.name, is_blocked=row.is_blocked)


class SqlDeliveryRepository(DeliveryRepository):

    def __init__(self, db: Session):
        self.db = db

    async def get_order(self, order_id: int) -> Order | None:
        return await asyncio.to_thread(self._get_order, order_id)

    async def get_user(self, user_id: int) -> User | None:
        return await asyncio.to_thread(self._get_user, user_id)

    async def has_active_delivery(self, courier_id: int) -> bool:
        return await asyncio.to_thread(self._has_active_delivery, courier_id)

    async def add_delivery(self, delivery: Delivery) -> int:
        return await asyncio.to_thread(self._add_delivery, delivery)

    async def get_delivery(self, delivery_id: int) -> Delivery | None:
        return await asyncio.to_thread(self._get_delivery, delivery_id)

    async def get_by_order(self, order_id: int) -> Delivery | None:
        return await asyncio.to_thread(self._get_by_order, order_id)

    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        return await asyncio.to_thread(self._list_by_courier, courier_id)

    async def save_delivery(self, delivery: Delivery) -> None:
        await asyncio.to_thread(self._save_delivery, delivery)

    async def set_order_status(self, order_id: int, status: str) -> None:
        await asyncio.to_thread(self._set_order_status, order_id, status)

    async def commit(self) -> None:
        await asyncio.to_thread(self.db.commit)

    # --- синхронные операции с ORM, выполняются в пуле потоков ---

    def _get_order(self, order_id: int) -> Order | None:
        row = self.db.query(models.Order).filter(models.Order.id == order_id).first()
        if row is None:
            return None
        return Order(
            id=row.id,
            user_id=row.user_id,
            item_id=row.item_id,
            quantity=row.quantity,
            status=row.status,
            amount=row.amount,
        )

    def _get_user(self, user_id: int) -> User | None:
        row = self.db.query(models.User).filter(models.User.id == user_id).first()
        return _user_from_row(row) if row else None

    def _has_active_delivery(self, courier_id: int) -> bool:
        return (
            self.db.query(models.Delivery)
            .filter(
                models.Delivery.courier_id == courier_id,
                models.Delivery.status.in_(DeliveryStatus.ACTIVE),
            )
            .first()
            is not None
        )

    def _add_delivery(self, delivery: Delivery) -> int:
        row = models.Delivery(
            order_id=delivery.order_id,
            courier_id=delivery.courier_id,
            status=delivery.status,
        )
        self.db.add(row)
        self.db.flush()
        write_shipment_status(self.db, row.order_id, row.id, row.status)
        return row.id

    def _get_delivery(self, delivery_id: int) -> Delivery | None:
        row = self.db.query(models.Delivery).filter(models.Delivery.id == delivery_id).first()
        return _delivery_from_row(row) if row else None

    def _get_by_order(self, order_id: int) -> Delivery | None:
        row = (
            self.db.query(models.Delivery)
            .filter(models.Delivery.order_id == order_id)
            .order_by(models.Delivery.id.desc())
            .first()
        )
        return _delivery_from_row(row) if row else None

    def _list_by_courier(self, courier_id: int) -> list[Delivery]:
        rows = (
            self.db.query(models.Delivery)
            .filter(models.Delivery.courier_id == courier_id)
            .order_by(models.Delivery.id.desc())
            .all()
        )
        return [_delivery_from_row(row) for row in rows]

    def _save_delivery(self, delivery: Delivery) -> None:
        self.db.query(models.Delivery).filter(models.Delivery.id == delivery.id).update(
            {models.Delivery.status: delivery.status}
        )
        write_shipment_status(self.db, delivery.order_id, delivery.id, delivery.status)

    def _set_order_status(self, order_id: int, status: str) -> None:
        self.db.query(models.Order).filter(models.Order.id == order_id).update(
            {models.Order.status: status}
        )


class MemoryDeliveryRepository(DeliveryRepository):

    def __init__(self, storage: MemoryDatabase):
        self.storage = storage

    def _read(self, delivery: Delivery | None) -> Delivery | None:
        delivery = self.storage.snapshot(delivery)
        if delivery is not None:
            order = self.storage.orders.get(delivery.order_id)
            delivery.customer_id = order.user_id if order is not None else None
        return delivery

    async def get_order(self, order_id: int) -> Order | None:
        return self.storage.snapshot(self.storage.orders.get(order_id))

    async def get_user(self, user_id: int) -> User | None:
        return self.storage.snapshot(self.storage.users.get(user_id))

    async def has_active_delivery(self, courier_id: int) -> bool:
        return any(
            d.courier_id == courier_id and d.status in DeliveryStatus.ACTIVE
            for d in list(self.storage.deliveries.values())
        )

    async def add_delivery(self, delivery: Delivery) -> int:
        stored = self.storage.snapshot(delivery)
        stored.id = self.storage.next_id("deliveries")
        self.storage.deliveries[stored.id] = stored
        return stored.id

    async def get_delivery(self, delivery_id: int) -> Delivery | None:
        return self._read(self.storage.deliveries.get(delivery_id))

    async def get_by_order(self, order_id: int) -> Delivery | None:
        found = [d for d in list(self.storage.deliveries.values()) if d.order_id == order_id]
        return self._read(max(found, key=lambda d: d.id)) if found else None

    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        found = [d for d in list(self.storage.deliveries.values()) if d.courier_id == courier_id]
        return [self._read(d) for d in sorted(found, key=lambda d: -d.id)]

    async def save_delivery(self, delivery: Delivery) -> None:
        self.storage.deliveries[delivery.id] = self.storage.snapshot(delivery)

    async def set_order_status(self, order_id: int, status: str) -> None:
        order = self.storage.orders.get(order_id)
        if order is not None:
            order.status = status

    async def commit(self) -> None:
        pass
