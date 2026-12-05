"""Stable wire contract and transactional outbox writer."""
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from opentelemetry.propagate import inject
from structlog.contextvars import get_contextvars

from app.models import OutboxEvent

PAID = "order.paid"
READY = "order.ready"
FAILED = "delivery.failed"
CANCELLED = "order.cancelled"


class OrderEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    order_id: int = Field(gt=0, strict=True)
    # Старые сообщения в RabbitMQ ещё могут содержать только ID.
    total: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    currency: Literal["RUB"] | None = None


def encode_event(payload: dict) -> bytes:
    """Validate the stored event before sending its actual wire representation."""
    return OrderEvent.model_validate(payload).model_dump_json(exclude_none=True).encode()


def enqueue(db, topic: str, order_id: int, *, total: float | None = None) -> None:
    event = OrderEvent(event_id=uuid4(), order_id=order_id, total=total,
                       currency="RUB" if total is not None else None)
    headers = {"X-Correlation-ID": get_contextvars().get("correlation_id", str(event.event_id))}
    inject(headers)
    db.add(OutboxEvent(id=str(event.event_id), topic=topic,
                       payload=event.model_dump(mode="json", exclude_none=True), headers=headers))
