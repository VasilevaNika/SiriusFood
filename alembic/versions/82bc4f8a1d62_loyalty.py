"""Promo codes and loyalty accounts."""

from alembic import op
import sqlalchemy as sa

revision = "82bc4f8a1d62"
down_revision = "71ca9ea13307"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "promo_codes",
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("discount_type", sa.String(12), nullable=False),
        sa.Column("discount_value", sa.Numeric(12, 2), nullable=False),
        sa.Column("valid_from", sa.DateTime(), nullable=False),
        sa.Column("valid_until", sa.DateTime(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("current_uses", sa.Integer(), nullable=False),
        sa.Column("min_order_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "promo_code_usages",
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), primary_key=True),
        sa.Column("code", sa.String(40), sa.ForeignKey("promo_codes.code"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint("code", "user_id"),
    )
    op.create_table(
        "loyalty_accounts",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("balance", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_earned", sa.Numeric(12, 2), nullable=False),
        sa.Column("tier", sa.String(8), nullable=False),
    )
    op.create_table(
        "loyalty_transactions",
        sa.Column("idempotency_key", sa.String(80), primary_key=True),
        sa.Column("account_id", sa.Integer(), sa.ForeignKey("loyalty_accounts.user_id"), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("type", sa.String(8), nullable=False),
    )
    op.create_index("ix_loyalty_transactions_account_id", "loyalty_transactions", ["account_id"])


def downgrade():
    for table in ("loyalty_transactions", "loyalty_accounts", "promo_code_usages", "promo_codes"):
        op.drop_table(table)
