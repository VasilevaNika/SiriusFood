"""Transactional outbox, consumer receipts and order projections."""

from alembic import op
import sqlalchemy as sa

revision = "71ca9ea13307"
down_revision = "e4a2d8f61b37"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "event_outbox",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("topic", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime()),
    )
    op.create_index("ix_event_outbox_published_at", "event_outbox", ["published_at"])
    op.create_table(
        "event_inbox",
        sa.Column("consumer", sa.String(32), primary_key=True),
        sa.Column("event_id", sa.String(36), primary_key=True),
    )
    for table in ("kitchen_tickets", "delivery_intake"):
        op.create_table(
            table,
            sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True),
        )


def downgrade():
    for table in ("delivery_intake", "kitchen_tickets", "event_inbox"):
        op.drop_table(table)
    op.drop_index("ix_event_outbox_published_at", table_name="event_outbox")
    op.drop_table("event_outbox")
