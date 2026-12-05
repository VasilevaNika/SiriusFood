"""Категория меню («Супы», «Горячее», «Напитки»...)."""
from dataclasses import dataclass, field

from app.entities.menu_item import MenuItem


@dataclass
class Category:
    id: int | None
    name: str


@dataclass
class CategoryMenu:
    """Категория вместе с её блюдами — то, что показывает GET /menu/categories/{id}."""
    category: Category
    items: list[MenuItem] = field(default_factory=list)
