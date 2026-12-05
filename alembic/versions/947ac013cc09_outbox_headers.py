"""Keep observability context across the transactional outbox."""
from alembic import op
import sqlalchemy as sa

revision = "947ac013cc09"
down_revision = "6acfd3069e41"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("event_outbox", sa.Column("headers", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("event_outbox", "headers")
