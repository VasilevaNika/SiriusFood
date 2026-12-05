"""
Инфраструктурный слой модуля users.

UserRepository — абстрактный интерфейс (ABC) хранилища пользователей,
SqlUserRepository — реализация на SQLAlchemy/PostgreSQL.
MemoryUserRepository — реализация в памяти процесса (тесты, демо без СУБД).
"""
from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from app import models
from app.core.memory_db import MemoryDatabase
from app.entities import User


class UserRepository(ABC):

    @abstractmethod
    def get_by_id(self, user_id: int) -> User | None:
        """Пользователь по id или None."""

    def release_read(self) -> None:
        """Return any connection checked out for the authentication read."""

    @abstractmethod
    def get_by_email(self, email: str) -> User | None:
        """Пользователь по email или None."""

    @abstractmethod
    def add(self, user: User) -> User:
        """Добавляет нового пользователя и возвращает его с присвоенным id."""

    @abstractmethod
    def update_balance(self, user_id: int, new_balance: float) -> None:
        """Записывает новый баланс пользователя."""

    @abstractmethod
    def update_access(self, user: User) -> None:
        """Записывает роль, признак блокировки и хеш пароля пользователя."""

    @abstractmethod
    def commit(self) -> None:
        """Фиксирует изменения."""


def user_from_row(row: models.User) -> User:
    """ORM-строка users → сущность User. Используется и другими модулями."""
    return User(
        id=row.id,
        email=row.email,
        phone=row.phone,
        balance=row.balance,
        is_blocked=row.is_blocked,
        role=row.role.name,
        password_hash=row.password_hash,
    )


class SqlUserRepository(UserRepository):

    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, user_id: int) -> User | None:
        row = self.db.query(models.User).filter(models.User.id == user_id).first()
        return user_from_row(row) if row else None

    def release_read(self) -> None:
        self.db.rollback()

    def get_by_email(self, email: str) -> User | None:
        row = self.db.query(models.User).filter(models.User.email == email).first()
        return user_from_row(row) if row else None

    def add(self, user: User) -> User:
        row = models.User(
            email=user.email,
            phone=user.phone,
            balance=user.balance,
            is_blocked=user.is_blocked,
            password_hash=user.password_hash,
            role_id=self._role_id(user.role),
        )
        self.db.add(row)
        self.db.flush()
        return user_from_row(row)

    def update_balance(self, user_id: int, new_balance: float) -> None:
        self.db.query(models.User).filter(models.User.id == user_id).update(
            {models.User.balance: new_balance}
        )

    def update_access(self, user: User) -> None:
        self.db.query(models.User).filter(models.User.id == user.id).update(
            {
                models.User.role_id: self._role_id(user.role),
                models.User.is_blocked: user.is_blocked,
                models.User.password_hash: user.password_hash,
            }
        )

    def commit(self) -> None:
        self.db.commit()

    def _role_id(self, role_name: str) -> int:
        return self.db.query(models.Role.id).filter(models.Role.name == role_name).scalar()


class MemoryUserRepository(UserRepository):
    """Реализация в памяти процесса."""

    def __init__(self, storage: MemoryDatabase):
        self.storage = storage

    def get_by_id(self, user_id: int) -> User | None:
        return self.storage.snapshot(self.storage.users.get(user_id))

    def get_by_email(self, email: str) -> User | None:
        found = next((u for u in self.storage.users.values() if u.email == email), None)
        return self.storage.snapshot(found)

    def add(self, user: User) -> User:
        stored = self.storage.snapshot(user)
        stored.id = self.storage.next_id("users")
        self.storage.users[stored.id] = stored
        return self.storage.snapshot(stored)

    def update_balance(self, user_id: int, new_balance: float) -> None:
        self.storage.users[user_id].balance = new_balance

    def update_access(self, user: User) -> None:
        stored = self.storage.users[user.id]
        stored.role = user.role
        stored.is_blocked = user.is_blocked
        stored.password_hash = user.password_hash

    def commit(self) -> None:
        pass
