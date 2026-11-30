"""Small helpers shared by the test modules."""

from __future__ import annotations

from sqlalchemy import text

from tests.conftest import Database


def refresh_plain(database: Database) -> None:
    """Blocking refresh - used to populate the materialized view after seeding."""

    with database.engine.begin() as conn:
        conn.execute(text("REFRESH MATERIALIZED VIEW mv_sop_completion_weekly"))


def refresh_concurrently(database: Database) -> None:
    """Non-blocking refresh; requires the unique index and an autocommit session."""

    with database.autocommit() as conn:
        conn.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_sop_completion_weekly"))


def regclass(database: Database, name: str) -> str | None:
    return database.scalar("SELECT to_regclass(:name)::text", {"name": name})


def regprocedure(database: Database, name: str) -> str | None:
    return database.scalar("SELECT to_regprocedure(:name)::text", {"name": name})
