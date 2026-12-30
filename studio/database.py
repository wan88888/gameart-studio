"""Portable SQLAlchemy Core schema and Alembic upgrade entrypoint."""

import os
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

metadata = sa.MetaData()


def string(name, default=""):
    return sa.Column(name, sa.Text, nullable=False, server_default=default)


def identifier():
    return sa.Column("id", sa.Text, primary_key=True)


projects = sa.Table(
    "projects", metadata, identifier(), string("name", "默认项目"), sa.UniqueConstraint("name")
)
assets = sa.Table(
    "assets",
    metadata,
    identifier(),
    string("family"),
    sa.Column("version", sa.Integer),
    string("name"),
    string("kind"),
    *(sa.Column(n, sa.Integer) for n in ("width", "height", "cols", "rows", "count", "fps", "star")),
    *(string(n) for n in ("folder", "tags", "author", "origin")),
    sa.Column("delivery", sa.Integer, nullable=False, server_default="0"),
    sa.Column("timing", sa.JSON),
    string("source"),
    string("prompt"),
    sa.Column("created", sa.BigInteger),
    string("project", "default"),
    sa.Column("trashed", sa.Integer, nullable=False, server_default="0"),
    sa.UniqueConstraint("family", "version"),
)
jobs = sa.Table(
    "jobs",
    metadata,
    identifier(),
    string("name"),
    string("kind"),
    string("spec"),
    string("timeline"),
    string("submission"),
    string("status"),
    sa.Column("asset", sa.Text),
    string("error"),
    sa.Column("created", sa.BigInteger),
    *(string(n) for n in ("batch", "parent", "stage", "product", "review", "qc")),
    string("project", "default"),
    sa.Column("position", sa.Integer, nullable=False, server_default="0"),
    sa.Column("cancel_requested", sa.Integer, nullable=False, server_default="0"),
)
preferences = sa.Table(
    "preferences", metadata, sa.Column("id", sa.Integer, primary_key=True), string("config")
)
users = sa.Table(
    "users",
    metadata,
    identifier(),
    string("name"),
    string("password"),
    string("role"),
    sa.UniqueConstraint("name"),
)
sessions = sa.Table(
    "sessions", metadata, identifier(), string("user_id"), sa.Column("expires", sa.BigInteger)
)
updates = sa.Table(
    "updates", metadata, sa.Column("id", sa.Integer, primary_key=True), sa.Column("revision", sa.BigInteger)
)
sa.Index("ix_submission", jobs.c.project, jobs.c.submission)
sa.Index("ix_jobs_queue", jobs.c.status, jobs.c.created, jobs.c.position)
sa.Index("ix_assets_project", assets.c.project, assets.c.trashed, assets.c.created)


@lru_cache(maxsize=8)
def engine(url):
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    if url.startswith("sqlite:"):
        return sa.create_engine(
            url, connect_args={"timeout": 30, "check_same_thread": False}, poolclass=sa.pool.NullPool
        )
    return sa.create_engine(url, pool_pre_ping=True)


def database(root):
    return engine(os.getenv("STUDIO_DATABASE_URL") or f"sqlite:///{root.resolve()}/studio.sqlite")


def migrate(root):
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    with database(root).begin() as conn:
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


@contextmanager
def transaction(root, write=False):
    with database(root).begin() as conn:
        if write and conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        yield conn
        if write:
            conn.execute(updates.update().values(revision=updates.c.revision + 1))


providers = sa.Table(
    "provider_keys",
    metadata,
    identifier(),
    string("encrypted"),
    string("generation"),
    sa.Column("remaining", sa.Integer, nullable=False),
    sa.Column("editors", sa.Boolean, nullable=False),
)

presets = sa.Table(
    "presets",
    metadata,
    identifier(),
    string("project"),
    string("kind"),
    string("name"),
    string("body"),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("star", sa.Integer, nullable=False),
    sa.Column("updated", sa.BigInteger, nullable=False),
    sa.UniqueConstraint("project", "kind", "name"),
)
reviews = sa.Table(
    "asset_reviews",
    metadata,
    identifier(),
    string("project"),
    string("asset"),
    sa.Column("seq", sa.Integer, nullable=False),
    string("body"),
    sa.UniqueConstraint("asset", "seq"),
)
mix_keys = sa.Table("mix_keys", metadata, identifier(), string("digest"), string("secret"))
deliveries = sa.Table(
    "deliveries",
    metadata,
    identifier(),
    string("project"),
    string("body"),
    string("status"),
    sa.Column("created", sa.BigInteger, nullable=False),
    sa.Column("attempts", sa.Integer, nullable=False),
    sa.Column("due", sa.BigInteger, nullable=False),
)
sa.Index("ix_deliveries_due", deliveries.c.status, deliveries.c.due)
