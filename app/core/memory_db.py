"""
«База данных» в памяти процесса для in-memory репозиториев.

Все Memory*Repository работают с одним объектом MemoryDatabase, поэтому
пользователь, созданный через модуль users, виден модулю orders — как в PostgreSQL.
Наружу отдаются копии сущностей: изменение объекта в сервисе не попадает
в «таблицу», пока репозиторий явно его не сохранит.
"""
import threading
from copy import copy
from typing import TypeVar

T = TypeVar("T")


class MemoryDatabase:

    def __init__(self):
        self.lock = threading.RLock()
        self.clear()

    def clear(self) -> None:
        """Удаляет все данные (нужно тестам)."""
        self.users: dict[int, object] = {}
        self.categories: dict[int, object] = {}
        self.menu_items: dict[int, object] = {}
        self.orders: dict[int, object] = {}
        self.deliveries: dict[int, object] = {}
        # Ключ — SHA-256 от refresh-токена.
        self.refresh_tokens: dict[str, object] = {}
        self._last_ids: dict[str, int] = {}

    def next_id(self, table: str) -> int:
        """Аналог SERIAL: следующий id для таблицы."""
        with self.lock:
            self._last_ids[table] = self._last_ids.get(table, 0) + 1
            return self._last_ids[table]

    @staticmethod
    def snapshot(entity: T | None) -> T | None:
        return copy(entity) if entity is not None else None


memory_db = MemoryDatabase()
