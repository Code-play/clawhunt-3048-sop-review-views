"""Fact-view rules: population, durations, overdue and step roll-up.

These are the boundary rules the metric dictionary requires and the scope of the
ticket repeats: soft-deleted and cancelled instances are excluded, paused
instances are never overdue, a re-executed step is counted once with its last
valid status, a cancelled step is not a step "that should have been executed",
and a missing timestamp yields a NULL duration.
"""

from __future__ import annotations

from tests import factory
from tests.conftest import Database

FACT_SQL = (
    "SELECT instance_id, org_id, site_id, template_id, version_no, owner_role, status, "
    "step_total, step_completed, step_skipped, started_at, finished_at, duration_minutes, is_overdue "
    "FROM v_sop_instance_fact"
)


def _by_tag(database: Database, dataset) -> dict[str, dict]:
    rows = {str(row["instance_id"]): row for row in database.rows(FACT_SQL)}
    return {str(row.id): rows[str(row.id)] for row in dataset.instances if str(row.id) in rows}


def test_excludes_cancelled_and_soft_deleted_instances(database: Database) -> None:
    with database.session() as session:
        dataset = factory.seed_fact_rule_cases(session)

    rows = _by_tag(database, dataset)
    assert len(dataset.instances) == 8
    assert len(rows) == 6
    assert "cancelled" not in {row["status"] for row in rows.values()}

    cancelled_id = str(factory.uuid_for("rules/cancelled"))
    deleted_id = str(factory.uuid_for("rules/soft-deleted"))
    assert cancelled_id not in rows
    assert deleted_id not in rows


def test_overdue_rules(database: Database) -> None:
    with database.session() as session:
        factory.seed_fact_rule_cases(session)

    rows = {
        str(row["instance_id"]): row
        for row in database.rows(FACT_SQL)
    }
    late = rows[str(factory.uuid_for("rules/late-finish"))]
    assert late["is_overdue"] is True
    assert late["duration_minutes"] == 90  # 09:00 -> 10:30

    open_overdue = rows[str(factory.uuid_for("rules/open-overdue"))]
    assert open_overdue["is_overdue"] is True
    assert open_overdue["duration_minutes"] is None  # still open

    future = rows[str(factory.uuid_for("rules/future-due"))]
    assert future["is_overdue"] is False

    paused = rows[str(factory.uuid_for("rules/paused"))]
    assert paused["is_overdue"] is False  # dictionary boundary rule 2


def test_step_rollup_uses_the_last_attempt_and_skips_cancelled_steps(database: Database) -> None:
    with database.session() as session:
        factory.seed_fact_rule_cases(session)

    rows = {str(row["instance_id"]): row for row in database.rows(FACT_SQL)}

    # s1: attempt 1 abandoned (pending), attempt 2 completed -> one completed step.
    # s2: cancelled -> not part of step_total.
    redo = rows[str(factory.uuid_for("rules/redo-and-cancelled-step"))]
    assert redo["step_total"] == 1
    assert redo["step_completed"] == 1
    assert redo["step_skipped"] == 0

    no_steps = rows[str(factory.uuid_for("rules/no-steps"))]
    assert no_steps["step_total"] == 0
    assert no_steps["step_completed"] == 0
    assert no_steps["step_skipped"] == 0


def test_view_projects_owner_role_and_version(database: Database) -> None:
    with database.session() as session:
        factory.seed_fact_rule_cases(session)

    rows = database.rows(FACT_SQL)
    assert {row["owner_role"] for row in rows} == {"account_manager"}
    assert {row["version_no"] for row in rows} == {1}
    assert {row["template_id"] for row in rows} == {factory.uuid_for("template/fact-rules")}
