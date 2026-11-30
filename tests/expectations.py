"""Independent hand calculation of the weekly coefficient.

This module deliberately does *not* reuse any SQL: it walks the fictitious rows
produced by ``tests/factory.py`` in plain Python, applies the same definitions
that the metric dictionary states (cohort = non-deleted, non-cancelled
instances; week = ISO week of ``created_at``; steps = latest attempt per step
key, cancelled steps excluded; ratios rounded to 4 decimal places with the
denominator-zero rule), and returns the expected values the database must match.

If the SQL and this module diverge, the test fails; that is the point.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from tests.factory import Dataset

RATE_QUANT = Decimal("0.0001")


def rate(numerator: int, denominator: int) -> Decimal | None:
    if denominator == 0:
        return None
    return (Decimal(numerator) / Decimal(denominator)).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class GroupKey:
    org_id: uuid.UUID
    site_id: uuid.UUID
    template_id: uuid.UUID
    version_no: int
    iso_year: int
    iso_week: int


@dataclass
class ExpectedGroup:
    instance_total: int = 0
    instance_completed: int = 0
    step_total: int = 0
    step_skipped: int = 0

    @property
    def completion_rate(self) -> Decimal | None:
        return rate(self.instance_completed, self.instance_total)

    @property
    def step_skip_rate(self) -> Decimal | None:
        return rate(self.step_skipped, self.step_total)


def _latest_step_statuses(dataset: Dataset) -> dict[tuple[uuid.UUID, str], str]:
    """Keep the last valid attempt per (instance_id, step_key)."""

    latest: dict[tuple[uuid.UUID, str], tuple[int, str]] = {}
    for run in dataset.step_runs:
        if run.deleted_at is not None:
            continue
        key = (run.instance_id, run.step_key)
        previous = latest.get(key)
        if previous is None or run.attempt_no > previous[0]:
            latest[key] = (run.attempt_no, run.status)
    return {key: value[1] for key, value in latest.items()}


def weekly_groups(dataset: Dataset) -> dict[GroupKey, ExpectedGroup]:
    """Full calendar spine: every (org, site, template, version) x ISO week in range.

    The materialized view keeps empty weeks on purpose, so the expectation must
    include them too - a group with no eligible instance has a zero denominator
    and therefore NULL ratios.
    """

    measured: dict[GroupKey, ExpectedGroup] = defaultdict(ExpectedGroup)
    step_statuses = _latest_step_statuses(dataset)

    steps_per_instance: dict[uuid.UUID, list[str]] = defaultdict(list)
    for (instance_id, _step_key), status in step_statuses.items():
        steps_per_instance[instance_id].append(status)

    dimensions: set[tuple[uuid.UUID, uuid.UUID, uuid.UUID, int]] = set()
    week_starts: set[date] = set()
    for instance in dataset.eligible_instances():
        dimensions.add(
            (instance.org_id, instance.site_id, instance.template_id, instance.version_no)
        )
        week_starts.add(_week_start_of(instance.created_at))

        group = measured[
            GroupKey(
                org_id=instance.org_id,
                site_id=instance.site_id,
                template_id=instance.template_id,
                version_no=instance.version_no,
                iso_year=instance.created_at.date().isocalendar().year,
                iso_week=instance.created_at.date().isocalendar().week,
            )
        ]
        group.instance_total += 1
        if instance.status == "completed":
            group.instance_completed += 1
        for status in steps_per_instance.get(instance.id, []):
            if status != "cancelled":
                group.step_total += 1
            if status == "skipped":
                group.step_skipped += 1

    groups: dict[GroupKey, ExpectedGroup] = {}
    if not week_starts:
        return groups
    first, last = min(week_starts), max(week_starts)
    weeks: list[date] = []
    cursor = first
    while cursor <= last:
        weeks.append(cursor)
        cursor += timedelta(days=7)

    for org_id, site_id, template_id, version_no in dimensions:
        for week in weeks:
            iso = week.isocalendar()
            key = GroupKey(org_id, site_id, template_id, version_no, iso.year, iso.week)
            groups[key] = measured.get(key, ExpectedGroup())
    return groups


def _week_start_of(moment: datetime) -> date:
    """Monday of the ISO week of ``moment`` (same definition as date_trunc('week'))."""

    moment = moment.astimezone(timezone.utc)
    day = moment.date()
    return day - timedelta(days=day.weekday())


def expected_row(group: ExpectedGroup | None) -> dict:
    empty = group is None
    total = 0 if empty else group.instance_total
    completed = 0 if empty else group.instance_completed
    steps = 0 if empty else group.step_total
    skipped = 0 if empty else group.step_skipped
    return {
        "instance_total": total,
        "instance_completed": completed,
        "step_total": steps,
        "step_skipped": skipped,
        "completion_rate": rate(completed, total),
        "step_skip_rate": rate(skipped, steps),
    }
