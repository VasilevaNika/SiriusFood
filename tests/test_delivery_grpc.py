"""
Интеграционные тесты ЛР № 6: монолит и микросервис доставки общаются по настоящему gRPC.

Сервер (фикстура delivery_server из conftest) работает в фоновом потоке на
127.0.0.1:<случайный порт>; клиент — GrpcDeliveryGateway из монолита. Проверяется:
unary-методы и перевод ошибок, недоступный и зависший сервис (503/504), повторы
чтений, размыкатель цепи, server streaming (TrackDelivery), bidirectional streaming
(ChatWithCourier), режим отката DELIVERY_MODE=monolith и актуальность сгенерированного кода.
"""
import asyncio
import socket
import time
from pathlib import Path

import grpc
import pytest

from app.core.circuit_breaker import CircuitBreaker
from app.core.config import settings
from app.core.memory_db import memory_db
from app.entities import Delivery, Order, User
from app.entities.errors import (
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from app.modules.delivery.grpc_client import GrpcDeliveryGateway
from delivery_contract import delivery_pb2 as pb
from delivery_service.server import start_in_thread
from delivery_service.servicer import DeliveryServicer
from tests.conftest import bearer

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def data(delivery_server):
    """Общая «БД»: курьер 10, заблокированный курьер 11, студенты 12 и 13, оплаченные заказы 1 и 2."""
    memory_db.clear()
    memory_db.users[10] = User(id=10, email="courier@sirius.ru", role="courier")
    memory_db.users[11] = User(id=11, email="blocked@sirius.ru", role="courier", is_blocked=True)
    memory_db.users[12] = User(id=12, email="student@sirius.ru")
    memory_db.users[13] = User(id=13, email="stranger@sirius.ru")
    memory_db.orders[1] = Order(id=1, user_id=12, item_id=1, quantity=1, status="paid")
    memory_db.orders[2] = Order(id=2, user_id=12, item_id=1, quantity=1, status="processing")
    yield delivery_server
    memory_db.clear()


def run(coro_factory, target: str, **gateway_kwargs):
    """Выполняет сценарий с новым клиентом (канал привязан к event loop сценария)."""

    async def main():
        gateway = GrpcDeliveryGateway(target, **gateway_kwargs)
        try:
            return await coro_factory(gateway)
        finally:
            await gateway.close()

    return asyncio.run(main())


def free_port() -> int:
    """Порт, на котором никто не слушает, — «упавший» микросервис."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# --- unary ---

def test_unary_methods_over_grpc(data):
    async def scenario(gw):
        assigned = await gw.assign_courier(order_id=1, courier_id=10)
        by_id = await gw.get_delivery(assigned.id)
        by_order = await gw.get_by_order(1)
        started = await gw.start_route(assigned.id)
        listed = await gw.list_by_courier(10)
        completed = await gw.complete_delivery(assigned.id)
        return assigned, by_id, by_order, started, listed, completed

    assigned, by_id, by_order, started, listed, completed = run(scenario, data.target)

    assert assigned.status == "in_progress"
    assert by_id == Delivery(id=assigned.id, order_id=1, courier_id=10, status="in_progress", customer_id=12)
    assert by_order.id == assigned.id
    assert started.status == "on_the_way"
    assert [d.id for d in listed] == [assigned.id]
    assert completed == "completed"
    assert memory_db.orders[1].status == "delivered"


@pytest.mark.parametrize(
    ("call", "error", "message"),
    [
        (lambda gw: gw.get_delivery(99), NotFoundError, "Доставка не найдена"),          # NOT_FOUND
        (lambda gw: gw.assign_courier(2, 10), RuleViolationError, "оплаченный"),         # FAILED_PRECONDITION
        (lambda gw: gw.assign_courier(1, 11), ForbiddenError, "заблокирован"),           # PERMISSION_DENIED
        (lambda gw: gw.assign_courier(0, 10), RuleViolationError, "положительным"),      # INVALID_ARGUMENT
    ],
)
def test_service_errors_become_domain_errors(data, call, error, message):
    with pytest.raises(error, match=message):
        run(call, data.target)


def test_business_error_does_not_trip_breaker(data):
    """NOT_FOUND — ответ живого сервиса, а не сбой связи: цепь остаётся замкнутой."""
    breaker = CircuitBreaker(failure_threshold=1, reset_seconds=60)

    async def scenario(gw):
        for _ in range(3):
            with pytest.raises(NotFoundError):
                await gw.get_delivery(99)

    run(scenario, data.target, breaker=breaker)
    assert breaker.state == "closed"


# --- сбои сети ---

def test_unavailable_service_raises_upstream_unavailable():
    started = time.perf_counter()
    with pytest.raises(UpstreamUnavailableError):
        run(lambda gw: gw.assign_courier(1, 10), f"127.0.0.1:{free_port()}")
    assert time.perf_counter() - started < 3  # отказ сразу, а не после долгого ожидания


class SlowServicer(DeliveryServicer):
    """Сервис «завис»: отвечает дольше, чем клиент готов ждать."""

    async def GetDelivery(self, request, context):
        await asyncio.sleep(2)
        return pb.GetDeliveryResponse()


class FlakyServicer(DeliveryServicer):
    """Первый вызов каждого метода отвечает UNAVAILABLE, следующие — нормально."""

    def __init__(self, runtime):
        super().__init__(runtime)
        self.calls: dict[str, int] = {}

    async def _flaky(self, name, context):
        self.calls[name] = self.calls.get(name, 0) + 1
        if self.calls[name] == 1:
            await context.abort(grpc.StatusCode.UNAVAILABLE, "перезапускаюсь")

    async def GetDelivery(self, request, context):
        await self._flaky("GetDelivery", context)
        return await super().GetDelivery(request, context)

    async def AssignCourier(self, request, context):
        await self._flaky("AssignCourier", context)
        return await super().AssignCourier(request, context)


@pytest.fixture
def custom_server(data):
    servers = []

    def factory(servicer_class):
        from delivery_service.runtime import DeliveryRuntime

        servicer = servicer_class(DeliveryRuntime())
        servers.append(start_in_thread("127.0.0.1:0", servicer=servicer))
        return servers[-1], servicer

    yield factory
    for server in servers:
        server.stop()


def test_deadline_exceeded_raises_upstream_timeout(custom_server):
    server, _ = custom_server(SlowServicer)
    started = time.perf_counter()

    with pytest.raises(UpstreamTimeoutError):
        run(lambda gw: gw.get_delivery(1), server.target, timeout=0.3, read_retries=0)

    assert time.perf_counter() - started < 1.5


def test_reads_are_retried_on_unavailable(custom_server):
    server, servicer = custom_server(FlakyServicer)
    memory_db.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    delivery = run(lambda gw: gw.get_delivery(5), server.target, read_retries=2)

    assert delivery.id == 5
    assert servicer.calls["GetDelivery"] == 2  # первая попытка упала, повтор прошёл


def test_writes_are_not_retried(custom_server):
    """AssignCourier не повторяем: запрос мог выполниться, а потеряться — только ответ."""
    server, servicer = custom_server(FlakyServicer)

    with pytest.raises(UpstreamUnavailableError):
        run(lambda gw: gw.assign_courier(1, 10), server.target, read_retries=2)

    assert servicer.calls["AssignCourier"] == 1
    assert memory_db.deliveries == {}


def test_circuit_opens_and_fails_fast():
    breaker = CircuitBreaker(failure_threshold=2, reset_seconds=30)
    target = f"127.0.0.1:{free_port()}"

    async def scenario(gw):
        for _ in range(2):
            with pytest.raises(UpstreamUnavailableError):
                await gw.list_by_courier(10)
        with pytest.raises(UpstreamUnavailableError) as fast:
            await gw.list_by_courier(10)
        return fast.value

    error = run(scenario, target, breaker=breaker, read_retries=0)

    assert breaker.state == "open"
    assert error.retry_after == 30  # запрос даже не ушёл в сеть, клиенту сказали, когда повторить


# --- HTTP-API монолита поверх микросервиса ---

def test_http_returns_503_when_delivery_service_is_down(client, make_user, monkeypatch):
    admin_id, admin = make_user("admin@sirius.ru", role="admin")
    dead = GrpcDeliveryGateway(f"127.0.0.1:{free_port()}", read_retries=0,
                               breaker=CircuitBreaker(failure_threshold=2, reset_seconds=20))
    monkeypatch.setattr(client.app.state, "delivery_gateway", dead)

    first = client.post("/delivery/assign", json={"order_id": 1, "courier_id": 2}, headers=admin)
    client.get("/delivery/1", headers=admin)
    third = client.get("/delivery/1", headers=admin)

    assert first.status_code == 503
    assert first.json()["detail"] == "Сервис доставки временно недоступен, повторите позже"
    assert third.status_code == 503
    assert third.headers["Retry-After"] == "20"  # цепь разомкнута


def test_http_returns_504_when_delivery_service_hangs(client, make_user, custom_server, monkeypatch):
    server, _ = custom_server(SlowServicer)
    memory_db.users.clear()
    _, admin = make_user("admin@sirius.ru", role="admin")
    monkeypatch.setattr(client.app.state, "delivery_gateway",
                        GrpcDeliveryGateway(server.target, timeout=0.3, read_retries=0))

    assert client.get("/delivery/1", headers=admin).status_code == 504


def test_courier_marks_on_the_way_over_http(client, make_user):
    courier_id, courier = make_user("courier@sirius.ru", role="courier")
    other_id, other = make_user("other@sirius.ru", role="courier")
    memory_db.orders[1] = Order(id=1, user_id=99, item_id=1, quantity=1, status="paid")
    memory_db.deliveries[1] = Delivery(id=1, order_id=1, courier_id=courier_id, status="in_progress")

    assert client.patch("/delivery/1/on-the-way", headers=other).status_code == 403
    response = client.patch("/delivery/1/on-the-way", headers=courier)

    assert response.status_code == 200
    assert response.json()["status"] == "on_the_way"
    assert client.patch("/delivery/1/on-the-way", headers=courier).status_code == 400


def test_monolith_mode_works_without_microservice(client, make_user, monkeypatch):
    """Strangler Fig: откат одной переменной — микросервис не нужен вовсе."""
    monkeypatch.setattr(settings, "DELIVERY_MODE", "monolith")
    monkeypatch.setattr(client.app.state, "delivery_gateway",
                        GrpcDeliveryGateway(f"127.0.0.1:{free_port()}"))  # если бы пошли в сеть — 503
    _, admin = make_user("admin@sirius.ru", role="admin")
    courier_id, courier = make_user("courier@sirius.ru", role="courier")
    memory_db.orders[1] = Order(id=1, user_id=99, item_id=1, quantity=1, status="paid")

    assigned = client.post("/delivery/assign", json={"order_id": 1, "courier_id": courier_id}, headers=admin)
    assert assigned.status_code == 200
    assert client.patch("/delivery/1/complete", headers=courier).json() == {"status": "success"}
    assert memory_db.orders[1].status == "delivered"


# --- server streaming ---

def test_track_delivery_stream_with_simulated_courier(data):
    memory_db.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    async def scenario(gw):
        return [(s.status, s.description) async for s in gw.track(5, simulate=True)]

    statuses = run(scenario, data.target)

    assert statuses == [
        ("in_progress", "Курьер назначен и забирает заказ"),
        ("on_the_way", "Курьер в пути"),
        ("completed", "Заказ доставлен"),
    ]
    assert memory_db.orders[1].status == "delivered"


def test_track_delivery_streams_real_changes(data):
    """Подписчик видит изменения, которые делает другой клиент (курьер через монолит)."""
    memory_db.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="in_progress")

    async def scenario(gw):
        stream = gw.track(5)
        seen = [(await anext(stream)).status]
        await gw.start_route(5)
        seen.append((await anext(stream)).status)
        await gw.complete_delivery(5)
        seen.append((await anext(stream)).status)
        seen.extend([s.status async for s in stream])  # поток закрылся сам
        return seen

    assert run(scenario, data.target) == ["in_progress", "on_the_way", "completed"]


def test_track_unknown_delivery(data):
    async def scenario(gw):
        return [s async for s in gw.track(99)]

    with pytest.raises(NotFoundError):
        run(scenario, data.target)


# --- bidirectional streaming ---

def test_chat_between_customer_and_courier(data):
    memory_db.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="on_the_way")

    async def scenario(gw):
        customer = await gw.open_chat(5, sender_id=12)
        customer_inbox = aiter(customer)
        notice = await anext(customer_inbox)           # курьера ещё нет
        await customer.send("Здравствуйте! Я у главного входа")

        courier = await gw.open_chat(5, sender_id=10)
        courier_inbox = aiter(courier)
        history = await anext(courier_inbox)           # сообщение, отправленное до подключения
        joined = await anext(customer_inbox)           # покупателю: «курьер подключился»
        await courier.send("Буду через 2 минуты")
        reply = await anext(customer_inbox)

        await courier.close()
        left = await anext(customer_inbox)
        await customer.close()
        return notice, history, joined, reply, left

    notice, history, joined, reply, left = run(scenario, data.target)

    assert notice.sender_role == "system" and "Курьер пока не в чате" in notice.text
    assert (history.sender_role, history.sender_id, history.text) == ("customer", 12, "Здравствуйте! Я у главного входа")
    assert joined.text == "Курьер подключился к чату"
    assert (reply.sender_role, reply.sender_id, reply.text) == ("courier", 10, "Буду через 2 минуты")
    assert left.text == "Курьер вышел из чата"


def test_chat_rejects_strangers(data):
    memory_db.deliveries[5] = Delivery(id=5, order_id=1, courier_id=10, status="on_the_way")

    async def scenario(gw):
        chat = await gw.open_chat(5, sender_id=13)
        return [m async for m in chat]

    with pytest.raises(ForbiddenError, match="только её курьер и покупатель"):
        run(scenario, data.target)


# --- контракт ---

def test_generated_code_matches_proto(tmp_path):
    """delivery_contract/ сгенерирован из текущего proto/delivery.proto (не забыли перегенерировать)."""
    from scripts.gen_proto import PACKAGE, generate

    generate(tmp_path)
    for name in ("delivery_pb2.py", "delivery_pb2.pyi", "delivery_pb2_grpc.py"):
        expected = (tmp_path / PACKAGE / name).read_text(encoding="utf-8")
        actual = (ROOT / PACKAGE / name).read_text(encoding="utf-8")
        assert actual.replace("\r\n", "\n") == expected.replace("\r\n", "\n"), name


def test_http_token_is_still_required(client):
    assert client.get("/delivery/1").status_code == 401
    assert client.get("/delivery/1", headers=bearer(999)).status_code == 401
