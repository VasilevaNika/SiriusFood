"""
Unit-тесты DeliveryService монолита: проверки прав (IDOR) поверх DeliveryGateway.
Шлюз подменён фейком — сервису всё равно, сеть за ним или нет.
"""
import asyncio

import pytest

from app.entities import Delivery, User
from app.entities.errors import AccessDeniedError, NotFoundError
from app.modules.delivery.repository import DeliveryGateway
from app.modules.delivery.service import DeliveryService

COURIER = User(id=10, email="courier@sirius.ru", role="courier")
OTHER_COURIER = User(id=11, email="other@sirius.ru", role="courier")
OWNER = User(id=1, email="owner@sirius.ru")
STRANGER = User(id=2, email="stranger@sirius.ru")
ADMIN = User(id=3, email="admin@sirius.ru", role="admin")


class FakeGateway(DeliveryGateway):

    def __init__(self):
        self.deliveries = {5: Delivery(id=5, order_id=1, courier_id=10, status="in_progress", customer_id=1)}
        self.calls: list[tuple] = []

    async def assign_courier(self, order_id, courier_id):
        self.calls.append(("assign", order_id, courier_id))
        return Delivery(id=7, order_id=order_id, courier_id=courier_id, status="in_progress")

    async def start_route(self, delivery_id):
        self.calls.append(("start_route", delivery_id))
        self.deliveries[delivery_id].status = "on_the_way"
        return self.deliveries[delivery_id]

    async def complete_delivery(self, delivery_id):
        self.calls.append(("complete", delivery_id))
        return "completed"

    async def get_delivery(self, delivery_id):
        if delivery_id not in self.deliveries:
            raise NotFoundError("Доставка не найдена")
        return self.deliveries[delivery_id]

    async def get_by_order(self, order_id):
        raise NotImplementedError

    async def list_by_courier(self, courier_id):
        return [d for d in self.deliveries.values() if d.courier_id == courier_id]


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def service(gateway) -> DeliveryService:
    return DeliveryService(gateway)


def test_assign_returns_delivery_id(service, gateway):
    assert asyncio.run(service.assign_courier(1, 10)) == 7
    assert gateway.calls == [("assign", 1, 10)]


@pytest.mark.parametrize("user", [COURIER, ADMIN])
def test_assigned_courier_or_admin_can_complete(service, gateway, user):
    asyncio.run(service.complete_delivery(5, user))
    assert gateway.calls == [("complete", 5)]


def test_foreign_courier_cannot_complete_or_start(service, gateway):
    with pytest.raises(AccessDeniedError):
        asyncio.run(service.complete_delivery(5, OTHER_COURIER))
    with pytest.raises(AccessDeniedError):
        asyncio.run(service.start_route(5, OTHER_COURIER))
    assert gateway.calls == []  # до микросервиса изменение не дошло


def test_start_route(service):
    assert asyncio.run(service.start_route(5, COURIER)).status == "on_the_way"


def test_delivery_visibility(service):
    for user in (OWNER, COURIER, ADMIN):
        assert asyncio.run(service.get_delivery(5, user)).id == 5
    with pytest.raises(AccessDeniedError):
        asyncio.run(service.get_delivery(5, STRANGER))
    with pytest.raises(AccessDeniedError):
        asyncio.run(service.get_delivery(5, OTHER_COURIER))


def test_not_found_passes_through(service):
    with pytest.raises(NotFoundError):
        asyncio.run(service.get_delivery(99, ADMIN))


def test_courier_sees_only_own_deliveries(service):
    assert [d.id for d in asyncio.run(service.list_courier_deliveries(COURIER))] == [5]
    assert asyncio.run(service.list_courier_deliveries(OTHER_COURIER)) == []
