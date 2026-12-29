"""Library metadata and job activity. Keep existing versions and feedback intact."""

import sqlalchemy as sa
from alembic import op

revision = "0005_creation"
down_revision = "0004_production"


def upgrade():
    op.add_column("assets", sa.Column("delivery", sa.Integer, nullable=False, server_default="0"))
    for name in ("folder", "tags", "author", "origin"):
        op.add_column("assets", sa.Column(name, sa.Text, nullable=False, server_default=""))
    for name in ("timeline", "submission"):
        op.add_column("jobs", sa.Column(name, sa.Text, nullable=False, server_default=""))
    op.create_index("ix_submission", "jobs", ["project", "submission"])
