"""
Бизнес-сущности (круг Entities модели Роберта Мартина).

Обычные dataclass-объекты: ни FastAPI, ни SQLAlchemy здесь нет.
Сервисы работают только с ними; ORM-модели из app/models.py видят лишь репозитории.
"""
from app.entities.category import Category, CategoryMenu
from app.entities.delivery import Delivery, DeliveryStatus
from app.entities.menu_item import MenuItem
from app.entities.order import Order, OrderStatus
from app.entities.role import Role
from app.entities.user import User

__all__ = [
    "Category",
    "CategoryMenu",
    "Delivery",
    "DeliveryStatus",
    "MenuItem",
    "Order",
    "OrderStatus",
    "Role",
    "User",
]
