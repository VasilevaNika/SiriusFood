"""
Почта и SMS. Заглушки: «отправка» — это запись в лог после задержки.

Имитация сбоев (FAKE_FAILURES=True), чтобы на защите показать ретраи и DLQ:
  * почтовый сервис «лежит» для каждого 5-го заказа (id кратен 5) — все попытки
    падают, задача уходит в Dead Letter Queue;
  * SMS-шлюз для заказов с id, кратным 7, отвечает ошибкой только на первую
    попытку — видно, как ретрай спасает задачу.
"""
import logging
import time

from app.core.config import settings
from app.entities import Order, User
from app.integrations.errors import ExternalServiceError

logger = logging.getLogger("sirius.messaging")


def send_order_email(order: Order, customer: User) -> None:
    time.sleep(settings.FAKE_EMAIL_SECONDS)  # имитация SMTP
    if settings.FAKE_FAILURES and order.id % 5 == 0:
        raise ExternalServiceError("Почтовый сервис недоступен")
    logger.info("EMAIL → %s: заказ #%s оформлен, сумма %.2f", customer.email, order.id, order.amount)


def send_order_sms(order: Order, customer: User, attempt: int = 0) -> None:
    """attempt — номер попытки (0 — первая); нужен только для имитации сбоя."""
    time.sleep(settings.FAKE_SMS_SECONDS)  # имитация SMS-шлюза
    if settings.FAKE_FAILURES and order.id % 7 == 0 and attempt == 0:
        raise ExternalServiceError("SMS-шлюз ответил 503")
    if not customer.phone:
        logger.info("SMS: у пользователя #%s нет телефона, пропускаем", customer.id)
        return
    logger.info("SMS → %s: заказ #%s принят", customer.phone, order.id)
