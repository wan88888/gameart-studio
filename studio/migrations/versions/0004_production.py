"""Project presets, immutable feedback and PlayMix outbox."""

import json
import uuid

import sqlalchemy as sa
from alembic import op

revision = "0004_production"
down_revision = "0003_providers"


def upgrade():
    def fields(*names):
        return [
            sa.Column("id", sa.Text, primary_key=True),
            *(sa.Column(name, sa.Text, nullable=False) for name in names),
        ]

    op.create_table(
        "presets",
        *fields("project", "kind", "name", "body"),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("star", sa.Integer, nullable=False),
        sa.Column("updated", sa.BigInteger, nullable=False),
        sa.UniqueConstraint("project", "kind", "name"),
    )
    reviews = op.create_table(
        "asset_reviews",
        *fields("project", "asset", "body"),
        sa.Column("seq", sa.Integer, nullable=False),
        sa.UniqueConstraint("asset", "seq"),
    )
    op.create_table("mix_keys", *fields("digest", "secret"))
    op.create_table(
        "deliveries",
        *fields("project", "body", "status"),
        sa.Column("created", sa.BigInteger, nullable=False),
        sa.Column("attempts", sa.Integer, nullable=False),
        sa.Column("due", sa.BigInteger, nullable=False),
    )
    op.create_index("ix_deliveries_due", "deliveries", ["status", "due"])
    conn = op.get_bind()
    for project, asset, raw in conn.execute(
        sa.text("SELECT project,asset,review FROM jobs WHERE asset IS NOT NULL AND review!=''")
    ).all():
        body = {**json.loads(raw), "actor": "历史记录", "assignee": "", "action": "legacy"}
        conn.execute(
            reviews.insert().values(
                id=uuid.uuid4().hex, project=project, asset=asset, seq=1, body=json.dumps(body)
            )
        )
