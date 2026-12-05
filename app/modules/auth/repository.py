"""
Инфраструктурный слой модуля auth: пользователи для входа и выданные refresh-токены.

AuthRepository — абстрактный интерфейс (ABC),
SqlAuthRepository — SQLAlchemy/PostgreSQL, MemoryAuthRepository — память процесса.
"""
from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy.orm import Session

from app import models
from app.core.memory_db import MemoryDatabase
from app.entities import User
from app.entities.refresh_token import RefreshTokenRecord
from app.modules.users.repository import user_from_row


class AuthRepository(ABC):

    @abstractmethod
    def get_user_by_email(self, email: str) -> User | None:
        """Пользователь по email или None."""

    @abstractmethod
    def get_user_by_id(self, user_id: int) -> User | None:
        """Пользователь по id или None."""

    @abstractmethod
    def add_refresh_token(self, record: RefreshTokenRecord) -> None:
        """Сохраняет запись о выданном refresh-токене."""

    @abstractmethod
    def get_refresh_token(self, token_hash: str) -> RefreshTokenRecord | None:
        """Запись по хешу токена или None."""

    @abstractmethod
    def revoke_refresh_token(self, record_id: int) -> bool:
        """
        Отзывает токен. Возвращает True, если именно этот вызов его отозвал,
        и False, если токен уже был отозван раньше (проверка и запись атомарны).
        """

    @abstractmethod
    def revoke_all_refresh_tokens(self, user_id: int) -> None:
        """Отзывает все refresh-токены пользователя — завершает все его сессии."""

    @abstractmethod
    def delete_expired_refresh_tokens(self, before: datetime) -> int:
        """Удаляет записи токенов, истёкших раньше before. Возвращает, сколько удалено."""

    @abstractmethod
    def commit(self) -> None:
        """Фиксирует изменения."""


def _record_from_row(row: models.RefreshToken) -> RefreshTokenRecord:
    return RefreshTokenRecord(
        id=row.id,
        user_id=row.user_id,
        token_hash=row.token_hash,
        expires_at=row.expires_at,
        is_revoked=row.is_revoked,
    )


class SqlAuthRepository(AuthRepository):

    def __init__(self, db: Session):
        self.db = db

    def get_user_by_email(self, email: str) -> User | None:
        row = self.db.query(models.User).filter(models.User.email == email).first()
        return user_from_row(row) if row else None

    def get_user_by_id(self, user_id: int) -> User | None:
        row = self.db.query(models.User).filter(models.User.id == user_id).first()
        return user_from_row(row) if row else None

    def add_refresh_token(self, record: RefreshTokenRecord) -> None:
        self.db.add(
            models.RefreshToken(
                user_id=record.user_id,
                token_hash=record.token_hash,
                expires_at=record.expires_at,
                is_revoked=record.is_revoked,
            )
        )
        self.db.flush()

    def get_refresh_token(self, token_hash: str) -> RefreshTokenRecord | None:
        row = (
            self.db.query(models.RefreshToken)
            .filter(models.RefreshToken.token_hash == token_hash)
            .first()
        )
        return _record_from_row(row) if row else None

    def revoke_refresh_token(self, record_id: int) -> bool:
        # UPDATE ... WHERE is_revoked = false: из двух одновременных запросов
        # с одним токеном строку изменит только один.
        changed = (
            self.db.query(models.RefreshToken)
            .filter(models.RefreshToken.id == record_id, models.RefreshToken.is_revoked.is_(False))
            .update({models.RefreshToken.is_revoked: True}, synchronize_session=False)
        )
        return changed == 1

    def revoke_all_refresh_tokens(self, user_id: int) -> None:
        self.db.query(models.RefreshToken).filter(
            models.RefreshToken.user_id == user_id
        ).update({models.RefreshToken.is_revoked: True}, synchronize_session=False)

    def delete_expired_refresh_tokens(self, before: datetime) -> int:
        return (
            self.db.query(models.RefreshToken)
            .filter(models.RefreshToken.expires_at < before)
            .delete(synchronize_session=False)
        )

    def commit(self) -> None:
        self.db.commit()


class MemoryAuthRepository(AuthRepository):

    def __init__(self, storage: MemoryDatabase):
        self.storage = storage

    def get_user_by_email(self, email: str) -> User | None:
        found = next((u for u in self.storage.users.values() if u.email == email), None)
        return self.storage.snapshot(found)

    def get_user_by_id(self, user_id: int) -> User | None:
        return self.storage.snapshot(self.storage.users.get(user_id))

    def add_refresh_token(self, record: RefreshTokenRecord) -> None:
        stored = self.storage.snapshot(record)
        stored.id = self.storage.next_id("refresh_tokens")
        self.storage.refresh_tokens[stored.token_hash] = stored

    def get_refresh_token(self, token_hash: str) -> RefreshTokenRecord | None:
        return self.storage.snapshot(self.storage.refresh_tokens.get(token_hash))

    def revoke_refresh_token(self, record_id: int) -> bool:
        with self.storage.lock:
            record = next(r for r in self.storage.refresh_tokens.values() if r.id == record_id)
            if record.is_revoked:
                return False
            record.is_revoked = True
            return True

    def revoke_all_refresh_tokens(self, user_id: int) -> None:
        for record in self.storage.refresh_tokens.values():
            if record.user_id == user_id:
                record.is_revoked = True

    def delete_expired_refresh_tokens(self, before: datetime) -> int:
        with self.storage.lock:
            expired = [h for h, r in self.storage.refresh_tokens.items() if r.expires_at < before]
            for token_hash in expired:
                del self.storage.refresh_tokens[token_hash]
            return len(expired)

    def commit(self) -> None:
        pass
