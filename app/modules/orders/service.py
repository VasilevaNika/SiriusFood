"""
Слой бизнес-логики модуля orders (круг Use Cases).

Импортов fastapi и sqlalchemy здесь нет и быть не должно:
сервис не знает ни про HTTP, ни про базу данных.

Здесь же — проверка прав на конкретный заказ (защита от IDOR). Это бизнес-правило
«заказ отменяет его владелец», поэтому оно работает одинаково для HTTP, CLI или воркера.
"""
from decimal import Decimal

from app.modules.loyalty.rules import money
from app.entities import Order, OrderStatus, Role, User
from app.entities.errors import NotFoundError
from app.modules.orders.exceptions import OrderAccessDeniedError, OrderNotFoundError
from app.modules.orders.followup import NoFollowUp, OrderFollowUp
from app.modules.orders.repository import OrderRepository

# Кроме владельца, заказ могут просматривать сотрудники кухни и администратор.
STAFF_ROLES = (Role.COOK, Role.ADMIN)


class OrderService:
    """Сценарии работы с заказами."""

    def __init__(self, repository: OrderRepository, follow_up: OrderFollowUp | None = None):
        # Инверсия зависимостей: сервис получает репозиторий через конструктор
        # и зависит от абстракции OrderRepository, а не от конкретной СУБД.
        self.repository = repository
        # Так же — «что сделать после заказа»: в фоне (Celery) или сразу, сервис не знает.
        self.follow_up = follow_up or NoFollowUp()

    def create_order(
        self, user_id: int, item_id: int, quantity: int,
        promo_code: str | None = None, loyalty_points: Decimal = Decimal("0"),
    ) -> int:
        """
        Оформляет заказ и списывает его стоимость с баланса.
        user_id приходит из JWT, а не из тела запроса.
        Возвращает id заказа. При нарушении правил возбуждает доменную ошибку.
        """
        self.repository.lock_user(user_id)
        user = self.repository.get_user_by_id(user_id)
        if user is None:
            raise NotFoundError("Пользователь не найден")

        item = self.repository.get_menu_item_by_id(item_id)
        if item is None:
            raise NotFoundError("Блюдо не найдено")

        item.ensure_orderable()
        due = money(item.cost_of(quantity))
        promo = None
        code = promo_code.strip().upper() if promo_code else None
        if code or loyalty_points:
            due, promo = self.repository.checkout_quote(user_id, due, code, loyalty_points)
        cost = float(due)
        user.charge(cost)

        self.repository.update_user_balance(user.id, user.balance)
        order_id = self.repository.save_order(
            Order(id=None, user_id=user.id, item_id=item.id, quantity=quantity, amount=cost)
        )
        if promo or loyalty_points:
            self.repository.reserve_discounts(order_id, user_id, promo, loyalty_points)
        self.repository.record_paid(order_id)
        # Списание и создание заказа фиксируются вместе: либо оба, либо ничего.
        self.repository.commit()

        # Бизнес-правило: после оформления покупатель получает чек, письмо и SMS.
        # Только ПОСЛЕ commit: иначе воркер мог бы взять задачу раньше, чем заказ
        # появится в БД, а при откате транзакции письмо ушло бы о несуществующем заказе.
        self.follow_up.order_created(order_id)
        return order_id

    def get_order(self, order_id: int, current_user: User) -> Order:
        """Заказ виден владельцу, повару и администратору."""
        order = self._get(order_id)
        if not order.is_owned_by(current_user.id) and current_user.role not in STAFF_ROLES:
            raise OrderAccessDeniedError()
        return order

    def list_my_orders(self, current_user: User) -> list[Order]:
        return self.repository.list_by_user(current_user.id)

    def cancel_order(self, order_id: int, current_user: User) -> Order:
        """
        Отменяет заказ и возвращает деньги на баланс владельца.
        Отменить может только владелец (или администратор).
        Возбуждает OrderNotFoundError или OrderAccessDeniedError.
        """
        self.repository.lock_order(order_id)
        order = self._get(order_id)
        if not order.is_owned_by(current_user.id) and not current_user.is_admin:
            raise OrderAccessDeniedError()

        order.cancel()

        self.repository.lock_user(order.user_id)
        owner = self.repository.get_user_by_id(order.user_id)
        owner.refund(order.amount)
        self.repository.update_user_balance(owner.id, owner.balance)
        self.repository.update_order_status(order.id, order.status)
        self.repository.commit()
        return order

    def get_kitchen_orders(self) -> list[Order]:
        """Очередь кухни: оформленные и подтверждённые заказы."""
        return self.repository.list_by_statuses(OrderStatus.IN_KITCHEN)

    def confirm_order(self, order_id: int) -> Order:
        """Кухня подтверждает заказ, после этого на него можно назначить курьера."""
        self.repository.lock_order(order_id)
        order = self._get(order_id)
        order.confirm_by_kitchen()
        self.repository.update_order_status(order.id, order.status)
        self.repository.commit()
        return order

    def _get(self, order_id: int) -> Order:
        order = self.repository.get_order(order_id)
        if order is None:
            raise OrderNotFoundError()
        return order
