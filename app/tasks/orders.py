"""
Фоновые задачи заказа: PDF-чек, письмо, SMS (ЛР № 5).

В очередь передаётся только id заказа — не email и не телефон.
Задача сама читает свежие данные из БД: так персональные данные
не лежат в Redis, а если пользователь сменил телефон, SMS уйдёт на новый.

Функции make_receipt / notify_by_email / notify_by_sms — это сама работа.
Их же вызывает синхронный режим (BACKGROUND_JOBS=sync) для замера «до».
"""
import logging

from app.core.celery_app import celery_app
from app.core.config import uses_memory_storage
from app.core.memory_db import memory_db
from app.database import SessionLocal
from app.entities import Order, User
from app.integrations import messaging, receipts
from app.modules.orders.repository import MemoryOrderRepository, SqlOrderRepository
from app.tasks.base import OrderTask
from app.tasks.idempotency import idempotency_key, run_once

logger = logging.getLogger(__name__)


class OrderGoneError(Exception):
    """Заказ или покупатель не найден — повторять задачу бессмысленно."""


def load_order(order_id: int) -> tuple[Order, User]:
    """Заказ и покупатель — через тот же репозиторий, что использует OrderService."""
    if uses_memory_storage():
        return _load(MemoryOrderRepository(memory_db), order_id)
    with SessionLocal() as db:
        return _load(SqlOrderRepository(db), order_id)


def _load(repository, order_id: int) -> tuple[Order, User]:
    order = repository.get_order(order_id)
    customer = repository.get_user_by_id(order.user_id) if order else None
    if order is None or customer is None:
        raise OrderGoneError(f"Заказ #{order_id} не найден")
    return order, customer


def _once(operation: str, order_id: int, action) -> str:
    done_now, _ = run_once(idempotency_key(operation, order_id), action)
    if not done_now:
        logger.info("%s для заказа #%s уже выполнено — пропускаем (идемпотентность)", operation, order_id)
        return f"{operation}: already done for order {order_id}"
    return f"{operation}: done for order {order_id}"


# ----------------------------------------------------------------- сама работа

def make_receipt(order_id: int) -> str:
    order, customer = load_order(order_id)
    return _once("pdf", order_id, lambda: receipts.generate_receipt_pdf(order, customer))


def notify_by_email(order_id: int) -> str:
    order, customer = load_order(order_id)
    return _once("email", order_id, lambda: messaging.send_order_email(order, customer))


def notify_by_sms(order_id: int, attempt: int = 0) -> str:
    order, customer = load_order(order_id)
    return _once("sms", order_id, lambda: messaging.send_order_sms(order, customer, attempt))


# ----------------------------------------------------------------- задачи Celery

@celery_app.task(base=OrderTask, bind=True, name="orders.generate_order_pdf")
def generate_order_pdf(self, order_id: int) -> str:
    """Генерация PDF-чека (~2 с)."""
    return make_receipt(order_id)


@celery_app.task(base=OrderTask, bind=True, name="orders.send_order_email")
def send_order_email(self, order_id: int) -> str:
    """Письмо о заказе (~1 с). Для заказов с id, кратным 5, почта «лежит» → ретраи → DLQ."""
    return notify_by_email(order_id)


@celery_app.task(base=OrderTask, bind=True, name="orders.send_order_sms")
def send_order_sms(self, order_id: int) -> str:
    """SMS о заказе (~1 с). Для id, кратных 7, первая попытка падает, ретрай проходит."""
    return notify_by_sms(order_id, attempt=self.request.retries)
