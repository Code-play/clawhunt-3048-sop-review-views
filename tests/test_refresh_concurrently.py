"""Acceptance criterion 4: REFRESH ... CONCURRENTLY works without a missing-index error.

The test proves the causality instead of only the happy path:

* the unique index exists, is unique, has no WHERE predicate and no expression;
* ``REFRESH MATERIALIZED VIEW CONCURRENTLY`` succeeds on a populated view;
* after dropping the index the same statement fails with the documented
  "create a unique index" error, and succeeds again once the index is restored;
* ``refresh_sop_review_views()`` refreshes the view, both standalone and inside
  an explicit transaction (a scheduler may wrap the call).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests import factory, helpers
from tests.conftest import Database

KEY_COLUMNS = "org_id, site_id, template_id, version_no, iso_year, iso_week"


def test_unique_index_covers_every_row(database: Database) -> None:
    row = database.rows(
        "SELECT i.indisunique, i.indpred IS NULL AS no_predicate, "
        "       i.indexprs IS NULL AS no_expression, pg_get_indexdef(i.indexrelid) AS definition "
        "  FROM pg_index i "
        " WHERE i.indexrelid = 'ux_mv_sop_completion_weekly_key'::regclass"
    )
    assert len(row) == 1
    index = row[0]
    assert index["indisunique"] is True
    assert index["no_predicate"] is True
    assert index["no_expression"] is True
    assert f"USING btree ({KEY_COLUMNS})" in index["definition"]
    assert "WHERE" not in index["definition"]

    # Every key column is NOT NULL, so no row can escape the uniqueness rule.
    nullable = database.rows(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'mv_sop_completion_weekly' "
        "  AND column_name = ANY(:columns) AND is_nullable = 'YES'",
        {"columns": ["org_id", "site_id", "template_id", "version_no", "iso_year", "iso_week"]},
    )
    assert nullable == []


def test_refresh_concurrently_succeeds_and_keeps_the_snapshot(database: Database) -> None:
    with database.session() as session:
        factory.seed_hand_calc(session)

    helpers.refresh_plain(database)
    before = database.rows(
        "SELECT org_id, site_id, iso_year, iso_week, instance_total, completion_rate "
        "FROM mv_sop_completion_weekly ORDER BY iso_year, iso_week, site_id"
    )
    assert len(before) == 6

    helpers.refresh_concurrently(database)

    after = database.rows(
        "SELECT org_id, site_id, iso_year, iso_week, instance_total, completion_rate "
        "FROM mv_sop_completion_weekly ORDER BY iso_year, iso_week, site_id"
    )
    assert after == before

    week0 = [
        row
        for row in after
        if row["site_id"] == factory.SITE_A and row["iso_week"] == factory.week_start(0).isocalendar().week
    ]
    assert len(week0) == 1
    assert week0[0]["instance_total"] == 2
    assert week0[0]["completion_rate"] == Decimal("0.5000")


def test_concurrent_refresh_fails_without_the_unique_index(database: Database) -> None:
    with database.session() as session:
        factory.seed_hand_calc(session)
    helpers.refresh_plain(database)

    with database.autocommit() as conn:
        conn.execute(text("DROP INDEX ux_mv_sop_completion_weekly_key"))

    with pytest.raises(DBAPIError) as error:
        helpers.refresh_concurrently(database)
    message = str(error.value).lower()
    assert "concurrently" in message
    assert "unique index" in message

    with database.autocommit() as conn:
        conn.execute(
            text(
                "CREATE UNIQUE INDEX ux_mv_sop_completion_weekly_key "
                "ON mv_sop_completion_weekly (org_id, site_id, template_id, version_no, iso_year, iso_week)"
            )
        )
    helpers.refresh_concurrently(database)
    assert database.scalar("SELECT count(*) FROM mv_sop_completion_weekly") == 6


def test_refresh_function_is_callable(database: Database) -> None:
    with database.session() as session:
        factory.seed_hand_calc(session)
    helpers.refresh_plain(database)

    with database.session() as session:
        finished_at = session.execute(text("SELECT refresh_sop_review_views()")).scalar_one()
    assert finished_at is not None
    assert database.scalar("SELECT count(*) FROM mv_sop_completion_weekly") == 6

    # A scheduler that wraps the call in an explicit transaction also works.
    with database.engine.begin() as conn:
        assert conn.execute(text("SELECT refresh_sop_review_views()")).scalar_one() is not None

    # The function is the documented integration point, so it must be callable
    # from the application layer too.
    from app.statistics import refresh_views

    with database.session() as session:
        stamp = refresh_views(session)
    assert isinstance(stamp, str) and "T" in stamp

    assert database.scalar(
        "SELECT relispopulated FROM pg_class WHERE oid = 'mv_sop_completion_weekly'::regclass"
    ) is True
