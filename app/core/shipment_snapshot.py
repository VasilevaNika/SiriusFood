"""Write the tracking projection alongside a delivery change."""
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models import ShipmentSnapshot


def write_shipment_status(db, order_id: int, delivery_id: int, status: str) -> None:
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    command = insert(ShipmentSnapshot).values(order_id=order_id, delivery_id=delivery_id, status=status)
    db.execute(command.on_conflict_do_update(
        index_elements=["order_id"],
        set_={"delivery_id": delivery_id, "status": status},
        where=ShipmentSnapshot.delivery_id <= delivery_id,
    ))
