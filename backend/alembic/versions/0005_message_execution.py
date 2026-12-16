"""Store optional execution details with assistant messages."""

import sqlalchemy as sa

from alembic import op

revision = "0005_message_execution"
down_revision = "0004_background_ingestion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("execution", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "execution")
