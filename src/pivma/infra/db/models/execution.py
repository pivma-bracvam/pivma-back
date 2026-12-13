"""Modelos de dispensa de laboratório e resultados."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    column,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from pivma.infra.db.base import AuditMixin, table_registry


@table_registry.mapped_as_dataclass
class LaboratoryWaiver(AuditMixin):
    """Dispensa de um laboratório congelado numa fase (Spec 036).

    Irreversível (FR-020a): no máximo uma ativa por fase e laboratório.
    """

    __tablename__ = 'laboratory_waivers'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    phase_id: Mapped[UUID] = mapped_column(ForeignKey('phases.id'))
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    reason: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        Index(
            'uq_laboratory_waivers_phase_lab_active',
            'phase_id',
            'laboratory_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


# ---------------------------------------------------------------------------
# Spec 055 — Fechamento da bancada (resultados e destinação das amostras)
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class LaboratoryResultSubmission(AuditMixin):
    """Envio de resultados de um laboratório numa execução (Spec 055, R9).

    Um por execução de ``results_upload``. Nasce ``DRAFT`` no primeiro
    upload e passa a ``SUBMITTED`` na confirmação, que não muda depois.
    """

    __tablename__ = 'laboratory_result_submissions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    activity_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_runs.id')
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    artifact_id: Mapped[UUID] = mapped_column(ForeignKey('artifacts.id'))
    file_format: Mapped[str] = mapped_column(String(8))
    row_count: Mapped[int] = mapped_column(Integer)
    error_count: Mapped[int] = mapped_column(Integer)
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default='DRAFT')
    submitted_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    submitted_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            "file_format IN ('csv', 'xlsx')",
            name='ck_result_submissions_file_format',
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')",
            name='ck_result_submissions_status',
        ),
        Index(
            'uq_result_submissions_run_active',
            'activity_run_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'ix_result_submissions_process_lab_status',
            'process_instance_id',
            'laboratory_id',
            'status',
        ),
    )
