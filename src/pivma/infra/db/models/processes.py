"""Modelos de processos, formulários, anexos e decisões."""

from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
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

from pivma.infra.db.base import (
    AuditMixin,
    status_check,
    table_registry,
    utc_now,
)

if TYPE_CHECKING:
    from pivma.infra.db.models.audit import AuditEvent
    from pivma.infra.db.models.catalog import (
        FormField,
        FormTemplate,
        ProcessTemplateVersion,
    )
    from pivma.infra.db.models.governance import Assignment
    from pivma.infra.db.models.workflow import (
        ActivityInstance,
        ActivityRun,
        Phase,
    )


@table_registry.mapped_as_dataclass
class ProcessInstance(AuditMixin):
    __tablename__ = 'process_instances'
    # Spec 030: o processo guarda só o ciclo de vida; a posição no fluxo
    # vem das fases e atividades.
    __table_args__ = (
        CheckConstraint(
            "status IN ('OPEN', 'CLOSED', 'CANCELLED', 'ARCHIVED')",
            name='ck_process_instances_status',
        ),
    )

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    template_version_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_template_versions.id')
    )
    code: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default='OPEN')
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    closure_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Spec 041: gravado só na criação do processo.
    collection_template_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('collection_templates.id'),
        nullable=True,
        default=None,
        index=True,
    )

    template_version: Mapped[ProcessTemplateVersion] = relationship(
        back_populates='instances', init=False
    )
    phases: Mapped[list[Phase]] = relationship(
        back_populates='process_instance', init=False
    )
    activities: Mapped[list[ActivityInstance]] = relationship(
        back_populates='process_instance', init=False
    )
    assignments: Mapped[list[Assignment]] = relationship(
        back_populates='process_instance', init=False
    )
    artifacts: Mapped[list[Artifact]] = relationship(
        back_populates='process_instance', init=False
    )
    decisions: Mapped[list[Decision]] = relationship(
        back_populates='process_instance', init=False
    )
    audit_events: Mapped[list[AuditEvent]] = relationship(
        back_populates='process_instance', init=False
    )


@table_registry.mapped_as_dataclass
class ProcessCodeSequence(AuditMixin):
    """Último número do código da submissão em cada ano (Spec 043)."""

    __tablename__ = 'process_code_sequences'

    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer)


@table_registry.mapped_as_dataclass
class FormInstance(AuditMixin):
    __tablename__ = 'form_instances'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    form_template_id: Mapped[UUID] = mapped_column(
        ForeignKey('form_templates.id')
    )
    activity_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_runs.id')
    )
    is_submitted: Mapped[bool] = mapped_column(Boolean, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    form_template: Mapped[FormTemplate] = relationship(
        back_populates='instances', init=False
    )
    activity_run: Mapped[ActivityRun] = relationship(
        back_populates='form_instances', init=False
    )
    values: Mapped[list[FormValue]] = relationship(
        back_populates='form_instance', init=False
    )
    reviews: Mapped[list[FieldReview]] = relationship(
        back_populates='form_instance', init=False
    )


@table_registry.mapped_as_dataclass
class FormValue(AuditMixin):
    __tablename__ = 'form_values'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    form_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('form_instances.id')
    )
    form_field_id: Mapped[UUID] = mapped_column(ForeignKey('form_fields.id'))
    text_value: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    numeric_value: Mapped[float | None] = mapped_column(
        Numeric, nullable=True, default=None
    )
    boolean_value: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=None
    )
    date_value: Mapped[date | None] = mapped_column(
        Date, nullable=True, default=None
    )
    json_value: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    file_attachment_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('artifacts.id'), nullable=True, default=None
    )

    form_instance: Mapped[FormInstance] = relationship(
        back_populates='values', init=False
    )
    form_field: Mapped[FormField] = relationship(init=False)

    __table_args__ = (
        Index(
            'uq_form_values_active',
            'form_instance_id',
            'form_field_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class FieldReview(AuditMixin):
    __tablename__ = 'field_reviews'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    form_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('form_instances.id')
    )
    form_field_id: Mapped[UUID] = mapped_column(ForeignKey('form_fields.id'))
    activity_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_runs.id')
    )
    status: Mapped[str] = mapped_column(String(32))
    reviewed_by: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    comments: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default_factory=utc_now,
    )

    form_instance: Mapped[FormInstance] = relationship(
        back_populates='reviews', init=False
    )
    form_field: Mapped[FormField] = relationship(init=False)

    __table_args__ = (
        status_check(
            'field_reviews',
            'CONFORME',
            'NAO_CONFORME',
            'OBSERVACAO',
            'NAO_APLICAVEL',
        ),
        Index(
            'uq_field_reviews_active',
            'form_instance_id',
            'form_field_id',
            'activity_run_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class Artifact(AuditMixin):
    __tablename__ = 'artifacts'
    __table_args__ = (
        status_check(
            'artifacts', 'DRAFT', 'SUBMITTED', 'COMPLETED', 'SUPERSEDED'
        ),
    )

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
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=None
    )
    file_size: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True, default=None
    )
    mime_type: Mapped[str | None] = mapped_column(
        String(128), nullable=True, default=None
    )
    checksum_sha256: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    metadata_payload: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(String(32), default='SUBMITTED')

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='artifacts', init=False
    )
    activity_run: Mapped[ActivityRun] = relationship(
        back_populates='artifacts', init=False
    )


@table_registry.mapped_as_dataclass
class Decision(AuditMixin):
    __tablename__ = 'decisions'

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
    decision_type: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(32))
    justification: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default_factory=utc_now,
    )
    # `[{activity_key, reason}]` na reprovação da homologação (Spec 042, R5).
    rejected_points: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='decisions', init=False
    )
    activity_run: Mapped[ActivityRun] = relationship(
        back_populates='decisions', init=False
    )
