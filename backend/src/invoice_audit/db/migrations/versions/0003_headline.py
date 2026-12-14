"""keep the title of the most important finding with the invoice, for the queue"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invoices", sa.Column("headline", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("invoices", "headline")
