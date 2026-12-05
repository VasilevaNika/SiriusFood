"""
Unit-тесты бизнес-логики микросервиса доставки (delivery_service/logic.py).
Без gRPC, без СУБД и без Redis: хранилище в памяти.
"""
import asyncio

import pytest

from app.entities import Delivery, Order, User
from app.entities.errors import ForbiddenError, NotFoundError, RuleViolationError
from delivery_service.logic import DeliveryLogic
from delivery_service.notifier import MemoryDeliveryNotifier
from delivery_service.repository import MemoryDeliveryRepository
from delivery_service.tracking import StatusHub


@pytest.fixture
def notifier() -> MemoryDeliveryNotifier:
    return MemoryDeliveryNotifier()


@pytest.fixture
def hub() -> StatusHub:
    return StatusHub()


@pytest.fixture
def logic(storage, notifier, hub) -> DeliveryLogic:
    storage.users[10] = User(id=10, email="courier@sirius.ru", role="courier")
    storage.users[11] = User(id=11, email="blocked@sirius.ru", role="courier", is_blocked=True)
    storage.users[12] = User(id=12, email="student@sirius.ru")
    storage.orders[1] = Order(id=1, user_id=12, item_id=1, quantity=1, status="paid")
    storage.orders[2] = Order(id=2, user_id=12, item_id=1, quantity=1, status="processing")
    return DeliveryLogic(MemoryDeliveryRepository(storage), notifier, hub)


def test_assign_courier_publishes_event(logic, storage, notifier):
    delivery = asyncio.run(logic.assign_courier(order_id=1, courier_id=10))

    assert storage.deliveries[delivery.id].status == "in_progress"
    assert delivery.customer_id == 12
    assert notifier.events == [("courier_assigned", delivery.id)]


def test_assign_requires_paid_order(logic):
    with pytest.raises(RuleViolationError, match="оплаченный"):
        asyncio.run(logic.assign_courier(order_id=2, courier_id=10))


def test_assign_unknown_order_or_courier(logic):
    with pytest.raises(NotFoundError, match="Заказ"):
        asyncio.run(logic.assign_courier(order_id=99, courier_id=10))
    with pytest.raises(NotFoundError, match="Курьер"):
        asyncio.run(logic.assign_courier(order_id=1, courier_id=99))


def test_assign_blocked_courier(logic):
    with pytest.raises(ForbiddenError):
        asyncio.run(logic.assign_courier(order_id=1, courier_id=11))


def test_only_courier_role_can_be_assigned(logic):
    with pytest.raises(RuleViolationError, match="courier"):
        asyncio.run(logic.assign_courier(order_id=1, courier_id=12))


@pytest.mark.parametrize("status", ["in_progress", "on_the_way"])
def test_courier_has_only_one_active_delivery(logic, storage, status):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status=status)

    with pytest.raises(RuleViolationError, match="активная доставка"):
        asyncio.run(logic.assign_courier(order_id=1, courier_id=10))


def test_start_route_then_complete(logic, storage, notifier):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    assert asyncio.run(logic.start_route(5)).status == "on_the_way"
    assert asyncio.run(logic.complete_delivery(5)).status == "completed"

    assert storage.deliveries[5].status == "completed"
    assert storage.orders[1].status == "delivered"
    assert notifier.events == [("route_started", 5), ("delivery_completed", 5)]


def test_start_route_only_from_in_progress(logic, storage):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="completed")

    with pytest.raises(RuleViolationError, match="выехать нельзя"):
        asyncio.run(logic.start_route(5))


@pytest.mark.parametrize(("status", "message"), [("completed", "уже завершена"), ("cancelled", "Отменённую")])
def test_complete_finished_delivery(logic, storage, status, message):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status=status)

    with pytest.raises(RuleViolationError, match=message):
        asyncio.run(logic.complete_delivery(5))


def test_get_by_order_returns_latest_delivery(logic, storage):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="cancelled")
    storage.deliveries[6] = Delivery(id=6, order_id=1, courier_id=10, status="in_progress")

    assert asyncio.run(logic.get_by_order(1)).id == 6
    with pytest.raises(NotFoundError):
        asyncio.run(logic.get_by_order(2))


def test_chat_role(logic, storage):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    assert asyncio.run(logic.chat_role(5, 10)) == "courier"
    assert asyncio.run(logic.chat_role(5, 12)) == "customer"
    with pytest.raises(ForbiddenError):
        asyncio.run(logic.chat_role(5, 11))


def test_track_simulated_courier(logic, storage):
    """Виртуальный курьер проводит доставку по шагам; поток заканчивается на completed."""
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    async def collect():
        return [d.status async for d in logic.track(5, simulate=True, step_seconds=0.01)]

    assert asyncio.run(collect()) == ["in_progress", "on_the_way", "completed"]
    assert storage.orders[1].status == "delivered"


def test_track_finished_delivery_sends_one_status(logic, storage):
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="completed")

    async def collect():
        return [d.status async for d in logic.track(5, simulate=False, step_seconds=0.01)]

    assert asyncio.run(collect()) == ["completed"]


def test_track_receives_changes_made_by_other_calls(logic, storage, hub):
    """Статус меняет другой вызов (курьер через монолит) — подписчик получает его сразу."""
    storage.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    async def scenario():
        seen = []
        stream = logic.track(5, simulate=False, step_seconds=0.01)
        seen.append((await anext(stream)).status)
        assert hub.subscribers(5) == 1
        await logic.start_route(5)
        seen.append((await anext(stream)).status)
        await logic.complete_delivery(5)
        seen.append((await anext(stream)).status)
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
        return seen

    assert asyncio.run(scenario()) == ["in_progress", "on_the_way", "completed"]
    assert hub.subscribers(5) == 0


def test_track_unknown_delivery(logic):
    async def collect():
        return [d async for d in logic.track(99, simulate=False, step_seconds=0.01)]

    with pytest.raises(NotFoundError):
        asyncio.run(collect())
