"""SQLAlchemy models of the S3-SOP stub subset read by the statistical views.

These models mirror migration ``0001_stub_sop_engine`` exactly. They exist so the
tests (and any future work on this ticket) can seed fictitious data through the
ORM instead of hand-written INSERTs; the production SOP engine keeps owning its
own models once S3-SOP lands.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AuditedMixin, Base

INSTANCE_STATUS_SQL = "status IN ('pending', 'in_progress', 'paused', 'completed', 'cancelled')"
STEP_STATUS_SQL = "status IN ('pending', 'in_progress', 'completed', 'skipped', 'cancelled')"


class SopTemplate(Base, AuditedMixin):
    __tablename__ = "sop_template"
    __table_args__ = (
        UniqueConstraint("org_id", "site_id", "code", name="uq_sop_template_org_site_code"),
    )

    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="active")


class SopTemplateVersion(Base, AuditedMixin):
    __tablename__ = "sop_template_version"
    __table_args__ = (
        UniqueConstraint("template_id", "version_no", name="uq_sop_template_version_template_version"),
        CheckConstraint("version_no >= 1", name="ck_sop_template_version_no_positive"),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sop_template.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="published")


class SopInstance(Base, AuditedMixin):
    __tablename__ = "sop_instance"
    __table_args__ = (
        CheckConstraint(INSTANCE_STATUS_SQL, name="ck_sop_instance_status"),
        CheckConstraint(
            "finished_at IS NULL OR started_at IS NULL OR finished_at >= started_at",
            name="ck_sop_instance_timeline",
        ),
    )

    template_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sop_template.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    owner_role: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SopStepRun(Base, AuditedMixin):
    __tablename__ = "sop_step_run"
    __table_args__ = (
        UniqueConstraint("instance_id", "step_key", "attempt_no", name="uq_sop_step_run_attempt"),
        CheckConstraint(STEP_STATUS_SQL, name="ck_sop_step_run_status"),
        CheckConstraint("attempt_no >= 1", name="ck_sop_step_run_attempt_positive"),
    )

    instance_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sop_instance.id"), nullable=False
    )
    step_key: Mapped[str] = mapped_column(String(64), nullable=False)
    step_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    skip_reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    skip_reason_text: Mapped[str | None] = mapped_column(Text, nullable=True)
