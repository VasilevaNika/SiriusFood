"""Unit-тесты MenuService без СУБД."""
import pytest

from app.entities import MenuItem
from app.entities.errors import NotFoundError, RuleViolationError
from app.modules.menu.repository import MemoryMenuRepository
from app.modules.menu.service import MenuService


@pytest.fixture
def service(storage) -> MenuService:
    return MenuService(MemoryMenuRepository(storage))


def test_create_item(service, storage):
    item_id = service.create_item("Сырники", 140.0)

    assert storage.menu_items[item_id].is_available is True


def test_create_item_with_existing_name(service):
    service.create_item("Сырники", 140.0)

    with pytest.raises(RuleViolationError, match="уже существует"):
        service.create_item("Сырники", 150.0)


def test_update_changes_only_passed_fields(service, storage):
    storage.menu_items[1] = MenuItem(id=1, name="Компот", price=40.0)

    service.update_item(1, is_available=False)

    assert storage.menu_items[1] == MenuItem(id=1, name="Компот", price=40.0, is_available=False)


def test_update_unknown_item(service):
    with pytest.raises(NotFoundError):
        service.update_item(7, price=10.0)


def test_update_with_non_positive_price(service, storage):
    storage.menu_items[1] = MenuItem(id=1, name="Компот", price=40.0)

    with pytest.raises(RuleViolationError, match="положительной"):
        service.update_item(1, price=0)

    assert storage.menu_items[1].price == 40.0


def test_category_with_items(service):
    soups = service.create_category("Супы")
    service.create_item("Борщ", 150.0, category_id=soups)
    service.create_item("Щи", 130.0, category_id=soups)
    service.create_item("Компот", 40.0)

    category_menu = service.get_category_menu(soups)

    assert category_menu.category.name == "Супы"
    assert [item.name for item in category_menu.items] == ["Борщ", "Щи"]


def test_category_rules(service):
    service.create_category("Супы")

    with pytest.raises(RuleViolationError, match="уже существует"):
        service.create_category("Супы")
    with pytest.raises(NotFoundError, match="Категория"):
        service.get_category_menu(42)
    with pytest.raises(NotFoundError, match="Категория"):
        service.create_item("Борщ", 150.0, category_id=42)
