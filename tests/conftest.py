"""Pytest fixtures: one throwaway PostgreSQL database per test.

Every test gets a fresh database created from the server template, migrated with
``alembic upgrade head``, seeded with fictitious data and dropped afterwards.
That is what makes "a temporary PostgreSQL 16 instance" reproducible: point
``TEST_DATABASE_URL`` at any PG16 server (``scripts/run_tests_with_pg.py`` starts
and discards a throwaway container for you) and the suite creates and destroys
its own databases inside it.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parents[1]


class Database:
    """A migrated, disposable database plus its Alembic configuration."""

    def __init__(self, name: str, url: URL, engine: Engine) -> None:
        self.name = name
        self.url = url
        self.engine = engine
        self._factory = sessionmaker(bind=engine, expire_on_commit=False)

    # -- Alembic ---------------------------------------------------------
    def alembic_config(self) -> Config:
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "migrations"))
        cfg.attributes["database_url"] = self.url.render_as_string(hide_password=False)
        return cfg

    def upgrade(self, revision: str = "head") -> None:
        command.upgrade(self.alembic_config(), revision)

    def downgrade(self, revision: str) -> None:
        command.downgrade(self.alembic_config(), revision)

    def current_revision(self) -> str | None:
        with self.engine.connect() as conn:
            return conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()

    # -- data access -----------------------------------------------------
    def session(self) -> Session:
        return self._factory()

    def scalar(self, sql: str, params: dict | None = None):
        with self.engine.connect() as conn:
            return conn.execute(text(sql), params or {}).scalar_one()

    def rows(self, sql: str, params: dict | None = None) -> list[dict]:
        with self.engine.connect() as conn:
            return [dict(r) for r in conn.execute(text(sql), params or {}).mappings().all()]

    def autocommit(self):
        """Connection that commits each statement on its own (needed by REFRESH CONCURRENTLY)."""

        return self.engine.connect().execution_options(isolation_level="AUTOCOMMIT")


@pytest.fixture(scope="session")
def admin_url() -> URL:
    raw = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not raw:
        pytest.fail(
            "TEST_DATABASE_URL is not set. Start a throwaway PostgreSQL 16 with "
            "`python scripts/run_tests_with_pg.py` or point TEST_DATABASE_URL at an "
            "empty PostgreSQL 16 database such as "
            "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/postgres."
        )
    return make_url(raw)


@pytest.fixture(scope="session")
def admin_engine(admin_url: URL) -> Engine:
    engine = create_engine(admin_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    yield engine
    engine.dispose()


@pytest.fixture()
def database(admin_engine: Engine, admin_url: URL) -> Database:
    name = "t_" + uuid.uuid4().hex[:16]
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))

    url = admin_url.set(database=name)
    engine = create_engine(url, future=True)
    db = Database(name=name, url=url, engine=engine)
    db.upgrade()
    try:
        yield db
    finally:
        engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
