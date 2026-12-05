"""Regression checks for discounts and compensation, including late events."""
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import models
from app.database import Base
from app.entities.errors import RuleViolationError
from app.events import handlers
from app.events.contract import CANCELLED, PAID, OrderEvent
from app.modules.loyalty.rules import cash_due, tier
from app.modules.orders.repository import SqlOrderRepository
from app.modules.orders.service import OrderService


@pytest.fixture
def factory(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'practice.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr(handlers, "SessionLocal", factory)
    monkeypatch.setattr("app.modules.orders.repository.publish_order", lambda _: None)
    with factory.begin() as db:
        now = datetime.now()
        db.add(models.Role(id=1, name="student"))
        db.add(models.User(id=1, email="practice@example.org", balance=500, role_id=1, password_hash="!"))
        db.add(models.MenuItem(id=1, name="Плов", price=200))
        db.add(models.LoyaltyAccount(user_id=1, balance=30, total_earned=30, tier="Bronze"))
        db.add(models.PromoCode(
            code="TEST10", discount_type="percent", discount_value=10,
            valid_from=now - timedelta(days=2), valid_until=now + timedelta(days=2),
            max_uses=1, min_order_amount=100,
        ))
    yield factory
    engine.dispose()


def event(order_id):
    return OrderEvent(event_id=uuid4(), order_id=order_id)


def test_checkout_and_compensation(factory):
    with factory() as db:
        repo = SqlOrderRepository(db)
        service = OrderService(repo)
        order_id = service.create_order(1, 1, 1, "test10", Decimal("20"))
        assert db.get(models.Order, order_id).amount == 160
        assert db.get(models.User, 1).balance == 340
        assert db.get(models.LoyaltyAccount, 1).balance == 10
        with pytest.raises(RuleViolationError, match="исчерпан"):
            service.create_order(1, 1, 1, "TEST10")

    for _ in range(2):
        handlers.handle("loyalty", PAID, event(order_id))
    with factory() as db:
        assert db.get(models.LoyaltyAccount, 1).balance == Decimal("14.80")
        service = OrderService(SqlOrderRepository(db))
        service.cancel_order(order_id, SqlOrderRepository(db).get_user_by_id(1))
    for _ in range(2):
        handlers.handle("loyalty", CANCELLED, event(order_id))
        handlers.handle("promos", CANCELLED, event(order_id))
    handlers.handle("loyalty", PAID, event(order_id))

    with factory() as db:
        assert db.get(models.User, 1).balance == 500
        assert db.get(models.LoyaltyAccount, 1).balance == 30
        assert db.get(models.PromoCode, "TEST10").current_uses == 0
        assert db.get(models.PromoCodeUsage, order_id) is None
        assert db.get(models.LoyaltyTransaction, f"revoke_order_{order_id}").amount == Decimal("-4.80")


def test_point_limit_and_tiers():
    with pytest.raises(RuleViolationError, match="50%"):
        cash_due(Decimal(100), Decimal(51), Decimal(100))
    assert cash_due(Decimal(100), Decimal(0), Decimal(-1)) == 100
    assert [tier(n) for n in (299, 300, 1000)] == ["Bronze", "Silver", "Gold"]
