"""Modelos do fluxo: fases, atividades, dependências, execuções e tarefas."""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    column,
    false,
    func,
)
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
    from pivma.infra.db.models.processes import (
        Artifact,
        Decision,
        FormInstance,
        ProcessInstance,
    )


@table_registry.mapped_as_dataclass
class Phase(AuditMixin):
    __tablename__ = 'phases'
    __table_args__ = (
        status_check(
            'phases', 'NOT_STARTED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED'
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
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    order_index: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default='NOT_STARTED')

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='phases', init=False
    )
    activities: Mapped[list[ActivityInstance]] = relationship(
        back_populates='phase', init=False
    )


@table_registry.mapped_as_dataclass
class ActivityInstance(AuditMixin):
    __tablename__ = 'activity_instances'
    __table_args__ = (
        status_check(
            'activity_instances',
            'BLOCKED',
            'IN_PROGRESS',
            'COMPLETED',
            'CANCELLED',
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
    phase_id: Mapped[UUID] = mapped_column(ForeignKey('phases.id'))
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    order_index: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default='BLOCKED')
    blocked_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    activity_type: Mapped[str] = mapped_column(String(32), default='form')
    # Execução por laboratório (Spec 036): copiadas do template na
    # instanciação. `process` = uma execução no processo inteiro.
    execution_scope: Mapped[str] = mapped_column(
        String(32), server_default='process', default='process'
    )
    is_custody: Mapped[bool] = mapped_column(
        Boolean, server_default=false(), default=False
    )

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='activities', init=False
    )
    phase: Mapped[Phase] = relationship(
        back_populates='activities', init=False
    )
    runs: Mapped[list[ActivityRun]] = relationship(
        back_populates='activity_instance', init=False
    )
    dependencies: Mapped[list[ActivityDependency]] = relationship(
        foreign_keys='[ActivityDependency.dependent_activity_id]',
        back_populates='dependent_activity',
        init=False,
    )


@table_registry.mapped_as_dataclass
class ActivityDependency(AuditMixin):
    __tablename__ = 'activity_dependencies'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    dependent_activity_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_instances.id')
    )
    required_activity_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('activity_instances.id'), nullable=True, default=None
    )
    required_status: Mapped[str] = mapped_column(
        String(32), default='COMPLETED'
    )
    condition_type: Mapped[str] = mapped_column(
        String(32), default='ACTIVITY_COMPLETED'
    )

    dependent_activity: Mapped[ActivityInstance] = relationship(
        foreign_keys=[dependent_activity_id],
        back_populates='dependencies',
        init=False,
    )
    required_activity: Mapped[ActivityInstance | None] = relationship(
        foreign_keys=[required_activity_id], init=False
    )


@table_registry.mapped_as_dataclass
class ActivityRun(AuditMixin):
    __tablename__ = 'activity_runs'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    activity_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_instances.id')
    )
    run_number: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(32), default='IN_PROGRESS')
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default_factory=utc_now,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    execution_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Laboratório da execução em atividade por laboratório (Spec 036); a
    # numeração (`run_number`) conta por laboratório dentro da atividade.
    laboratory_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('laboratories.id'), nullable=True, default=None
    )

    activity_instance: Mapped[ActivityInstance] = relationship(
        back_populates='runs', init=False
    )
    tasks: Mapped[list[Task]] = relationship(
        back_populates='activity_run', init=False
    )
    form_instances: Mapped[list[FormInstance]] = relationship(
        back_populates='activity_run', init=False
    )
    artifacts: Mapped[list[Artifact]] = relationship(
        back_populates='activity_run', init=False
    )
    decisions: Mapped[list[Decision]] = relationship(
        back_populates='activity_run', init=False
    )

    __table_args__ = (
        status_check(
            'activity_runs',
            'BLOCKED',
            'IN_PROGRESS',
            'COMPLETED',
            'CANCELLED',
            'WAIVED',
            'SUPERSEDED',
        ),
        Index(
            'uq_activity_runs_number_active',
            'activity_instance_id',
            'laboratory_id',
            'run_number',
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class Task(AuditMixin):
    __tablename__ = 'tasks'
    __table_args__ = (
        status_check('tasks', 'READY', 'COMPLETED', 'CANCELLED'),
    )

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    activity_run_id: Mapped[UUID] = mapped_column(
        ForeignKey('activity_runs.id')
    )
    title: Mapped[str] = mapped_column(String(255))
    assigned_role: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    assigned_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(String(32), default='READY')
    due_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )

    activity_run: Mapped[ActivityRun] = relationship(
        back_populates='tasks', init=False
    )
