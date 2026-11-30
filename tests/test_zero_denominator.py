"""Acceptance criterion 3: a zero denominator yields NULL, never 0.

Two cases are asserted:

* ``seed_hand_calc`` - the arithmetic is small enough to be done by hand:
  venue B only has instances in week 0, so its week 1 and week 2 groups have
  ``instance_total = 0`` and must report NULL; venue A week 1 contains a single
  instance without any step, so its ``step_skip_rate`` must be NULL while its
  ``completion_rate`` is a real 0.0000;
* ``seed_weekly_cohort`` - the 200-instance cohort contains an empty week (gap)
  and an all-cancelled week, which must also surface as ``instance_total = 0``
  with NULL ratios instead of disappearing from the series.
"""

from __future__ import annotations

from decimal import Decimal

from tests import factory, helpers
from tests.conftest import Database

WEEKLY_SQL = (
    "SELECT site_id, iso_year, iso_week, instance_total, instance_completed, "
    "completion_rate, step_skip_rate FROM mv_sop_completion_weekly "
    "ORDER BY site_id, iso_year, iso_week"
)


def _week(site_id, week_index):
    iso = factory.week_start(week_index).isocalendar()
    return (site_id, iso.year, iso.week)


def test_hand_calculated_dataset_has_null_for_zero_denominators(database: Database) -> None:
    with database.session() as session:
        factory.seed_hand_calc(session)
    helpers.refresh_plain(database)

    rows = {
        (row["site_id"], row["iso_year"], row["iso_week"]): row
        for row in database.rows(WEEKLY_SQL)
    }
    assert len(rows) == 6  # 2 venues x 3 weeks

    # Venue A, week 0: A1 (4 steps: 3 completed + 1 skipped) and A2
    # (3 steps: 1 completed + 1 skipped + 1 pending)
    #   completion_rate = 1 completed / 2 instances = 0.5000
    #   step_skip_rate  = 2 skipped / 7 steps        = 0.2857
    week0_a = rows[_week(factory.SITE_A, 0)]
    assert week0_a["instance_total"] == 2
    assert week0_a["instance_completed"] == 1
    assert week0_a["completion_rate"] == Decimal("0.5000")
    assert week0_a["step_skip_rate"] == Decimal("0.2857")

    # Venue A, week 1: A3 is cancelled (excluded) and A4 has no step at all.
    #   completion_rate = 0 / 1 = 0.0000, step_skip_rate = NULL (0 / 0)
    week1_a = rows[_week(factory.SITE_A, 1)]
    assert week1_a["instance_total"] == 1
    assert week1_a["instance_completed"] == 0
    assert week1_a["completion_rate"] == Decimal("0.0000")
    assert week1_a["step_skip_rate"] is None

    # Venue A, week 2: A5, 1 completed instance, 1 completed step.
    week2_a = rows[_week(factory.SITE_A, 2)]
    assert week2_a["instance_total"] == 1
    assert week2_a["completion_rate"] == Decimal("1.0000")
    assert week2_a["step_skip_rate"] == Decimal("0.0000")

    # Venue B, week 0: B1, one completed instance, two skipped steps.
    week0_b = rows[_week(factory.SITE_B, 0)]
    assert week0_b["instance_total"] == 1
    assert week0_b["completion_rate"] == Decimal("1.0000")
    assert week0_b["step_skip_rate"] == Decimal("1.0000")

    # Venue B, weeks 1 and 2: nothing happened there -> denominator 0.
    for week_index in (1, 2):
        row = rows[_week(factory.SITE_B, week_index)]
        assert row["instance_total"] == 0
        assert row["instance_completed"] == 0
        assert row["completion_rate"] is None
        assert row["step_skip_rate"] is None

    # The cancelled instance never enters the cohort.
    assert database.scalar("SELECT sum(instance_total) FROM mv_sop_completion_weekly") == 5


def test_cohort_gap_and_all_cancelled_week_report_null(database: Database) -> None:
    with database.session() as session:
        factory.seed_weekly_cohort(session)
    helpers.refresh_plain(database)

    empty_groups = database.rows(
        "SELECT site_id, template_id, version_no, iso_year, iso_week, instance_total, "
        "completion_rate, step_skip_rate FROM mv_sop_completion_weekly "
        "WHERE instance_total = 0 ORDER BY iso_week"
    )
    assert empty_groups, "the date spine must keep denominator-zero groups"

    for group in empty_groups:
        assert group["completion_rate"] is None
        assert group["step_skip_rate"] is None

    # The deliberate gap: member-onboarding v1, venue A, week 5.
    gap_iso = factory.week_start(5).isocalendar()
    gap = [
        g
        for g in empty_groups
        if g["template_id"] == factory.uuid_for("template/member-onboarding")
        and g["site_id"] == factory.SITE_A
        and g["version_no"] == 1
        and (g["iso_year"], g["iso_week"]) == (gap_iso.year, gap_iso.week)
    ]
    assert len(gap) == 1
    assert gap[0]["instance_total"] == 0

    # The all-cancelled week: opportunity-matching v2, venue A, week 9.
    cancelled_iso = factory.week_start(9).isocalendar()
    cancelled = [
        g
        for g in empty_groups
        if g["template_id"] == factory.uuid_for("template/opportunity-matching")
        and g["site_id"] == factory.SITE_A
        and g["version_no"] == 2
        and (g["iso_year"], g["iso_week"]) == (cancelled_iso.year, cancelled_iso.week)
    ]
    assert len(cancelled) == 1

    # Same cohort: a group with real instances but no steps keeps a NULL skip
    # rate while its completion rate stays a number.
    zero_step_groups = database.rows(
        "SELECT instance_total, instance_completed, completion_rate, step_skip_rate "
        "FROM mv_sop_completion_weekly "
        "WHERE instance_total > 0 AND step_skip_rate IS NULL"
    )
    assert zero_step_groups
    for group in zero_step_groups:
        assert group["completion_rate"] is not None


def test_zero_denominator_is_expressed_in_the_sql(database: Database) -> None:
    """Guard against a future edit replacing the NULL rule by COALESCE(..., 0)."""

    definition = database.scalar("SELECT pg_get_viewdef('mv_sop_completion_weekly'::regclass, true)")
    assert "THEN NULL" in definition
    assert "COALESCE(w.completion_rate, 0)" not in definition
    assert "COALESCE(w.step_skip_rate, 0)" not in definition
    assert "round(" in definition
