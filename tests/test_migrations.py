"""Acceptance criterion 1: upgrade / downgrade round trip.

* ``alembic upgrade head`` succeeds on a clean database.
* ``alembic downgrade -1`` succeeds and drops both statistical objects.
* The stub base tables survive that downgrade (only the view revision is undone).
* ``alembic downgrade base`` rebuilds the whole chain, and ``upgrade head`` works
  again afterwards.
"""

from __future__ import annotations

from tests.conftest import Database
from tests.helpers import regclass, regprocedure

VIEW = "public.v_sop_instance_fact"
MATERIALIZED_VIEW = "public.mv_sop_completion_weekly"
FUNCTION = "public.refresh_sop_review_views()"
UNIQUE_INDEX = "public.ux_mv_sop_completion_weekly_key"

BASE_TABLES = (
    "public.sop_template",
    "public.sop_template_version",
    "public.sop_instance",
    "public.sop_step_run",
)


def test_upgrade_head_creates_both_objects(database: Database) -> None:
    assert database.current_revision() == "0002_sop_review_views"
    assert regclass(database, VIEW) == "v_sop_instance_fact"
    assert regclass(database, MATERIALIZED_VIEW) == "mv_sop_completion_weekly"
    assert regclass(database, UNIQUE_INDEX) == "ux_mv_sop_completion_weekly_key"
    assert regprocedure(database, FUNCTION) == "refresh_sop_review_views()"


def test_downgrade_minus_one_drops_both_views_and_keeps_base_tables(database: Database) -> None:
    database.downgrade("-1")

    assert database.current_revision() == "0001_stub_sop_engine"
    assert regclass(database, VIEW) is None
    assert regclass(database, MATERIALIZED_VIEW) is None
    assert regclass(database, UNIQUE_INDEX) is None
    assert regprocedure(database, FUNCTION) is None
    for table in BASE_TABLES:
        assert regclass(database, table) is not None, table

    database.upgrade("head")
    assert database.current_revision() == "0002_sop_review_views"
    assert regclass(database, VIEW) is not None
    assert regclass(database, MATERIALIZED_VIEW) is not None
    assert database.scalar(
        "SELECT relispopulated FROM pg_class WHERE oid = 'mv_sop_completion_weekly'::regclass"
    ) is True


def test_downgrade_base_then_upgrade_head_again(database: Database) -> None:
    database.downgrade("base")

    assert database.current_revision() is None
    for name in (VIEW, MATERIALIZED_VIEW, UNIQUE_INDEX):
        assert regclass(database, name) is None, name
    assert regprocedure(database, FUNCTION) is None
    for table in BASE_TABLES:
        assert regclass(database, table) is None, table

    database.upgrade("head")
    assert database.current_revision() == "0002_sop_review_views"
    assert regclass(database, VIEW) is not None
    assert regclass(database, MATERIALIZED_VIEW) is not None


def test_fact_view_exposes_the_documented_columns(database: Database) -> None:
    columns = database.rows(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'v_sop_instance_fact' "
        "ORDER BY ordinal_position"
    )
    assert [c["column_name"] for c in columns] == [
        "instance_id",
        "org_id",
        "site_id",
        "template_id",
        "version_no",
        "owner_role",
        "status",
        "step_total",
        "step_completed",
        "step_skipped",
        "started_at",
        "finished_at",
        "duration_minutes",
        "is_overdue",
    ]


def test_weekly_view_columns_and_ratio_scale(database: Database) -> None:
    # information_schema does not expose materialized views, so read pg_attribute.
    columns = database.rows(
        "SELECT a.attname AS column_name, format_type(a.atttypid, a.atttypmod) AS data_type "
        "  FROM pg_attribute a "
        " WHERE a.attrelid = 'mv_sop_completion_weekly'::regclass "
        "   AND a.attnum > 0 AND NOT a.attisdropped "
        " ORDER BY a.attnum"
    )
    assert [c["column_name"] for c in columns] == [
        "org_id",
        "site_id",
        "template_id",
        "version_no",
        "iso_year",
        "iso_week",
        "week_start",
        "instance_total",
        "instance_completed",
        "completion_rate",
        "step_skip_rate",
    ]
    types = {c["column_name"]: c["data_type"] for c in columns}
    assert types["completion_rate"] == "numeric(9,4)"
    assert types["step_skip_rate"] == "numeric(9,4)"
