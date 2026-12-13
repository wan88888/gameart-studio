"""Adopt existing SQLite workspaces without replacing their data or files."""

import sqlalchemy as sa
from alembic import op

revision = "0001_studio"
down_revision = None


def upgrade():
    old = sa.inspect(op.get_bind())
    if not old.has_table("assets"):
        op.create_table(
            "assets",
            sa.Column("id", sa.Text, primary_key=True),
            sa.Column("family", sa.Text),
            sa.Column("version", sa.Integer),
            sa.Column("name", sa.Text),
            sa.Column("kind", sa.Text),
            *(sa.Column(n, sa.Integer) for n in ("width", "height", "cols", "rows", "count", "fps", "star")),
            sa.Column("source", sa.Text),
            sa.Column("prompt", sa.Text),
            sa.Column("created", sa.BigInteger),
            sa.UniqueConstraint("family", "version"),
        )
    if not old.has_table("jobs"):
        op.create_table(
            "jobs",
            sa.Column("id", sa.Text, primary_key=True),
            *(sa.Column(n, sa.Text) for n in ("name", "kind", "spec", "status", "asset", "error")),
            sa.Column("created", sa.BigInteger),
        )
    if not old.has_table("preferences"):
        op.create_table(
            "preferences", sa.Column("id", sa.Integer, primary_key=True), sa.Column("config", sa.Text)
        )
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("jobs")}
    for name in ("batch", "parent", "stage", "product", "review", "qc"):
        if name not in columns:
            op.add_column("jobs", sa.Column(name, sa.Text, nullable=False, server_default=""))
