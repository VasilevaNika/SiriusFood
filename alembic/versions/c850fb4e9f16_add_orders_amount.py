"""add orders amount

Revision ID: c850fb4e9f16
Revises: da51d1bab0e4
Create Date: 2026-10-21 01:33:54.940236

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c850fb4e9f16'
down_revision: Union[str, None] = 'da51d1bab0e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("amount", sa.Float(), nullable=True))
    # Для уже существующих заказов восстанавливаем сумму по текущей цене блюда.
    op.execute(
        "UPDATE orders SET amount = orders.quantity * menu_items.price "
        "FROM menu_items WHERE menu_items.id = orders.item_id"
    )
    op.execute("UPDATE orders SET amount = 0 WHERE amount IS NULL")
    op.alter_column("orders", "amount", nullable=False)


def downgrade() -> None:
    op.drop_column("orders", "amount")
