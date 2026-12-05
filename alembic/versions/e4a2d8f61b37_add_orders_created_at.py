"""add orders created_at

Revision ID: e4a2d8f61b37
Revises: 7b3e91c04a5d
Create Date: 2026-11-06 15:02:17.554810

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4a2d8f61b37'
down_revision: Union[str, None] = '7b3e91c04a5d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # server_default заполняет и уже существующие заказы (временем миграции —
    # точного времени старых заказов никто не записывал), поэтому сразу NOT NULL.
    op.add_column(
        "orders",
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index(op.f("ix_orders_created_at"), "orders", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_orders_created_at"), table_name="orders")
    op.drop_column("orders", "created_at")
