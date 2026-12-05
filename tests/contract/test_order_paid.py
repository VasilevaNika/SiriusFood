"""Pact between the checkout publisher and the kitchen consumer."""
import json
from uuid import UUID

import pytest
from pact import Pact, Verifier, match
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import models
from app.database import Base
from app.entities import Order
from app.events.contract import OrderEvent, encode_event
from app.modules.orders.repository import SqlOrderRepository


def provider_payload():
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            repo = SqlOrderRepository(db)
            order_id = repo.save_order(Order(id=None, user_id=1, item_id=1, quantity=2, amount=300))
            repo.record_paid(order_id)
            db.flush()
            return db.scalar(select(models.OutboxEvent)).payload
    finally:
        engine.dispose()


@pytest.fixture
def pact_file(tmp_path):
    pact = Pact("Kitchen", "SiriusOrders").with_specification("V4")
    pact.upon_receiving("order.paid", "Async").with_body({
        "event_id": match.regex("a102bbcd-8b7c-430d-afa2-90b8b29b8e5a",
                                regex=r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"),
        "order_id": match.int(1),
        "total": match.float(300.0),
        "currency": "RUB",
    }, content_type="application/json")

    def read_message(body, metadata):
        event = OrderEvent.model_validate_json(body)
        assert isinstance(event.event_id, UUID)
        assert (event.order_id, event.total, event.currency) == (1, 300, "RUB")

    pact.verify(read_message, "Async")
    pact.write_file(tmp_path)
    return next(tmp_path.glob("*.json"))


@pytest.mark.parametrize("incompatible", [False, True], ids=["compatible", "renamed-total"])
def test_provider_contract(pact_file, incompatible, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.EVENTS_ENABLED", True)
    body = encode_event(provider_payload())
    if incompatible:
        changed = json.loads(body)
        changed["amount"] = changed.pop("total")
        body = json.dumps(changed).encode()

    message = {"contents": body, "content_type": "application/json",
               "metadata": {"contentType": "application/json"}}
    verifier = Verifier("SiriusOrders").add_source(pact_file).message_handler({"order.paid": message})
    if incompatible:
        with pytest.raises(RuntimeError):
            verifier.verify()
        assert 'total' in json.dumps(verifier.results)
    else:
        verifier.verify()
