"""
Инфраструктурный слой модуля menu.

MenuRepository — абстрактный интерфейс (ABC) хранилища блюд и категорий,
SqlMenuRepository — реализация на SQLAlchemy/PostgreSQL.
MemoryMenuRepository — реализация в памяти процесса (тесты, демо без СУБД).
"""
from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from app import models
from app.core.memory_db import MemoryDatabase
from app.entities import Category, CategoryMenu, MenuItem


class MenuRepository(ABC):

    @abstractmethod
    def get_by_id(self, item_id: int) -> MenuItem | None:
        """Блюдо по id или None."""

    @abstractmethod
    def get_by_name(self, name: str) -> MenuItem | None:
        """Блюдо по точному названию или None."""

    @abstractmethod
    def list_all(self) -> list[MenuItem]:
        """Все блюда по порядку id."""

    @abstractmethod
    def add(self, item: MenuItem) -> int:
        """Добавляет блюдо и возвращает его id."""

    @abstractmethod
    def save(self, item: MenuItem) -> None:
        """Сохраняет изменения существующего блюда."""

    @abstractmethod
    def list_categories(self) -> list[Category]:
        """Все категории по порядку id."""

    @abstractmethod
    def get_category(self, category_id: int) -> Category | None:
        """Категория по id или None."""

    @abstractmethod
    def get_category_by_name(self, name: str) -> Category | None:
        """Категория по точному названию или None."""

    @abstractmethod
    def get_category_menu(self, category_id: int) -> CategoryMenu | None:
        """Категория вместе с её блюдами или None, если категории нет."""

    @abstractmethod
    def add_category(self, category: Category) -> int:
        """Добавляет категорию и возвращает её id."""

    @abstractmethod
    def commit(self) -> None:
        """Фиксирует изменения."""


def _item_from_row(row: models.MenuItem) -> MenuItem:
    return MenuItem(
        id=row.id,
        name=row.name,
        price=row.price,
        is_available=row.is_available,
        category_id=row.category_id,
    )


def _category_from_row(row: models.Category) -> Category:
    return Category(id=row.id, name=row.name)


class SqlMenuRepository(MenuRepository):

    def __init__(self, db: Session):
        self.db = db

    def get_by_id(self, item_id: int) -> MenuItem | None:
        row = self.db.query(models.MenuItem).filter(models.MenuItem.id == item_id).first()
        return _item_from_row(row) if row else None

    def get_by_name(self, name: str) -> MenuItem | None:
        row = self.db.query(models.MenuItem).filter(models.MenuItem.name == name).first()
        return _item_from_row(row) if row else None

    def list_all(self) -> list[MenuItem]:
        rows = self.db.query(models.MenuItem).order_by(models.MenuItem.id).all()
        return [_item_from_row(row) for row in rows]

    def add(self, item: MenuItem) -> int:
        row = models.MenuItem(
            name=item.name,
            price=item.price,
            is_available=item.is_available,
            category_id=item.category_id,
        )
        self.db.add(row)
        self.db.flush()
        return row.id

    def save(self, item: MenuItem) -> None:
        self.db.query(models.MenuItem).filter(models.MenuItem.id == item.id).update(
            {
                models.MenuItem.name: item.name,
                models.MenuItem.price: item.price,
                models.MenuItem.is_available: item.is_available,
                models.MenuItem.category_id: item.category_id,
            }
        )

    def list_categories(self) -> list[Category]:
        rows = self.db.query(models.Category).order_by(models.Category.id).all()
        return [_category_from_row(row) for row in rows]

    def get_category(self, category_id: int) -> Category | None:
        row = self.db.get(models.Category, category_id)
        return _category_from_row(row) if row else None

    def get_category_by_name(self, name: str) -> Category | None:
        row = self.db.query(models.Category).filter(models.Category.name == name).first()
        return _category_from_row(row) if row else None

    def get_category_menu(self, category_id: int) -> CategoryMenu | None:
        category = self.db.get(models.Category, category_id)
        if category is None:
            return None
        rows = (
            self.db.query(models.MenuItem)
            .filter(models.MenuItem.category_id == category_id)
            .order_by(models.MenuItem.name)
            .all()
        )
        return CategoryMenu(_category_from_row(category), [_item_from_row(r) for r in rows])

    def add_category(self, category: Category) -> int:
        row = models.Category(name=category.name)
        self.db.add(row)
        self.db.flush()
        return row.id

    def commit(self) -> None:
        self.db.commit()


class MemoryMenuRepository(MenuRepository):
    """Реализация в памяти процесса."""

    def __init__(self, storage: MemoryDatabase):
        self.storage = storage

    def get_by_id(self, item_id: int) -> MenuItem | None:
        return self.storage.snapshot(self.storage.menu_items.get(item_id))

    def get_by_name(self, name: str) -> MenuItem | None:
        found = next((i for i in self.storage.menu_items.values() if i.name == name), None)
        return self.storage.snapshot(found)

    def list_all(self) -> list[MenuItem]:
        return [self.storage.snapshot(i) for _, i in sorted(self.storage.menu_items.items())]

    def add(self, item: MenuItem) -> int:
        stored = self.storage.snapshot(item)
        stored.id = self.storage.next_id("menu_items")
        self.storage.menu_items[stored.id] = stored
        return stored.id

    def save(self, item: MenuItem) -> None:
        self.storage.menu_items[item.id] = self.storage.snapshot(item)

    def list_categories(self) -> list[Category]:
        return [self.storage.snapshot(c) for _, c in sorted(self.storage.categories.items())]

    def get_category(self, category_id: int) -> Category | None:
        return self.storage.snapshot(self.storage.categories.get(category_id))

    def get_category_by_name(self, name: str) -> Category | None:
        found = next((c for c in self.storage.categories.values() if c.name == name), None)
        return self.storage.snapshot(found)

    def get_category_menu(self, category_id: int) -> CategoryMenu | None:
        category = self.storage.categories.get(category_id)
        if category is None:
            return None
        items = [i for i in self.storage.menu_items.values() if i.category_id == category_id]
        return CategoryMenu(
            self.storage.snapshot(category),
            [self.storage.snapshot(i) for i in sorted(items, key=lambda i: i.name)],
        )

    def add_category(self, category: Category) -> int:
        stored = self.storage.snapshot(category)
        stored.id = self.storage.next_id("categories")
        self.storage.categories[stored.id] = stored
        return stored.id

    def commit(self) -> None:
        pass
