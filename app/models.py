"""
Определение ORM-моделей предметной области «Сириус.Еда».
Используются только репозиториями (инфраструктурный слой) и миграциями Alembic.
"""
from sqlalchemy import Column, Integer, String, Float, Boolean, ForeignKey, DateTime, JSON, Numeric, UniqueConstraint, func
from sqlalchemy.orm import relationship
from app.database import Base


class Role(Base):
    """Роль пользователя: student, cook, courier, admin."""
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True)
    name = Column(String(50), unique=True, nullable=False)


class User(Base):
    """Пользователь системы."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, nullable=False)
    phone = Column(String, nullable=True)
    balance = Column(Float, default=0.0)
    is_blocked = Column(Boolean, default=False)
    # bcrypt-хеш пароля. Сам пароль не хранится нигде.
    password_hash = Column(String, nullable=False)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)

    # joined — роль подгружается тем же запросом, что и пользователь.
    role = relationship("Role", lazy="joined")


class RefreshToken(Base):
    """Выданный refresh-токен. Нужен для отзыва и ротации токенов."""
    __tablename__ = "refresh_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    # Храним SHA-256 от токена, а не сам токен — на случай утечки БД.
    token_hash = Column(String, unique=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    is_revoked = Column(Boolean, default=False, nullable=False)


class Category(Base):
    """Категория меню."""
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True, nullable=False)


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    price = Column(Float, nullable=False)
    is_available = Column(Boolean, default=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True, index=True)

    category = relationship("Category")


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    item_id = Column(Integer, ForeignKey("menu_items.id"))
    quantity = Column(Integer, nullable=False)
    status = Column(String, default="processing")
    # Сколько списано при оформлении: столько же вернётся при отмене,
    # даже если цена блюда с тех пор изменилась.
    amount = Column(Float, nullable=False, default=0.0)
    # Время оформления (UTC) — нужно для статистики заказов за день (Celery Beat, ЛР № 5).
    created_at = Column(DateTime, nullable=False, server_default=func.now(), index=True)

    user = relationship("User")
    item = relationship("MenuItem")


class Delivery(Base):
    __tablename__ = "deliveries"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"))
    courier_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    status = Column(String, default="pending")

    order = relationship("Order")
    courier = relationship("User")


class OutboxEvent(Base):
    __tablename__ = "event_outbox"

    headers = Column(JSON, nullable=True)

    id = Column(String(36), primary_key=True)
    topic = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.now())
    published_at = Column(DateTime, nullable=True, index=True)


class ConsumedEvent(Base):
    __tablename__ = "event_inbox"

    consumer = Column(String(32), primary_key=True)
    event_id = Column(String(36), primary_key=True)


class KitchenTicket(Base):
    __tablename__ = "kitchen_tickets"

    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)


class DeliveryIntake(Base):
    __tablename__ = "delivery_intake"

    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)


class PromoCode(Base):
    __tablename__ = "promo_codes"

    code = Column(String(40), primary_key=True)
    discount_type = Column(String(12), nullable=False)
    discount_value = Column(Numeric(12, 2), nullable=False)
    valid_from = Column(DateTime, nullable=False)
    valid_until = Column(DateTime, nullable=False)
    max_uses = Column(Integer, nullable=False)
    current_uses = Column(Integer, nullable=False, default=0)
    min_order_amount = Column(Numeric(12, 2), nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class PromoCodeUsage(Base):
    __tablename__ = "promo_code_usages"
    __table_args__ = (UniqueConstraint("code", "user_id"),)

    order_id = Column(Integer, ForeignKey("orders.id"), primary_key=True)
    code = Column(String(40), ForeignKey("promo_codes.code"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)


class LoyaltyAccount(Base):
    __tablename__ = "loyalty_accounts"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    balance = Column(Numeric(12, 2), nullable=False, default=0)
    total_earned = Column(Numeric(12, 2), nullable=False, default=0)
    tier = Column(String(8), nullable=False, default="Bronze")


class LoyaltyTransaction(Base):
    __tablename__ = "loyalty_transactions"

    idempotency_key = Column(String(80), primary_key=True)
    account_id = Column(Integer, ForeignKey("loyalty_accounts.user_id"), nullable=False, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    type = Column(String(8), nullable=False)


class ShipmentSnapshot(Base):
    __tablename__ = "order_shipment_snapshots"

    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)
    delivery_id = Column(Integer, nullable=False)
    status = Column(String(24), nullable=False)
