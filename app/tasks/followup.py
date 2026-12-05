"""
Реализации OrderFollowUp (порт из app/modules/orders/followup.py).

InlineOrderFollowUp — всё выполняется прямо в HTTP-запросе: клиент ждёт ~4 с.
                      Так было «до» (BACKGROUND_JOBS=sync), оставлено для замера.
CeleryOrderFollowUp — задачи ставятся в очередь (.delay) и ответ уходит сразу;
                      работу делает воркер.
"""
import logging

from app.modules.orders.followup import OrderFollowUp
from app.tasks import orders as order_tasks

logger = logging.getLogger(__name__)


class InlineOrderFollowUp(OrderFollowUp):

    def order_created(self, order_id: int) -> None:
        order_tasks.make_receipt(order_id)     # ~2 с
        order_tasks.notify_by_email(order_id)  # ~1 с
        order_tasks.notify_by_sms(order_id)    # ~1 с


class CeleryOrderFollowUp(OrderFollowUp):

    def order_created(self, order_id: int) -> None:
        # .delay() кладёт сообщение в Redis и сразу возвращает управление.
        # Три независимые задачи: свободные воркеры выполнят их параллельно,
        # а сбой почты не помешает чеку и SMS.
        try:
            order_tasks.generate_order_pdf.delay(order_id)
            order_tasks.send_order_email.delay(order_id)
            order_tasks.send_order_sms.delay(order_id)
        except Exception as error:  # noqa: BLE001
            # Заказ уже оплачен и сохранён — не превращаем его в ошибку 500
            # из-за недоступного брокера. Письма можно будет дослать вручную.
            logger.error("Не удалось поставить задачи для заказа #%s: %s", order_id, error)
