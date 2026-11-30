"""Enum-literal sets mirrored by the CHECK constraints of the stub schema.

They are plain tuples on purpose: the values are the wire contract shared with
the SOP engine (S3-SOP), the views only care about ``completed`` / ``skipped`` /
``cancelled`` / ``paused``, and a future engine migration can switch them to a
real PostgreSQL enum without touching the statistics SQL.
"""

from __future__ import annotations

INSTANCE_STATUS_PENDING = "pending"
INSTANCE_STATUS_IN_PROGRESS = "in_progress"
INSTANCE_STATUS_PAUSED = "paused"
INSTANCE_STATUS_COMPLETED = "completed"
INSTANCE_STATUS_CANCELLED = "cancelled"

INSTANCE_STATUSES = (
    INSTANCE_STATUS_PENDING,
    INSTANCE_STATUS_IN_PROGRESS,
    INSTANCE_STATUS_PAUSED,
    INSTANCE_STATUS_COMPLETED,
    INSTANCE_STATUS_CANCELLED,
)

STEP_STATUS_PENDING = "pending"
STEP_STATUS_IN_PROGRESS = "in_progress"
STEP_STATUS_COMPLETED = "completed"
STEP_STATUS_SKIPPED = "skipped"
STEP_STATUS_CANCELLED = "cancelled"

STEP_STATUSES = (
    STEP_STATUS_PENDING,
    STEP_STATUS_IN_PROGRESS,
    STEP_STATUS_COMPLETED,
    STEP_STATUS_SKIPPED,
    STEP_STATUS_CANCELLED,
)

# Statuses that are part of the retrospective population (cancelled excluded).
COUNTED_INSTANCE_STATUSES = tuple(s for s in INSTANCE_STATUSES if s != INSTANCE_STATUS_CANCELLED)
