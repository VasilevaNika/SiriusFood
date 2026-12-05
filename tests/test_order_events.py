"""Exercise SQL transactions and duplicate RabbitMQ deliveries independently of the broker."""
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import models
from app.database import Base
from app.entities import Order, OrderStatus
from app.events import handlers
from app.events.contract import CANCELLED, FAILED, PAID, READY, OrderEvent
from app.modules.orders.repository import SqlOrderRepository


@pytest.fixture
def db_factory(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'events.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(handlers, "SessionLocal", factory)
    monkeypatch.setattr(handlers.settings, "EVENTS_ENABLED", True)
    with factory.begin() as db:
        db.add(models.User(id=1, email="student@example.org", balance=80, password_hash="!", role_id=1))
        repo = SqlOrderRepository(db)
        order_id = repo.save_order(Order(id=None, user_id=1, item_id=1, quantity=1, amount=20))
        repo.record_paid(order_id)
    yield factory
    engine.dispose()


def test_fanout_deduplicates_per_consumer(db_factory):
    with db_factory() as db:
        row = db.scalar(select(models.OutboxEvent))
        assert row.topic == PAID and row.published_at is None
        event = OrderEvent.model_validate(row.payload)

    for consumer in ("kitchen", "delivery"):
        assert handlers.handle(consumer, PAID, event)
        assert not handlers.handle(consumer, PAID, event)

    with db_factory() as db:
        assert db.get(models.KitchenTicket, 1) is not None
        assert db.get(models.DeliveryIntake, 1) is not None


def test_saga_refunds_once_even_with_different_event_ids(db_factory, monkeypatch):
    monkeypatch.setattr(handlers.settings, "EVENTS_FORCE_NO_COURIER", True)
    with db_factory.begin() as db:
        SqlOrderRepository(db).update_order_status(1, OrderStatus.PAID)

    assert handlers.handle("delivery", READY, OrderEvent(event_id=uuid4(), order_id=1))
    with db_factory() as db:
        failed = db.scalar(select(models.OutboxEvent).where(models.OutboxEvent.topic == FAILED))
        event = OrderEvent.model_validate(failed.payload)
    assert handlers.handle("compensation", FAILED, event)
    assert not handlers.handle("compensation", FAILED, event)
    assert handlers.handle("compensation", FAILED, OrderEvent(event_id=uuid4(), order_id=1))

    with db_factory() as db:
        assert db.get(models.User, 1).balance == 100
        assert db.get(models.Order, 1).status == OrderStatus.CANCELLED
        assert len(db.scalars(select(models.OutboxEvent).where(models.OutboxEvent.topic == CANCELLED)).all()) == 1


def test_outbox_rolls_back_with_order(db_factory):
    with pytest.raises(RuntimeError), db_factory.begin() as db:
        repo = SqlOrderRepository(db)
        order_id = repo.save_order(Order(id=None, user_id=1, item_id=1, quantity=1, amount=20))
        repo.record_paid(order_id)
        db.flush()
        raise RuntimeError("abort transaction")
    with db_factory() as db:
        assert len(db.scalars(select(models.OutboxEvent)).all()) == 1
        assert db.get(models.Order, 2) is None

def test_live_rabbitmq_roundtrip_and_dlq(db_factory, monkeypatch):
    import asyncio
    import os

    url = os.environ.get("TEST_RABBITMQ_URL")
    if not url:
        pytest.skip("Set TEST_RABBITMQ_URL to a dedicated, empty RabbitMQ vhost")

    import aio_pika

    from app.events import worker

    monkeypatch.setattr(worker, "SessionLocal", db_factory)
    monkeypatch.setattr(handlers.settings, "EVENTS_FORCE_NO_COURIER", True)

    async def scenario():
        connection = await aio_pika.connect_robust(url, timeout=5)
        async with connection:
            channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
            exchange, queues = await worker.topology(channel)
            assert await worker.relay_once(exchange)
            assert not await worker.relay_once(exchange)

            async def deliver(consumer):
                message = await queues[consumer].get(timeout=5)
                await worker.consume(consumer, message)
                return message.body

            raw = await deliver("kitchen")
            assert raw == await deliver("delivery")
            event = OrderEvent.model_validate_json(raw)
            assert not handlers.handle("kitchen", PAID, event)

            with db_factory.begin() as db:
                SqlOrderRepository(db).update_order_status(1, OrderStatus.PAID)
            assert await worker.relay_once(exchange)
            await deliver("delivery")
            assert await worker.relay_once(exchange)
            await deliver("compensation")
            assert await worker.relay_once(exchange)
            await deliver("kitchen")
            await deliver("delivery")
            with db_factory() as db:
                assert db.get(models.User, 1).balance == 100
                assert db.get(models.KitchenTicket, 1) is None
                assert db.get(models.DeliveryIntake, 1) is None

            await exchange.publish(aio_pika.Message(b"not-json"), routing_key=PAID)
            await deliver("kitchen")
            dead = await channel.get_queue("kitchen_dlq")
            dead_message = await dead.get(timeout=5)
            assert dead_message.body == b"not-json"
            assert dead_message.headers["x-first-death-reason"] == "rejected"
            await dead_message.ack()

    asyncio.run(scenario())
