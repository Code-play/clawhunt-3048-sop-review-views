"""Fictitious data factory for the S6-SOPR-002 tests.

No real person or enterprise appears here: every id is a UUIDv5 derived from a
fixed namespace, every name is invented, and the data is fully deterministic so
the hand calculation in ``tests/expectations.py`` (and in VERIFICATION.md) stays
reproducible run after run.

Two datasets are produced:

``seed_weekly_cohort``
    3 templates (4 template versions), 2 venues and exactly **200** execution
    instances spread over 12 ISO weeks, plus their step runs. It contains
    deleted, cancelled, paused, re-executed steps and zero-step instances, and
    it deliberately leaves one template/venue/week empty and makes another one
    all-cancelled, so the denominator-zero groups exist without hand-crafted SQL.

``seed_hand_calc``
    A six-instance, three-week dataset with small enough numbers to be calculated
    by hand (the arithmetic is written out in VERIFICATION.md).

``seed_fact_rule_cases``
    The boundary cases of ``v_sop_instance_fact``: soft delete, cancellation,
    pause, late finish, open overdue instance, future due date, re-executed step,
    cancelled step, missing duration and an instance without steps.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import SopInstance, SopStepRun, SopTemplate, SopTemplateVersion

UTC = timezone.utc
ORG_ID = uuid.uuid5(uuid.NAMESPACE_URL, "clawhunt-3048/org/member-space-fictional")
SITE_A = uuid.uuid5(uuid.NAMESPACE_URL, "clawhunt-3048/site/hangzhou-hub")
SITE_B = uuid.uuid5(uuid.NAMESPACE_URL, "clawhunt-3048/site/ningbo-hub")
SITES = (SITE_A, SITE_B)

# 2026-09-07 is a Monday; ISO weeks 37..48 are covered by WEEK_COUNT weeks.
WEEK0 = date(2026, 9, 7)
WEEK_COUNT = 12

OWNER_ROLES = ("account_manager", "service_agent", "sales_representative")

TEMPLATE_SPECS = (
    ("member-onboarding", "New member onboarding", ((1,),)),
    ("opportunity-matching", "Business opportunity matching", ((1, 2),)),
    ("renewal-alert", "Renewal alert", ((1,),)),
)
# (template code, version_no) combos in the cohort order used below.
COMBOS = (
    ("member-onboarding", 1),
    ("opportunity-matching", 1),
    ("opportunity-matching", 2),
    ("renewal-alert", 1),
)


def _uuid(tag: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"clawhunt-3048/{tag}")


def _week_start(week_index: int) -> date:
    return WEEK0 + timedelta(days=7 * week_index)


# Public aliases so the test modules do not reach into private helpers.
uuid_for = _uuid
week_start = _week_start


def _in_week(week_index: int, hour: int) -> datetime:
    return datetime.combine(_week_start(week_index), time(hour=hour, minute=0), tzinfo=UTC)


@dataclass
class Dataset:
    templates: list[SopTemplate] = field(default_factory=list)
    versions: list[SopTemplateVersion] = field(default_factory=list)
    instances: list[SopInstance] = field(default_factory=list)
    step_runs: list[SopStepRun] = field(default_factory=list)

    def eligible_instances(self) -> list[SopInstance]:
        return [i for i in self.instances if i.deleted_at is None and i.status != "cancelled"]


# --------------------------------------------------------------------------- #
# 200-instance weekly cohort                                                   #
# --------------------------------------------------------------------------- #
def _cohort_status(combo_index: int, site_index: int, k: int) -> str:
    # (opportunity-matching v2, venue A, week 9) is an all-cancelled group.
    if combo_index == 2 and site_index == 0 and k % WEEK_COUNT == 9:
        return "cancelled"
    if k % 17 == 0:
        return "cancelled"
    if k % 13 == 0:
        return "completed"  # soft-deleted below
    if k % 11 == 0:
        return "paused"
    if k % 3 == 0:
        return "completed"
    if k % 3 == 1:
        return "in_progress"
    return "pending"


def _cohort_step_statuses(instance_status: str, n_steps: int, k: int) -> list[str]:
    if instance_status == "completed":
        if n_steps >= 2 and k % 4 == 0:
            return ["completed"] * (n_steps - 1) + ["skipped"]
        return ["completed"] * n_steps
    if instance_status in ("in_progress", "paused"):
        done = n_steps // 2
        statuses = ["completed"] * done
        if n_steps - done >= 1:
            statuses.append("skipped")
        statuses.extend(["pending"] * max(0, n_steps - done - 1))
        return statuses
    return ["pending"] * n_steps


def seed_weekly_cohort(session: Session) -> Dataset:
    """Create 3 templates / 4 versions / 2 venues / 200 instances over 12 weeks."""

    dataset = Dataset()

    templates: dict[str, SopTemplate] = {}
    for code, name, versions in TEMPLATE_SPECS:
        template = SopTemplate(
            id=_uuid(f"template/{code}"),
            org_id=ORG_ID,
            site_id=SITE_A,
            created_at=_in_week(0, 8),
            code=code,
            name=name,
            status="active",
        )
        templates[code] = template
        dataset.templates.append(template)
        for version_no in versions[0]:
            dataset.versions.append(
                SopTemplateVersion(
                    id=_uuid(f"version/{code}/v{version_no}"),
                    org_id=ORG_ID,
                    site_id=SITE_A,
                    created_at=_in_week(0, 8),
                    template_id=template.id,
                    version_no=version_no,
                    status="published",
                )
            )

    session.add_all(dataset.templates + dataset.versions)
    session.flush()

    for combo_index, (code, version_no) in enumerate(COMBOS):
        template = templates[code]
        for site_index, site_id in enumerate(SITES):
            for k in range(25):
                global_index = combo_index * 50 + site_index * 25 + k
                week_index = k % WEEK_COUNT
                if combo_index == 0 and site_index == 0 and week_index == 5:
                    # Deliberate empty week: a gap in one template/venue series.
                    week_index = 6

                status = _cohort_status(combo_index, site_index, k)
                created_at = _in_week(week_index, 9 + (k % 8))
                started_at = (
                    created_at + timedelta(hours=2)
                    if status in ("completed", "in_progress", "paused")
                    else None
                )
                finished_at = (
                    started_at + timedelta(minutes=15 + 5 * k) if status == "completed" else None
                )
                deleted_at = (
                    created_at + timedelta(days=3) if k % 13 == 0 and k % 17 != 0 else None
                )
                instance = SopInstance(
                    id=_uuid(f"instance/{global_index}"),
                    org_id=ORG_ID,
                    site_id=site_id,
                    created_at=created_at,
                    deleted_at=deleted_at,
                    template_id=template.id,
                    version_no=version_no,
                    owner_role=OWNER_ROLES[(combo_index + site_index + k) % len(OWNER_ROLES)],
                    status=status,
                    due_at=created_at + timedelta(days=7),
                    started_at=started_at,
                    finished_at=finished_at,
                )
                dataset.instances.append(instance)

                n_steps = k % 6
                step_statuses = _cohort_step_statuses(status, n_steps, k)
                for step_index, step_status in enumerate(step_statuses, start=1):
                    step_key = f"s{step_index}"
                    if k % 19 == 0 and step_index == n_steps and n_steps >= 2:
                        # Re-execution: the first attempt is superseded, only the
                        # last valid attempt may be counted by the views.
                        dataset.step_runs.append(
                            _step(instance, global_index, step_key, step_index, "pending", attempt_no=1)
                        )
                    dataset.step_runs.append(
                        _step(instance, global_index, step_key, step_index, step_status)
                    )
                if k % 7 == 0 and n_steps >= 1:
                    # A cancelled step is not a step "that should have been executed".
                    dataset.step_runs.append(
                        _step(instance, global_index, f"s{n_steps + 1}", n_steps + 1, "cancelled")
                    )

    session.add_all(dataset.instances + dataset.step_runs)
    session.commit()
    return dataset


def _step(
    instance: SopInstance,
    global_index: int,
    step_key: str,
    step_no: int,
    status: str,
    *,
    attempt_no: int = 1,
) -> SopStepRun:
    started = instance.started_at if status in ("completed", "skipped") else None
    finished = started + timedelta(minutes=10) if started is not None else None
    return SopStepRun(
        id=_uuid(f"step/{global_index}/{step_key}/{attempt_no}"),
        org_id=instance.org_id,
        site_id=instance.site_id,
        created_at=instance.created_at,
        instance_id=instance.id,
        step_key=step_key,
        step_no=step_no,
        attempt_no=attempt_no,
        status=status,
        assignee_id=_uuid(f"person/{(global_index + step_no) % 17}"),
        started_at=started,
        finished_at=finished,
        due_at=instance.due_at,
        skip_reason_code="not_applicable" if status == "skipped" else None,
        skip_reason_text="Fictional skip reason for the delivery test" if status == "skipped" else None,
    )


# --------------------------------------------------------------------------- #
# Hand-calculated dataset (small numbers, arithmetic in VERIFICATION.md)       #
# --------------------------------------------------------------------------- #
def seed_hand_calc(session: Session) -> Dataset:
    """Two venues, one template, six instances over three ISO weeks."""

    dataset = Dataset()
    template = SopTemplate(
        id=_uuid("template/hand-calc"),
        org_id=ORG_ID,
        site_id=SITE_A,
        created_at=_in_week(0, 8),
        code="hand-calc-template",
        name="Hand calculated template",
        status="active",
    )
    version = SopTemplateVersion(
        id=_uuid("version/hand-calc/v1"),
        org_id=ORG_ID,
        site_id=SITE_A,
        created_at=_in_week(0, 8),
        template_id=template.id,
        version_no=1,
        status="published",
    )
    dataset.templates.append(template)
    dataset.versions.append(version)
    session.add_all([template, version])
    session.flush()

    def instance(tag: str, site_id: uuid.UUID, week_index: int, status: str) -> SopInstance:
        created_at = _in_week(week_index, 10)
        started_at = (
            created_at + timedelta(hours=1) if status in ("completed", "in_progress") else None
        )
        finished_at = started_at + timedelta(minutes=45) if status == "completed" else None
        row = SopInstance(
            id=_uuid(f"hand-calc/{tag}"),
            org_id=ORG_ID,
            site_id=site_id,
            created_at=created_at,
            template_id=template.id,
            version_no=1,
            owner_role="account_manager",
            status=status,
            due_at=created_at + timedelta(days=7),
            started_at=started_at,
            finished_at=finished_at,
        )
        dataset.instances.append(row)
        return row

    def steps(instance_row: SopInstance, tag_index: int, statuses: list[str]) -> None:
        for step_index, step_status in enumerate(statuses, start=1):
            dataset.step_runs.append(
                _step(instance_row, tag_index, f"s{step_index}", step_index, step_status)
            )

    a1 = instance("A1", SITE_A, 0, "completed")
    steps(a1, 501, ["completed", "completed", "completed", "skipped"])

    a2 = instance("A2", SITE_A, 0, "in_progress")
    steps(a2, 502, ["completed", "skipped", "pending"])

    a3 = instance("A3", SITE_A, 1, "cancelled")
    steps(a3, 503, ["completed", "completed"])  # must be excluded from the cohort

    a4 = instance("A4", SITE_A, 1, "in_progress")
    steps(a4, 504, [])  # zero-step instance: skip-rate denominator 0

    a5 = instance("A5", SITE_A, 2, "completed")
    steps(a5, 505, ["completed"])

    b1 = instance("B1", SITE_B, 0, "completed")
    steps(b1, 506, ["skipped", "skipped"])

    for row in dataset.instances:
        row.created_by = _uuid("person/42")
    session.add_all(dataset.instances + dataset.step_runs)
    session.commit()
    return dataset


# --------------------------------------------------------------------------- #
# Fact view boundary cases                                                     #
# --------------------------------------------------------------------------- #
def seed_fact_rule_cases(session: Session) -> Dataset:
    """Every rule of v_sop_instance_fact gets an explicit instance."""

    dataset = Dataset()
    template = SopTemplate(
        id=_uuid("template/fact-rules"),
        org_id=ORG_ID,
        site_id=SITE_A,
        created_at=_in_week(0, 8),
        code="fact-rules",
        name="Fact view rule cases",
        status="active",
    )
    version = SopTemplateVersion(
        id=_uuid("version/fact-rules/v1"),
        org_id=ORG_ID,
        site_id=SITE_A,
        created_at=_in_week(0, 8),
        template_id=template.id,
        version_no=1,
        status="published",
    )
    dataset.templates.append(template)
    dataset.versions.append(version)
    session.add_all([template, version])
    session.flush()

    past = datetime(2020, 1, 1, 9, 0, tzinfo=UTC)

    def instance(
        tag: str,
        *,
        status: str,
        created_at: datetime = past,
        due_at: datetime | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        deleted_at: datetime | None = None,
        site_id: uuid.UUID = SITE_A,
    ) -> SopInstance:
        row = SopInstance(
            id=_uuid(f"rules/{tag}"),
            org_id=ORG_ID,
            site_id=site_id,
            created_at=created_at,
            deleted_at=deleted_at,
            template_id=template.id,
            version_no=1,
            owner_role="account_manager",
            status=status,
            due_at=due_at,
            started_at=started_at,
            finished_at=finished_at,
        )
        dataset.instances.append(row)
        return row

    late = instance(
        "late-finish",
        status="completed",
        due_at=datetime(2020, 1, 1, 10, 0, tzinfo=UTC),
        started_at=past,
        finished_at=datetime(2020, 1, 1, 10, 30, tzinfo=UTC),
    )
    open_overdue = instance(
        "open-overdue",
        status="in_progress",
        due_at=datetime(2020, 1, 2, 9, 0, tzinfo=UTC),
        started_at=past,
    )
    future = instance("future-due", status="in_progress", due_at=datetime(2099, 1, 1, tzinfo=UTC))
    paused = instance(
        "paused",
        status="paused",
        due_at=datetime(2020, 1, 1, 9, 0, tzinfo=UTC),
        started_at=past,
    )
    instance("cancelled", status="cancelled", due_at=past)
    instance(
        "soft-deleted",
        status="completed",
        due_at=past,
        started_at=past,
        finished_at=past,
        deleted_at=datetime(2020, 2, 1, tzinfo=UTC),
    )
    redo = instance("redo-and-cancelled-step", status="in_progress", started_at=past)
    no_steps = instance("no-steps", status="in_progress")

    for row in dataset.instances:
        row.created_by = _uuid("person/7")
    session.add_all(dataset.instances)
    session.flush()

    # step_key "s1": attempt 1 was abandoned (pending), attempt 2 completed.
    dataset.step_runs.append(_step(redo, 900, "s1", 1, "pending", attempt_no=1))
    dataset.step_runs.append(_step(redo, 900, "s1", 1, "completed", attempt_no=2))
    # step_key "s2": cancelled, therefore not part of step_total.
    dataset.step_runs.append(_step(redo, 901, "s2", 2, "cancelled"))

    session.add_all(dataset.step_runs)
    session.commit()
    return dataset
