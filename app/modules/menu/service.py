"""
Слой бизнес-логики модуля menu. Без fastapi, sqlalchemy и redis.

Сервис не знает, откуда репозиторий берёт данные — из PostgreSQL или из кеша
Redis (ЛР № 4). Кеширование — деталь хранения, она целиком в слое Repository.
"""
from app.entities import Category, CategoryMenu, MenuItem
from app.entities.errors import NotFoundError, RuleViolationError
from app.modules.menu.repository import MenuRepository


class MenuService:

    def __init__(self, repository: MenuRepository):
        self.repository = repository

    def get_item(self, item_id: int) -> MenuItem:
        item = self.repository.get_by_id(item_id)
        if item is None:
            raise NotFoundError("Блюдо не найдено")
        return item

    def list_items(self) -> list[MenuItem]:
        return self.repository.list_all()

    def create_item(self, name: str, price: float, category_id: int | None = None) -> int:
        """
        Добавляет блюдо в меню и возвращает его id.
        Бизнес-правило: названия блюд в меню не повторяются.
        """
        if self.repository.get_by_name(name) is not None:
            raise RuleViolationError("Блюдо с таким названием уже существует")
        self._ensure_category_exists(category_id)

        item_id = self.repository.add(
            MenuItem(id=None, name=name, price=price, category_id=category_id)
        )
        self.repository.commit()
        return item_id

    def update_item(
        self,
        item_id: int,
        name: str | None = None,
        price: float | None = None,
        is_available: bool | None = None,
        category_id: int | None = None,
    ) -> int:
        """Частично изменяет блюдо: меняются только переданные поля."""
        item = self.repository.get_by_id(item_id)
        if item is None:
            raise NotFoundError("Блюдо не найдено")

        if price is not None:
            item.change_price(price)
        if name is not None:
            item.name = name
        if is_available is not None:
            item.is_available = is_available
        if category_id is not None:
            self._ensure_category_exists(category_id)
            item.category_id = category_id

        self.repository.save(item)
        self.repository.commit()
        return item.id

    def list_categories(self) -> list[Category]:
        return self.repository.list_categories()

    def get_category_menu(self, category_id: int) -> CategoryMenu:
        category_menu = self.repository.get_category_menu(category_id)
        if category_menu is None:
            raise NotFoundError("Категория не найдена")
        return category_menu

    def create_category(self, name: str) -> int:
        if self.repository.get_category_by_name(name) is not None:
            raise RuleViolationError("Категория с таким названием уже существует")
        category_id = self.repository.add_category(Category(id=None, name=name))
        self.repository.commit()
        return category_id

    def _ensure_category_exists(self, category_id: int | None) -> None:
        if category_id is not None and self.repository.get_category(category_id) is None:
            raise NotFoundError("Категория не найдена")
