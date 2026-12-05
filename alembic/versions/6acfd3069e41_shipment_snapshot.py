"""Read model for tracking across the delivery service boundary."""

from alembic import op
import sqlalchemy as sa

revision = "6acfd3069e41"
down_revision = "82bc4f8a1d62"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "order_shipment_snapshots",
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("delivery_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
    )
    op.execute("""
        INSERT INTO order_shipment_snapshots (order_id, delivery_id, status)
        SELECT d.order_id, d.id, d.status FROM deliveries d
        WHERE d.order_id IS NOT NULL AND d.status IS NOT NULL
          AND d.id = (SELECT MAX(latest.id) FROM deliveries latest WHERE latest.order_id = d.order_id)
    """)


def downgrade():
    op.drop_table("order_shipment_snapshots")
