"""Encrypted provider credentials and a shared, finite attempt allowance."""

import sqlalchemy as sa
from alembic import op

revision = "0003_providers"
down_revision = "0002_platform"


def upgrade():
    op.create_table(
        "provider_keys",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("encrypted", sa.Text, nullable=False),
        sa.Column("generation", sa.Text, nullable=False),
        sa.Column("remaining", sa.Integer, nullable=False),
        sa.Column("editors", sa.Boolean, nullable=False),
    )
