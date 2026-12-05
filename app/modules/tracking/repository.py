"""Reads a consistent snapshot from the source of truth."""
from sqlalchemy import select

from app import models
from app.database import SessionLocal


def read_order(order_id: int, user_id: int):
    with SessionLocal() as db:
        return db.execute(
            select(models.Order.status, models.ShipmentSnapshot.status)
            .join(models.User, models.User.id == models.Order.user_id)
            .outerjoin(models.ShipmentSnapshot, models.ShipmentSnapshot.order_id == models.Order.id)
            .where(models.Order.id == order_id, models.Order.user_id == user_id, models.User.is_blocked.is_(False))
        ).one_or_none()
