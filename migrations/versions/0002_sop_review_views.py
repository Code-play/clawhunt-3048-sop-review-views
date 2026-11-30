"""Statistical views for the SOP retrospective (S6-SOPR-002).

Creates, in this order:

* ``v_sop_instance_fact``                       - read-only view, one row per instance
* ``mv_sop_completion_weekly``                  - materialized view, org x site x
                                                  template x version x ISO week
* ``ux_mv_sop_completion_weekly_key``           - unique index enabling
                                                  REFRESH ... CONCURRENTLY
* ``refresh_sop_review_views()``                - entry point for the daily 02:00 job

The SQL lives in ``sql/*.sql`` (one statement per file) and is executed from
here, so the delivered DDL is greppable, reviewable and covered by a single
source of truth. Downgrade drops all four objects again, including the function
and the unique index.

Revision ID: 0002_sop_review_views
Revises: 0001_stub_sop_engine
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_sop_review_views"
down_revision: Union[str, None] = "0001_stub_sop_engine"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"

VIEW_SQL = (
    "01_v_sop_instance_fact.sql",
    "02_mv_sop_completion_weekly.sql",
    "03_mv_sop_completion_weekly_unique_index.sql",
    "04_refresh_sop_review_views.sql",
)


def _read(name: str) -> str:
    path = SQL_DIR / name
    if not path.is_file():
        raise RuntimeError(
            f"missing SQL file {path}; run the migration from the delivered repository "
            "(the sql/ directory must sit next to alembic.ini)"
        )
    return path.read_text(encoding="utf-8")


def upgrade() -> None:
    for name in VIEW_SQL:
        op.execute(sa.text(_read(name)))


def downgrade() -> None:
    op.execute(sa.text("DROP FUNCTION IF EXISTS refresh_sop_review_views()"))
    op.execute(sa.text("DROP MATERIALIZED VIEW IF EXISTS mv_sop_completion_weekly"))
    op.execute(sa.text("DROP VIEW IF EXISTS v_sop_instance_fact"))
