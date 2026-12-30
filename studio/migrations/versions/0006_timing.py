"""Keep legacy versions at their existing fixed frame rate."""

import sqlalchemy as sa
from alembic import op

revision = "0006_timing"
down_revision = "0005_creation"


def upgrade():
    op.add_column("assets", sa.Column("timing", sa.JSON, nullable=True))
