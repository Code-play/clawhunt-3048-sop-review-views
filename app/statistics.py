"""Read-only access layer used by the retrospective dashboard / query API.

The objects delivered by this ticket are read-only by construction: this module
only issues SELECT statements and one call to the refresh function. Write access
to ``sop_instance`` / ``sop_step_run`` belongs to the SOP engine (S3-SOP), never
to the reporting side.

Integration points are documented in README.md; in short:

* dashboard / S6-SOPR-006 read-only query API -> ``fetch_weekly_completion`` and
  ``fetch_instance_fact``;
* daily 02:00 scheduler -> ``refresh_sop_review_views()`` via ``refresh_views``.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

FACT_COLUMNS = (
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
)

WEEKLY_COLUMNS = (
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
)

_FACT_SQL = text(f"SELECT {', '.join(FACT_COLUMNS)} FROM v_sop_instance_fact")
_WEEKLY_SQL = text(
    f"SELECT {', '.join(WEEKLY_COLUMNS)} FROM mv_sop_completion_weekly "
    "ORDER BY iso_year, iso_week, org_id, site_id, template_id, version_no"
)


def fetch_instance_fact(
    session: Session,
    *,
    org_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
    template_id: uuid.UUID | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return fact rows, optionally filtered by the dashboard dimensions."""

    clauses: list[str] = []
    params: dict[str, Any] = {}
    for name, value in (("org_id", org_id), ("site_id", site_id), ("template_id", template_id)):
        if value is not None:
            clauses.append(f"{name} = CAST(:{name} AS uuid)")
            params[name] = str(value)
    sql = str(_FACT_SQL)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY org_id, site_id, template_id, version_no, instance_id"
    if limit is not None:
        sql += " LIMIT :limit"
        params["limit"] = int(limit)
    return [dict(row) for row in session.execute(text(sql), params).mappings().all()]


def fetch_weekly_completion(
    session: Session,
    *,
    iso_year: int | None = None,
    iso_week: int | None = None,
) -> list[dict[str, Any]]:
    """Return the weekly coefficient, optionally restricted to one ISO week."""

    sql = str(_WEEKLY_SQL)
    params: dict[str, Any] = {}
    clauses: list[str] = []
    if iso_year is not None:
        clauses.append("iso_year = :iso_year")
        params["iso_year"] = int(iso_year)
    if iso_week is not None:
        clauses.append("iso_week = :iso_week")
        params["iso_week"] = int(iso_week)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    return [dict(row) for row in session.execute(text(sql), params).mappings().all()]


def refresh_views(session: Session) -> str:
    """Run the scheduled refresh and return the completion timestamp (ISO 8601)."""

    finished_at = session.execute(text("SELECT refresh_sop_review_views()")).scalar_one()
    return finished_at.isoformat()
