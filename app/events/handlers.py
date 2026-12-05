"""Transactional projections and compensation for order events."""
from sqlalchemy import select, update

from app import models
from app.core.config import settings
from app.database import SessionLocal
from app.core.shipment_snapshot import write_shipment_status
from app.entities import DeliveryStatus, OrderStatus, Role
from app.events.contract import CANCELLED, FAILED, PAID, READY, OrderEvent, enqueue

from app.modules.loyalty.repository import LoyaltyRepository

BINDINGS = {
    "kitchen": (PAID, CANCELLED),
    "delivery": (PAID, READY, CANCELLED),
    "compensation": (FAILED,),
    "loyalty": (PAID, CANCELLED),
    "promos": (CANCELLED,),
}


def handle(consumer: str, topic: str, event: OrderEvent) -> bool:
    """Return True for a newly committed event. Serialize changes per order."""
    if topic not in BINDINGS[consumer]:
        raise ValueError(f"Unexpected topic {topic}")
    with SessionLocal.begin() as db:
        order = db.scalar(select(models.Order).where(models.Order.id == event.order_id).with_for_update())
        if order is None:
            raise ValueError(f"Unknown order {event.order_id}")
        key = (consumer, str(event.event_id))
        if db.get(models.ConsumedEvent, key) is not None:
            return False
        db.add(models.ConsumedEvent(consumer=consumer, event_id=key[1]))

        if consumer == "kitchen":
            project(db, models.KitchenTicket, order, topic)
        elif consumer == "delivery":
            if topic == READY and order.status == OrderStatus.PAID:
                assign(db, order)
            elif topic != READY:
                project(db, models.DeliveryIntake, order, topic)
        elif consumer == "loyalty":
            ledger = LoyaltyRepository(db)
            if topic == PAID:
                ledger.accrue(order)
            elif order.status == OrderStatus.CANCELLED:
                ledger.reverse(order)
        elif consumer == "promos":
            if order.status == OrderStatus.CANCELLED:
                LoyaltyRepository(db).restore_promo(order)
        else:
            compensate(db, order)
        return True


def project(db, model, order, topic):
    row = db.get(model, order.id)
    if topic == CANCELLED and row is not None:
        db.delete(row)
    if topic == PAID and row is None and order.status != OrderStatus.CANCELLED:
        db.add(model(order_id=order.id))


def already_assigned(db, order_id: int) -> bool:
    return db.scalar(select(models.Delivery.id).where(models.Delivery.order_id == order_id).limit(1)) is not None


def assign(db, order):
    if already_assigned(db, order.id):
        return

    # Serialize reservations on the courier record across consumers.
    couriers = db.scalars(
        select(models.User.id).join(models.Role, models.User.role_id == models.Role.id)
        .where(models.Role.name == Role.COURIER, models.User.is_blocked.is_(False))
        .order_by(models.User.id).with_for_update(of=models.User)
    ).all() if not settings.EVENTS_FORCE_NO_COURIER else []
    for courier_id in couriers:
        busy = db.scalar(select(models.Delivery.id).where(
            models.Delivery.courier_id == courier_id,
            models.Delivery.status.in_((DeliveryStatus.IN_PROGRESS, DeliveryStatus.ON_THE_WAY)),
        ).limit(1))
        if busy is None:
            delivery = models.Delivery(
                order_id=order.id, courier_id=courier_id, status=DeliveryStatus.IN_PROGRESS,
            )
            db.add(delivery)
            db.flush()
            write_shipment_status(db, order.id, delivery.id, delivery.status)
            return
    enqueue(db, FAILED, order.id)


def compensate(db, order):
    if order.status != OrderStatus.PAID or already_assigned(db, order.id):
        return
    db.execute(update(models.User).where(models.User.id == order.user_id).values(
        balance=models.User.balance + order.amount,
    ))
    order.status = OrderStatus.CANCELLED
    enqueue(db, CANCELLED, order.id)
