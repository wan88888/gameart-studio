"""Workspace partitions, reversible deletion, sessions and job notifications."""

import sqlalchemy as sa
from alembic import op

revision = "0002_platform"
down_revision = "0001_studio"


def upgrade():
    projects = op.create_table(
        "projects",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, unique=True, nullable=False),
    )
    op.bulk_insert(projects, [{"id": "default", "name": "默认项目"}])
    for table in ("assets", "jobs"):
        op.add_column(table, sa.Column("project", sa.Text, nullable=False, server_default="default"))
    op.add_column("assets", sa.Column("trashed", sa.Integer, nullable=False, server_default="0"))
    for name in ("position", "cancel_requested"):
        op.add_column("jobs", sa.Column(name, sa.Integer, nullable=False, server_default="0"))
    if op.get_bind().dialect.name == "sqlite":
        op.execute("UPDATE jobs SET position=rowid")
    op.create_index("ix_assets_project", "assets", ["project", "trashed", "created"])
    op.create_index("ix_jobs_queue", "jobs", ["status", "created", "position"])
    op.create_table(
        "users",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, unique=True, nullable=False),
        sa.Column("password", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("user_id", sa.Text, nullable=False),
        sa.Column("expires", sa.BigInteger, nullable=False),
    )
    changes = op.create_table(
        "updates",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("revision", sa.BigInteger, nullable=False),
    )
    op.bulk_insert(changes, [{"id": 1, "revision": 1}])
