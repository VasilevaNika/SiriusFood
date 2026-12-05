"""Declare topology, relay the outbox, and acknowledge committed events."""
import argparse
import asyncio
import logging
from datetime import datetime, timezone

import aio_pika
from opentelemetry import trace
from opentelemetry.propagate import extract, inject
from structlog.contextvars import bound_contextvars

from app.core.observability import configure, log
from pamqp.commands import Basic
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import settings
from app.database import SessionLocal
from app.events.contract import FAILED, READY, OrderEvent, encode_event
from app.events.handlers import BINDINGS, handle
from app.models import OutboxEvent
from app.core.order_events import publish_order

logger = logging.getLogger(__name__)


async def topology(channel):
    exchange = await channel.declare_exchange("sirius_events", aio_pika.ExchangeType.TOPIC, durable=True)
    dlx = await channel.declare_exchange("dlx_exchange", aio_pika.ExchangeType.DIRECT, durable=True)
    queues = {}
    for consumer, topics in BINDINGS.items():
        dead = await channel.declare_queue(f"{consumer}_dlq", durable=True)
        await dead.bind(dlx, routing_key=f"{consumer}.dlq")
        queue = await channel.declare_queue(
            f"{consumer}_queue", durable=True, arguments={
                "x-dead-letter-exchange": dlx.name,
                "x-dead-letter-routing-key": f"{consumer}.dlq",
            },
        )
        for topic in topics:
            await queue.bind(exchange, routing_key=topic)
        queues[consumer] = queue
    return exchange, queues


async def relay_once(exchange) -> bool:
    with SessionLocal.begin() as db:
        row = db.scalar(
            select(OutboxEvent).where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.created_at, OutboxEvent.id).limit(1).with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        headers = dict(row.headers or {})
        headers.setdefault("X-Correlation-ID", row.id)
        with trace.get_tracer(__name__).start_as_current_span(
            "RabbitMQ publish", context=extract(headers), kind=trace.SpanKind.PRODUCER,
        ) as span:
            span.set_attribute("messaging.destination.name", row.topic)
            inject(headers)
            result = await _publish(exchange, row, headers)
        # Метка выставляется после подтверждения брокера.
        if not isinstance(result, Basic.Ack):
            raise RuntimeError("RabbitMQ did not confirm publication")
        row.published_at = datetime.now(timezone.utc).replace(tzinfo=None)
        log.info("event_published", topic=row.topic, event_id=row.id,
                 correlation_id=headers["X-Correlation-ID"])
        return True


async def _publish(exchange, row, headers):
    return await exchange.publish(
        aio_pika.Message(
            body=encode_event(row.payload),
            message_id=row.id, content_type="application/json", headers=headers,
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        ),
        routing_key=row.topic, mandatory=True, timeout=5,
    )


async def consume(consumer, message):
    headers = getattr(message, "headers", None) or {}
    correlation_id = headers.get("X-Correlation-ID", getattr(message, "message_id", None))
    with bound_contextvars(correlation_id=correlation_id, consumer=consumer):
        with trace.get_tracer(__name__).start_as_current_span(
            f"{consumer} consume", context=extract(headers), kind=trace.SpanKind.CONSUMER,
        ):
            await _consume(consumer, message)


async def _consume(consumer, message):
    try:
        event = OrderEvent.model_validate_json(message.body)
        if message.routing_key not in BINDINGS[consumer]:
            raise ValueError("Unsupported routing key")
    except (ValidationError, ValueError):
        logger.warning("%s: invalid message sent to DLQ", consumer)
        await message.reject(requeue=False)
        return

    for attempt in range(3):
        try:
            applied = await asyncio.to_thread(handle, consumer, message.routing_key, event)
        except ValueError as error:
            logger.warning("%s: %s", consumer, error)
            await message.reject(requeue=False)
            return
        except Exception:
            logger.exception("%s: processing attempt %d failed", consumer, attempt + 1)
            if attempt == 2:
                await message.reject(requeue=False)
                return
            await asyncio.sleep(2 ** attempt)
        else:
            if (consumer, message.routing_key) in (("delivery", READY), ("compensation", FAILED)):
                await asyncio.to_thread(publish_order, event.order_id)
            await message.ack()
            log.info("event_processed" if applied else "event_duplicate",
                     order_id=event.order_id, event_id=str(event.event_id), topic=message.routing_key)
            return


async def run(mode):
    while True:
        try:
            connection = await aio_pika.connect_robust(settings.RABBITMQ_URL, timeout=5)
            async with connection:
                channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
                await channel.set_qos(prefetch_count=8)
                exchange, queues = await topology(channel)
                logger.info("RabbitMQ topology ready: %s", mode)
                if mode == "setup":
                    return
                if mode == "relay":
                    while True:
                        if not await relay_once(exchange):
                            await asyncio.sleep(0.5)
                else:
                    async def callback(message):
                        await consume(mode, message)

                    await queues[mode].consume(callback)
                    await asyncio.Future()
        except (aio_pika.exceptions.AMQPException, OSError, TimeoutError, RuntimeError):
            logger.exception("RabbitMQ operation failed. Reconnecting in 2 s")
            await asyncio.sleep(2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("setup", "relay", *BINDINGS))
    mode = parser.parse_args().mode
    configure(f"sirius-{mode}")
    try:
        asyncio.run(run(mode))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
