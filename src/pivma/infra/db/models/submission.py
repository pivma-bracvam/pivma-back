"""Modelos de pré-avaliação por IA e revisão direta."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    column,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from pivma.infra.db.base import AuditMixin, status_check, table_registry

# ---------------------------------------------------------------------------
# Spec 013 — Avaliação Configurável por IA na Submissão e Triagem
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class EvaluationRun(AuditMixin):
    """Execução de pré-avaliação para uma submissão (imutável pós-fim)."""

    __tablename__ = 'evaluation_runs'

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
    form_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('form_instances.id')
    )
    correlation_id: Mapped[UUID] = mapped_column(default_factory=uuid4)
    status: Mapped[str] = mapped_column(String(16), default='IN_PROGRESS')
    consolidated_result: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    provider_name: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    models_used: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    real_cost: Mapped[float] = mapped_column(Float, default=0.0)
    started_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), default_factory=datetime.utcnow
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    error_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Snapshot imutável do conteúdo que alimentou a IA nesta execução
    # (Spec 014). Lista de {field_key, label, value}. NULL em execuções
    # anteriores à migração e em execuções que falharam.
    evaluated_content_snapshot: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )

    items: Mapped[list['EvaluationRunItem']] = relationship(
        back_populates='run', init=False
    )

    __table_args__ = (
        status_check(
            'evaluation_runs',
            'IN_PROGRESS',
            'COMPLETED',
            'FAILED',
            'CANCELLED',
        ),
        Index(
            'ix_evaluation_runs_process_time',
            'process_instance_id',
            column('started_at').desc(),
        ),
        Index('ix_evaluation_runs_status', 'status'),
    )


@table_registry.mapped_as_dataclass
class EvaluationRunItem(AuditMixin):
    """Resultado por critério dentro de uma execução (snapshot)."""

    __tablename__ = 'evaluation_run_items'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    run_id: Mapped[UUID] = mapped_column(ForeignKey('evaluation_runs.id'))
    criterion_statement: Mapped[str] = mapped_column(Text)
    check_type: Mapped[str] = mapped_column(String(32))
    polarity: Mapped[str] = mapped_column(String(16))
    severity: Mapped[str] = mapped_column(String(16))
    conclusion: Mapped[str] = mapped_column(String(16))
    is_alert: Mapped[bool] = mapped_column(Boolean, default=False)
    criterion_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('evaluation_criteria.id'), nullable=True, default=None
    )
    evaluation_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('evaluation_versions.id'), nullable=True, default=None
    )
    evidence_excerpt: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    evidence_location: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    justification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    recommendation: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    inference_confidence: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    evidence_completeness: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    model_layer: Mapped[str] = mapped_column(String(16), default='fast')

    run: Mapped[EvaluationRun] = relationship(
        back_populates='items', init=False
    )
    feedback: Mapped[list['ReviewerFeedback']] = relationship(
        back_populates='run_item', init=False
    )

    __table_args__ = (
        Index('ix_evaluation_run_items_run', 'run_id'),
        Index('ix_evaluation_run_items_criterion', 'criterion_id'),
    )


@table_registry.mapped_as_dataclass
class DirectReviewRequest(AuditMixin):
    """Proponente ignora a IA e pede intervenção direta do BraCVAM."""

    __tablename__ = 'direct_review_requests'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    evaluation_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('evaluation_runs.id')
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    requested_by: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    justification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_direct_review_requests_run_active',
            'evaluation_run_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class ReviewerFeedback(AuditMixin):
    """Concordância/discordância do triador por critério (append-only)."""

    __tablename__ = 'reviewer_feedback'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    run_item_id: Mapped[UUID] = mapped_column(
        ForeignKey('evaluation_run_items.id')
    )
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    verdict: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    run_item: Mapped[EvaluationRunItem] = relationship(
        back_populates='feedback', init=False
    )

    __table_args__ = (
        Index(
            'uq_reviewer_feedback_item_reviewer_active',
            'run_item_id',
            'reviewer_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )
