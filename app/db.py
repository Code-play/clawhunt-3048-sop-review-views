"""Database helpers for the SOP retrospective statistics.

The application layer reads ``v_sop_instance_fact`` and
``mv_sop_completion_weekly`` through the read-only role of the dashboard
service; this module only builds engines from environment variables, because
configuration and secrets are read exclusively from the environment.

Schema objects are owned by Alembic (``alembic upgrade head``), never by
``Base.metadata.create_all``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    """Return the SQLAlchemy URL from ``DATABASE_URL``.

    Raises a readable error instead of silently falling back to a local default,
    so a misconfigured deployment fails at startup rather than against the wrong
    database.
    """

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set (postgresql+psycopg://user:secret@host:port/db)")
    return url


def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url(), pool_pre_ping=True, future=True)


@contextmanager
def session_scope(engine: Engine | None = None) -> Iterator[Session]:
    factory = sessionmaker(bind=engine or make_engine(), expire_on_commit=False)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
