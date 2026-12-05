"""
Тесты фоновых задач (ЛР № 5): вызов из сервиса, ретраи, Dead Letter Queue,
идемпотентность, Celery Beat. Ни брокер, ни воркер не нужны: задачи
выполняются в текущем процессе через task.apply(), Redis — fakeredis.
"""
import base64
import json
from datetime import datetime, timedelta
from unittest import mock

import fakeredis
import pytest

from app.core import redis as redis_module
from app.core.celery_app import DEAD_LETTER_QUEUE, DEFAULT_QUEUE, celery_app
from app.core.config import settings
from app.core.memory_db import memory_db
from app.entities import MenuItem, Order, User
from app.entities.errors import RuleViolationError
from app.entities.refresh_token import RefreshTokenRecord
from app.integrations import messaging, receipts
from app.integrations.errors import ExternalServiceError
from app.modules.orders.repository import MemoryOrderRepository
from app.modules.orders.service import OrderService
from app.tasks import dlq, maintenance, orders as order_tasks
from app.tasks.base import OrderTask
from app.tasks.followup import CeleryOrderFollowUp, InlineOrderFollowUp
from app.tasks.idempotency import DONE, PROCESSING, idempotency_key, run_once
from tests.conftest import RecordingFollowUp


@pytest.fixture(autouse=True)
def environment(monkeypatch, tmp_path):
    """Заглушки внешних сервисов без задержек, fakeredis, чеки во временной папке."""
    redis = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(redis_module, "redis_client", redis)
    monkeypatch.setattr(settings, "FAKE_PDF_SECONDS", 0)
    monkeypatch.setattr(settings, "FAKE_EMAIL_SECONDS", 0)
    monkeypatch.setattr(settings, "FAKE_SMS_SECONDS", 0)
    monkeypatch.setattr(settings, "FAKE_FAILURES", True)
    monkeypatch.setattr(receipts, "RECEIPTS_DIR", tmp_path)
    memory_db.clear()
    memory_db.users[1] = User(id=1, email="student@sirius.ru", phone="89990001122", balance=1000)
    memory_db.menu_items[1] = MenuItem(id=1, name="Плов", price=120.0)
    for order_id in (1, 5, 7):
        memory_db.orders[order_id] = Order(id=order_id, user_id=1, item_id=1, quantity=1, amount=120.0)
    yield redis
    memory_db.clear()


@pytest.fixture
def dlq_sends():
    """Вместо настоящей отправки в брокер — запоминаем, что ушло в очереди."""
    with mock.patch.object(celery_app, "send_task") as send_task:
        yield send_task


