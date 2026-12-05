"""Exercise real checkout and migrations on disposable PostgreSQL."""
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from testcontainers.postgres import PostgresContainer

from app import models
from app.core.config import settings
from app.core.jwt import create_access_token
from app.database import get_db
from app.main import create_app
from app.modules.orders.dependencies import get_order_follow_up
from app.modules.orders.followup import NoFollowUp

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_POSTGRES_INTEGRATION") != "1", reason="Set RUN_POSTGRES_INTEGRATION=1 to start Docker",
)


@pytest.fixture(scope="module")
def postgres_engine():
    with PostgresContainer("postgres:15") as postgres:
        url = postgres.get_connection_url()
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            env={**os.environ, "DATABASE_URL": url}, check=True,
        )
        engine = create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()


def test_checkout_persists_order_balance_and_outbox(postgres_engine, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "postgres")
    monkeypatch.setattr(settings, "EVENTS_ENABLED", True)
    with Session(postgres_engine) as db:
        role = db.scalar(select(models.Role).where(models.Role.name == "student"))
        user = models.User(email="l10@example.test", balance=1000, role_id=role.id, password_hash="!")
        item = models.MenuItem(name="Сырники", price=150)
        db.add_all([user, item])
        db.flush()
        user_id, item_id = user.id, item.id
        db.commit()

    def test_db():
        with Session(postgres_engine) as db:
            yield db

    app = create_app(settings)
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_order_follow_up] = NoFollowUp
    with TestClient(app) as client:
        result = client.post("/orders/create", json={"item_id": item_id, "quantity": 2},
                             headers={"Authorization": f"Bearer {create_access_token(user_id)}",
                                      "X-Correlation-ID": "integration-order"})
    assert result.status_code == 200, result.text
    assert result.headers["X-Correlation-ID"] == "integration-order"
    with Session(postgres_engine) as db:
        order = db.get(models.Order, result.json()["order_id"])
        assert (order.user_id, order.item_id, order.quantity, order.amount) == (user_id, item_id, 2, 300)
        assert db.get(models.User, user_id).balance == 700
        event = db.scalar(select(models.OutboxEvent).where(models.OutboxEvent.topic == "order.paid"))
        assert event.payload["order_id"] == order.id
        assert event.headers["X-Correlation-ID"] == "integration-order"
