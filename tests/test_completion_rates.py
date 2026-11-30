"""Acceptance criterion 2: rates for the 200 fictional instances match hand calculation.

The expectation is produced by ``tests/expectations.py``, an independent
plain-Python implementation of the metric dictionary, and the test additionally
pins two groups whose arithmetic is written out by hand (the same numbers appear
in VERIFICATION.md).
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text

from tests import expectations, factory, helpers
from tests.conftest import Database
from tests.expectations import GroupKey

WEEKLY_SQL = (
    "SELECT org_id, site_id, template_id, version_no, iso_year, iso_week, "
    "instance_total, instance_completed, completion_rate, step_skip_rate "
    "FROM mv_sop_completion_weekly"
)


def _actual_rows(database: Database) -> dict[GroupKey, dict]:
    return {
        GroupKey(
            row["org_id"],
            row["site_id"],
            row["template_id"],
            row["version_no"],
            row["iso_year"],
            row["iso_week"],
        ): row
        for row in database.rows(WEEKLY_SQL)
    }


def test_two_hundred_instances_match_hand_calculated_rates(database: Database) -> None:
    with database.session() as session:
        dataset = factory.seed_weekly_cohort(session)
        stored_instances = session.execute(text("SELECT count(*) FROM sop_instance")).scalar_one()

    assert stored_instances == 200
    assert len(dataset.eligible_instances()) == 174  # 8 soft-deleted + 18 cancelled

    helpers.refresh_plain(database)
    expected = expectations.weekly_groups(dataset)
    actual = _actual_rows(database)

    # 4 template versions x 2 venues x 12 ISO weeks of the calendar spine.
    assert len(actual) == 96
    assert set(actual) == set(expected)

    for key, group in expected.items():
        row = actual[key]
        assert row["instance_total"] == group.instance_total, key
        assert row["instance_completed"] == group.instance_completed, key
        assert row["completion_rate"] == group.completion_rate, key
        assert row["step_skip_rate"] == group.step_skip_rate, key

    assert sum(row["instance_total"] for row in actual.values()) == 174
    expected_completed = sum(1 for i in dataset.eligible_instances() if i.status == "completed")
    assert sum(row["instance_completed"] for row in actual.values()) == expected_completed

    # Ratios always carry exactly four decimal places when they are not NULL.
    for row in actual.values():
        for column in ("completion_rate", "step_skip_rate"):
            value = row[column]
            if value is not None:
                assert isinstance(value, Decimal)
                assert value.as_tuple().exponent == -4, (column, value)


def test_fact_view_has_one_row_per_eligible_instance(database: Database) -> None:
    with database.session() as session:
        factory.seed_weekly_cohort(session)

    assert database.scalar("SELECT count(*) FROM v_sop_instance_fact") == 174
    assert database.scalar(
        "SELECT count(*) FROM v_sop_instance_fact WHERE status = 'cancelled'"
    ) == 0
    assert database.scalar(
        "SELECT count(DISTINCT owner_role) FROM v_sop_instance_fact"
    ) == len(factory.OWNER_ROLES)


def test_pinned_week_matches_written_arithmetic(database: Database) -> None:
    with database.session() as session:
        factory.seed_weekly_cohort(session)
    helpers.refresh_plain(database)

    template_id = factory.uuid_for("template/opportunity-matching")
    week = factory.week_start(10).isocalendar()

    # (opportunity-matching v1, venue A, week 10): two instances, both in
    # flight, four steps each of which one is skipped.
    #   completion_rate = 0 completed / 2 instances = 0.0000
    #   step_skip_rate  = (1 + 1) skipped / (4 + 4) steps = 2 / 8 = 0.2500
    row = database.rows(
        WEEKLY_SQL + " WHERE org_id = CAST(:org AS uuid) AND site_id = CAST(:site AS uuid)"
        " AND template_id = CAST(:template AS uuid) AND version_no = 1"
        " AND iso_year = :year AND iso_week = :week",
        {
            "org": str(factory.ORG_ID),
            "site": str(factory.SITE_A),
            "template": str(template_id),
            "year": week.year,
            "week": week.week,
        },
    )
    assert len(row) == 1
    row = row[0]
    assert row["instance_total"] == 2
    assert row["instance_completed"] == 0
    assert row["completion_rate"] == Decimal("0.0000")
    assert row["step_skip_rate"] == Decimal("0.2500")

    # (member-onboarding v1, venue B, week 9): two completed instances with
    # three completed steps each.
    #   completion_rate = 2 / 2 = 1.0000, step_skip_rate = 0 / 6 = 0.0000
    row = database.rows(
        WEEKLY_SQL + " WHERE org_id = CAST(:org AS uuid) AND site_id = CAST(:site AS uuid)"
        " AND template_id = CAST(:template AS uuid) AND version_no = 1"
        " AND iso_year = :year AND iso_week = :week",
        {
            "org": str(factory.ORG_ID),
            "site": str(factory.SITE_B),
            "template": str(factory.uuid_for("template/member-onboarding")),
            "year": factory.week_start(9).isocalendar().year,
            "week": factory.week_start(9).isocalendar().week,
        },
    )[0]
    assert row["instance_total"] == 2
    assert row["instance_completed"] == 2
    assert row["completion_rate"] == Decimal("1.0000")
    assert row["step_skip_rate"] == Decimal("0.0000")