def spy(monkeypatch, module, name):
    """Считает вызовы функции внешнего сервиса, не меняя её поведения."""
    calls = []
    original = getattr(module, name)

    def wrapper(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(module, name, wrapper)
    return calls


# ------------------------------------------------------------------ вызов из сервиса

def test_service_triggers_follow_up_after_commit(storage):
    storage.users[1] = User(id=1, email="s@sirius.ru", balance=500)
    storage.menu_items[1] = MenuItem(id=1, name="Плов", price=120.0)
    follow_up = RecordingFollowUp()

    order_id = OrderService(MemoryOrderRepository(storage), follow_up).create_order(1, 1, 1)

    assert follow_up.order_ids == [order_id]


def test_no_follow_up_when_order_is_rejected(storage):
    storage.users[1] = User(id=1, email="s@sirius.ru", balance=10)
    storage.menu_items[1] = MenuItem(id=1, name="Плов", price=120.0)
    follow_up = RecordingFollowUp()

    with pytest.raises(RuleViolationError):
        OrderService(MemoryOrderRepository(storage), follow_up).create_order(1, 1, 1)

    assert follow_up.order_ids == []  # ни чека, ни письма о несостоявшемся заказе


def test_api_answers_without_waiting_for_tasks(client, make_user, follow_up):
    _, headers = make_user("buyer@sirius.ru", balance=500)
    _, cook = make_user("cook@sirius.ru", role="cook")
    client.post("/menu/items", json={"name": "Плов", "price": 120}, headers=cook)

    response = client.post("/orders/create", json={"item_id": 1, "quantity": 1}, headers=headers)

    assert response.json() == {"status": "success", "order_id": 1}
    assert follow_up.order_ids == [1]


def test_celery_follow_up_only_enqueues_three_tasks():
    with mock.patch.object(order_tasks.generate_order_pdf, "delay") as pdf, \
            mock.patch.object(order_tasks.send_order_email, "delay") as email, \
            mock.patch.object(order_tasks.send_order_sms, "delay") as sms:
        CeleryOrderFollowUp().order_created(42)

    pdf.assert_called_once_with(42)
    email.assert_called_once_with(42)
    sms.assert_called_once_with(42)


def test_unavailable_broker_does_not_break_checkout():
    with mock.patch.object(order_tasks.generate_order_pdf, "delay", side_effect=ConnectionError):
        CeleryOrderFollowUp().order_created(42)  # не бросает: заказ уже оплачен


def test_inline_follow_up_does_all_work_in_request(tmp_path):
    InlineOrderFollowUp().order_created(1)

    assert (tmp_path / "order_1.pdf").read_bytes().startswith(b"%PDF")


# ------------------------------------------------------------------ задачи и ретраи

def test_pdf_task_creates_receipt(tmp_path):
    result = order_tasks.generate_order_pdf.apply(args=[1])

    assert result.successful()
    assert (tmp_path / "order_1.pdf").exists()


def test_task_config_retries_with_exponential_backoff():
    task = order_tasks.send_order_email
    assert isinstance(task, OrderTask)
    assert task.autoretry_for == (ExternalServiceError,)
    assert task.max_retries == 3
    assert task.retry_backoff == 1 and task.retry_backoff_max == 600


def test_temporary_failure_is_fixed_by_retry(monkeypatch, dlq_sends):
    """SMS для заказа 7: первая попытка падает, ретрай проходит, в DLQ ничего."""
    calls = spy(monkeypatch, messaging, "send_order_sms")

    result = order_tasks.send_order_sms.apply(args=[7])

    assert result.successful()
    assert len(calls) == 2
    dlq_sends.assert_not_called()


def test_permanent_failure_goes_to_dead_letter_queue(monkeypatch, dlq_sends):
    """Почта для заказа 5 недоступна: 1 попытка + 3 ретрая, затем одна запись в DLQ."""
    calls = spy(monkeypatch, messaging, "send_order_email")

    result = order_tasks.send_order_email.apply(args=[5])

    assert result.failed()
    assert len(calls) == 4
    dlq_sends.assert_called_once()
    args, kwargs = dlq_sends.call_args
    assert args == ("orders.send_order_email",)
    assert kwargs["args"] == [5] or kwargs["args"] == (5,)
    assert kwargs["queue"] == DEAD_LETTER_QUEUE
    assert "Почтовый сервис недоступен" in kwargs["headers"]["x-dead-letter-reason"]


def test_failed_attempt_releases_idempotency_key(environment, dlq_sends):
    order_tasks.send_order_email.apply(args=[5])

    # ключ освобождён — когда почту починят, задачу из DLQ можно выполнить заново
    assert not environment.exists(idempotency_key("email", 5))


def test_unknown_order_is_not_retried(dlq_sends):
    result = order_tasks.generate_order_pdf.apply(args=[999])

    assert result.failed()
    assert isinstance(result.result, order_tasks.OrderGoneError)
    dlq_sends.assert_called_once()  # в DLQ, чтобы разобраться вручную


# ------------------------------------------------------------------ идемпотентность

def test_pdf_is_generated_once(monkeypatch):
    calls = spy(monkeypatch, receipts, "generate_receipt_pdf")

    first = order_tasks.generate_order_pdf.apply(args=[1]).get()
    second = order_tasks.generate_order_pdf.apply(args=[1]).get()

    assert len(calls) == 1
    assert first == "pdf: done for order 1"
    assert second == "pdf: already done for order 1"


def test_email_is_sent_once(monkeypatch):
    calls = spy(monkeypatch, messaging, "send_order_email")

    order_tasks.send_order_email.apply(args=[1])
    order_tasks.send_order_email.apply(args=[1])

    assert len(calls) == 1


def test_run_once_marks_done(environment):
    executed, result = run_once("idem:test:1", lambda: "ok")

    assert (executed, result) == (True, "ok")
    assert environment.get("idem:test:1") == DONE
    assert 0 < environment.ttl("idem:test:1") <= 7 * 24 * 3600


def test_parallel_copy_is_skipped(environment):
    """Пока одна копия задачи выполняется (ключ «processing»), вторая не дублирует работу."""
    environment.set("idem:test:2", PROCESSING, ex=300)
    calls = []

    executed, _ = run_once("idem:test:2", lambda: calls.append(1))

    assert executed is False and calls == []


# ------------------------------------------------------------------ Dead Letter Queue

def dead_letter_message(task: str, args: list, reason: str) -> str:
    """Сообщение в том виде, в каком его хранит транспорт Redis (protocol 2)."""
    body = base64.b64encode(json.dumps([args, {}, {}]).encode()).decode()
    return json.dumps({
        "body": body,
        "headers": {"task": task, "x-dead-letter-reason": reason, "x-failed-at": "2026-11-06T10:00:00",
                    "x-retries": 3, "x-original-task-id": "abc"},
        "properties": {},
    })


def test_dlq_list_and_requeue(environment, dlq_sends):
    environment.lpush(DEAD_LETTER_QUEUE, dead_letter_message("orders.send_order_email", [5], "почта лежит"))
    environment.lpush(DEAD_LETTER_QUEUE, dead_letter_message("orders.send_order_sms", [8], "шлюз лежит"))

    letters = dlq.dead_letters()
    assert [(l.task, l.args, l.reason) for l in letters] == [
        ("orders.send_order_email", [5], "почта лежит"),
        ("orders.send_order_sms", [8], "шлюз лежит"),
    ]

    assert dlq.requeue_all() == 2
    assert environment.llen(DEAD_LETTER_QUEUE) == 0
    first = dlq_sends.call_args_list[0]
    assert first.args == ("orders.send_order_email",)
    assert first.kwargs["queue"] == DEFAULT_QUEUE


def test_dlq_purge(environment):
    environment.lpush(DEAD_LETTER_QUEUE, dead_letter_message("orders.send_order_email", [5], "x"))

    assert dlq.purge() == 1
    assert dlq.dead_letters() == []


# ------------------------------------------------------------------ Celery Beat

def test_beat_schedule():
    schedule = celery_app.conf.beat_schedule
    assert schedule["order-stats-every-minute"]["task"] == "maintenance.collect_order_stats"
    assert schedule["order-stats-every-minute"]["schedule"] == 60.0
    assert schedule["purge-refresh-tokens-nightly"]["task"] == "maintenance.purge_expired_refresh_tokens"


def test_collect_order_stats_writes_to_redis(environment):
    memory_db.orders[7].status = "cancelled"  # отменённые не считаются
    memory_db.orders[9] = Order(id=9, user_id=1, item_id=1, quantity=1, amount=50,
                                created_at=datetime(2020, 1, 1))  # вчерашние — тоже
    for order in memory_db.orders.values():
        order.created_at = order.created_at or datetime.utcnow()

    stats = maintenance.collect_order_stats.apply().get()

    assert stats["orders"] == 2 and stats["revenue"] == 240.0 and stats["average_check"] == 120.0
    key = maintenance.stats_key(datetime.utcnow().date().isoformat())
    assert environment.hget(key, "orders") == "2"
    assert environment.ttl(key) > 0


def test_purge_expired_refresh_tokens():
    now = datetime.utcnow()
    memory_db.refresh_tokens["old"] = RefreshTokenRecord(1, 1, "old", now - timedelta(days=3))
    memory_db.refresh_tokens["fresh"] = RefreshTokenRecord(2, 1, "fresh", now + timedelta(days=3))

    assert maintenance.purge_expired_refresh_tokens.apply().get() == 1
    assert list(memory_db.refresh_tokens) == ["fresh"]
