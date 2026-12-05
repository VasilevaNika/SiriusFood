"""add menu categories

Revision ID: 7b3e91c04a5d
Revises: c850fb4e9f16
Create Date: 2026-11-06 12:10:41.318204

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7b3e91c04a5d'
down_revision: Union[str, None] = 'c850fb4e9f16'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    # Колонка необязательная: у уже существующих блюд категории нет.
    op.add_column("menu_items", sa.Column("category_id", sa.Integer(), nullable=True))
    op.create_index(op.f("ix_menu_items_category_id"), "menu_items", ["category_id"], unique=False)
    op.create_foreign_key(
        "menu_items_category_id_fkey", "menu_items", "categories", ["category_id"], ["id"]
    )


def downgrade() -> None:
    op.drop_constraint("menu_items_category_id_fkey", "menu_items", type_="foreignkey")
    op.drop_index(op.f("ix_menu_items_category_id"), table_name="menu_items")
    op.drop_column("menu_items", "category_id")
    op.drop_table("categories")
