"""Stub source tables for the SOP retrospective views (S6-SOPR-002).

The SOP engine and workbench themselves are delivered by the S3-SOP tickets
(S3-SOP-001 templates, S3-SOP-002 instances / step runs). Those tickets are the
integration point of this delivery, so this migration creates the *stub* subset
of their schema that the statistical views read: exactly the columns the metric
dictionary (S6-SOPR-001) names, plus the platform-wide audit columns
(id, org_id, site_id, created_at, created_by, updated_at, deleted_at).

On a database where S3-SOP already owns these tables, do not run this migration:
`alembic stamp 0001_stub_sop_engine` and then `alembic upgrade head`, so only the
views migration is applied. See README "Integration points".

Revision ID: 0001_stub_sop_engine
Revises:
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_stub_sop_engine"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INSTANCE_STATUSES = ("pending", "in_progress", "paused", "completed", "cancelled")
STEP_STATUSES = ("pending", "in_progress", "completed", "skipped", "cancelled")

STUB_NOTE = (
    "STUB for the S3-SOP schema: only the columns the S6-SOPR-002 statistical "
    "views read. Replace by the real SOP engine migration in an integrated database."
)


def _common_columns() -> list[sa.Column]:
    return [
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "sop_template",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        *_common_columns(),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default=sa.text("'active'")),
        sa.PrimaryKeyConstraint("id", name="pk_sop_template"),
        sa.UniqueConstraint("org_id", "site_id", "code", name="uq_sop_template_org_site_code"),
        comment=STUB_NOTE,
    )

    op.create_table(
        "sop_template_version",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        *_common_columns(),
        sa.Column("template_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default=sa.text("'published'")),
        sa.PrimaryKeyConstraint("id", name="pk_sop_template_version"),
        sa.ForeignKeyConstraint(["template_id"], ["sop_template.id"], name="fk_sop_template_version_template"),
        sa.UniqueConstraint("template_id", "version_no", name="uq_sop_template_version_template_version"),
        sa.CheckConstraint("version_no >= 1", name="ck_sop_template_version_no_positive"),
        comment=STUB_NOTE,
    )

    op.create_table(
        "sop_instance",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        *_common_columns(),
        sa.Column("template_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("owner_role", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_sop_instance"),
        sa.ForeignKeyConstraint(["template_id"], ["sop_template.id"], name="fk_sop_instance_template"),
        sa.CheckConstraint(
            "status IN ('pending', 'in_progress', 'paused', 'completed', 'cancelled')",
            name="ck_sop_instance_status",
        ),
        sa.CheckConstraint(
            "finished_at IS NULL OR started_at IS NULL OR finished_at >= started_at",
            name="ck_sop_instance_timeline",
        ),
        comment=STUB_NOTE,
    )
    op.create_index(
        "ix_sop_instance_cohort",
        "sop_instance",
        ["org_id", "site_id", "template_id", "version_no", "created_at"],
    )
    op.create_index("ix_sop_instance_status", "sop_instance", ["status"])

    op.create_table(
        "sop_step_run",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False, server_default=sa.text("gen_random_uuid()")),
        *_common_columns(),
        sa.Column("instance_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_key", sa.String(length=64), nullable=False),
        sa.Column("step_no", sa.Integer(), nullable=False),
        sa.Column("attempt_no", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("status", sa.String(length=32), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("assignee_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("skip_reason_code", sa.String(length=64), nullable=True),
        sa.Column("skip_reason_text", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_sop_step_run"),
        sa.ForeignKeyConstraint(["instance_id"], ["sop_instance.id"], name="fk_sop_step_run_instance"),
        sa.UniqueConstraint("instance_id", "step_key", "attempt_no", name="uq_sop_step_run_attempt"),
        sa.CheckConstraint(
            "status IN ('pending', 'in_progress', 'completed', 'skipped', 'cancelled')",
            name="ck_sop_step_run_status",
        ),
        sa.CheckConstraint("attempt_no >= 1", name="ck_sop_step_run_attempt_positive"),
        comment=STUB_NOTE,
    )
    op.create_index("ix_sop_step_run_instance_step", "sop_step_run", ["instance_id", "step_key"])


def downgrade() -> None:
    op.drop_index("ix_sop_step_run_instance_step", table_name="sop_step_run")
    op.drop_table("sop_step_run")
    op.drop_index("ix_sop_instance_status", table_name="sop_instance")
    op.drop_index("ix_sop_instance_cohort", table_name="sop_instance")
    op.drop_table("sop_instance")
    op.drop_table("sop_template_version")
    op.drop_table("sop_template")
