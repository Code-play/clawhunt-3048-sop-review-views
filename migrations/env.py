"""Alembic environment for the S6-SOPR-002 statistical views.

The URL comes from `DATABASE_URL` (CLI use) or from
`config.attributes["database_url"]` (tests, which create a throwaway database
per test). Nothing is hard-coded here so the same migration runs against a
local PostgreSQL 16 instance, CI, or the client's own environment.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

# Imported so a future `alembic revision --autogenerate` has metadata to diff.
# The migrations delivered for this ticket are hand-written on purpose: the
# view/materialized-view DDL is the deliverable and is kept in sql/*.sql.
from app.models import Base  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def database_url() -> str:
    url = config.attributes.get("database_url") or config.get_main_option("sqlalchemy.url")
    if not url:
        url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "No database URL: set DATABASE_URL (for example "
            "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/sop_review) "
            "or pass config.attributes['database_url'] when driving Alembic."
        )
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
