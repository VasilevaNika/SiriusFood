"""
Unit-тесты OrderService. СУБД не нужна: сервис получает
in-memory репозиторий или мок вместо PostgreSQL.
"""
from unittest.mock import create_autospec

import pytest

from app.entities import MenuItem, User
from app.entities.errors import AccessDeniedError, NotFoundError, RuleViolationError
from app.modules.orders.repository import MemoryOrderRepository, OrderRepository
from app.modules.orders.service import OrderService


@pytest.fixture
def service(storage) -> OrderService:
    storage.users[1] = User(id=1, email="student@sirius.ru", balance=500.0)
    storage.menu_items[1] = MenuItem(id=1, name="Плов", price=120.0)
    storage.menu_items[2] = MenuItem(id=2, name="Суп дня", price=90.0, is_available=False)
    return OrderService(MemoryOrderRepository(storage))


def test_create_order_charges_balance(service, storage):
    order_id = service.create_order(user_id=1, item_id=1, quantity=3)

    assert order_id == 1
    assert storage.users[1].balance == pytest.approx(140.0)
    assert storage.orders[order_id].status == "processing"


def test_unknown_user(service):
    with pytest.raises(NotFoundError, match="Пользователь не найден"):
        service.create_order(user_id=99, item_id=1, quantity=1)


def test_unknown_item(service):
    with pytest.raises(NotFoundError, match="Блюдо не найдено"):
        service.create_order(user_id=1, item_id=99, quantity=1)


def test_unavailable_item(service):
    with pytest.raises(RuleViolationError, match="Блюдо недоступно"):
        service.create_order(user_id=1, item_id=2, quantity=1)


def test_not_enough_money_keeps_balance(service, storage):
    with pytest.raises(RuleViolationError, match="Недостаточно средств"):
        service.create_order(user_id=1, item_id=1, quantity=5)

    assert storage.users[1].balance == 500.0
    assert storage.orders == {}


def test_nothing_is_written_when_rule_is_violated():
    """Мок-репозиторий: при нарушении правила сервис ничего не сохраняет и не коммитит."""
    repository = create_autospec(OrderRepository, instance=True)
    repository.get_user_by_id.return_value = User(id=1, email="s@sirius.ru", balance=10.0)
    repository.get_menu_item_by_id.return_value = MenuItem(id=1, name="Плов", price=120.0)

    with pytest.raises(RuleViolationError):
        OrderService(repository).create_order(user_id=1, item_id=1, quantity=1)

    repository.update_user_balance.assert_not_called()
    repository.save_order.assert_not_called()
    repository.commit.assert_not_called()


def test_owner_cancels_order_and_gets_money_back(service, storage):
    order_id = service.create_order(user_id=1, item_id=1, quantity=2)
    owner = storage.users[1]

    service.cancel_order(order_id, owner)

    assert storage.orders[order_id].status == "cancelled"
    assert storage.users[1].balance == 500.0


def test_stranger_cannot_cancel_order(service, storage):
    order_id = service.create_order(user_id=1, item_id=1, quantity=1)
    stranger = User(id=2, email="other@sirius.ru")

    with pytest.raises(AccessDeniedError):
        service.cancel_order(order_id, stranger)
    assert storage.orders[order_id].status == "processing"


def test_admin_can_cancel_any_order(service, storage):
    order_id = service.create_order(user_id=1, item_id=1, quantity=1)

    service.cancel_order(order_id, User(id=9, email="admin@sirius.ru", role="admin"))

    assert storage.orders[order_id].status == "cancelled"


def test_confirmed_order_cannot_be_cancelled(service, storage):
    order_id = service.create_order(user_id=1, item_id=1, quantity=1)
    service.confirm_order(order_id)

    with pytest.raises(RuleViolationError):
        service.cancel_order(order_id, storage.users[1])
