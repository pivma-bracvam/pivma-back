"""Modelos de avaliação ad hoc, consolidação e deliberação."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    column,
    false,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from pivma.infra.db.base import AuditMixin, table_registry

# ---------------------------------------------------------------------------
# Spec 056 — Avaliação independente do Comitê ad hoc
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class AdhocOpinion(AuditMixin):
    """Parecer de um especialista numa execução de `adhoc_evaluation`.

    Nasce `DRAFT` no primeiro salvamento ou anexo e passa a `SUBMITTED` no
    envio, que não muda depois (Spec 056, R6). Quem enviou é o
    `evaluator_user_id`; `updated_by` registra o envio.
    """

    __tablename__ = 'adhoc_opinions'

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
    evaluator_user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    evaluator_number: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(String(16), default='DRAFT')
    classification: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    justification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    pdf_artifact_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('artifacts.id'), nullable=True, default=None
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            'evaluator_number >= 1', name='ck_adhoc_opinions_evaluator_number'
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')",
            name='ck_adhoc_opinions_status',
        ),
        CheckConstraint(
            'classification IS NULL OR classification IN '
            "('favorable', 'unfavorable', 'needs_adjustments')",
            name='ck_adhoc_opinions_classification',
        ),
        CheckConstraint(
            'justification IS NULL OR char_length(justification) <= 20000',
            name='ck_adhoc_opinions_justification_length',
        ),
        CheckConstraint(
            "status <> 'SUBMITTED' OR (classification IS NOT NULL AND "
            'justification IS NOT NULL AND submitted_at IS NOT NULL)',
            name='ck_adhoc_opinions_submitted_complete',
        ),
        Index(
            'uq_adhoc_opinions_run_evaluator_active',
            'activity_run_id',
            'evaluator_user_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_adhoc_opinions_run_number_active',
            'activity_run_id',
            'evaluator_number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class TechnicalConsolidation(AuditMixin):
    """Síntese do Grupo Gestor numa execução de `technical_consolidation`.

    Nasce `DRAFT` no primeiro salvamento e passa a `SUBMITTED` no envio,
    que não muda depois (Spec 057).
    """

    __tablename__ = 'technical_consolidations'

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
    status: Mapped[str] = mapped_column(String(16), default='DRAFT')
    divergences: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    limitations: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    complementary_requests: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED')",
            name='ck_technical_consolidations_status',
        ),
        CheckConstraint(
            "status <> 'SUBMITTED' OR (divergences IS NOT NULL AND "
            'limitations IS NOT NULL AND submitted_at IS NOT NULL)',
            name='ck_technical_consolidations_submitted_complete',
        ),
        Index(
            'uq_technical_consolidations_run_active',
            'activity_run_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class ClarificationRequest(AuditMixin):
    """Pedido de esclarecimento do Grupo Gestor a um participante.

    Quem pediu é o `created_by`; a execução é a da consolidação. Aponta
    para a conta, e não para a designação, para não disputar a trava de
    `assignments` com o catálogo institucional (Spec 057, research R9).
    """

    __tablename__ = 'clarification_requests'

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
    recipient_user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    message: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    answered_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            '(answer IS NULL) = (answered_at IS NULL)',
            name='ck_clarification_requests_answer_complete',
        ),
        Index(
            'ix_clarification_requests_process_created',
            'process_instance_id',
            'created_at',
        ),
    )


@table_registry.mapped_as_dataclass
class FinalDeliberation(AuditMixin):
    """Deliberação que encerra o processo, uma por processo (Spec 057).

    O veredito fica só aqui: o processo encerra como `CLOSED`.
    """

    __tablename__ = 'final_deliberations'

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
    verdict: Mapped[str] = mapped_column(String(32))
    justification: Mapped[str] = mapped_column(Text)
    recommendations: Mapped[str] = mapped_column(Text)
    report_artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey('artifacts.id')
    )
    decided_by: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    decided_at: Mapped[datetime]
    is_public: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )

    __table_args__ = (
        CheckConstraint(
            "verdict IN ('validated', 'validated_with_restrictions', "
            "'not_validated')",
            name='ck_final_deliberations_verdict',
        ),
        Index(
            'uq_final_deliberations_process_active',
            'process_instance_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )
