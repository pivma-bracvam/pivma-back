from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    column,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import (
    Mapped,
    declared_attr,
    mapped_column,
    registry,
    relationship,
)

table_registry = registry()


@dataclass(init=False)
class AuditMixin:
    @declared_attr
    def created_at(cls) -> Mapped[datetime]:
        return mapped_column(init=False, server_default=func.now())

    @declared_attr
    def updated_at(cls) -> Mapped[datetime | None]:
        return mapped_column(init=False, nullable=True, onupdate=func.now())

    @declared_attr
    def deleted_at(cls) -> Mapped[datetime | None]:
        return mapped_column(init=False, nullable=True)

    @declared_attr
    def created_by(cls) -> Mapped[UUID | None]:
        return mapped_column(
            ForeignKey(
                'users.id',
                name=f'fk_{cls.__tablename__}_created_by',
                use_alter=True,
            ),
            nullable=True,
            default=None,
        )

    @declared_attr
    def updated_by(cls) -> Mapped[UUID | None]:
        return mapped_column(
            ForeignKey(
                'users.id',
                name=f'fk_{cls.__tablename__}_updated_by',
                use_alter=True,
            ),
            nullable=True,
            default=None,
        )

    @declared_attr
    def deleted_by(cls) -> Mapped[UUID | None]:
        return mapped_column(
            ForeignKey(
                'users.id',
                name=f'fk_{cls.__tablename__}_deleted_by',
                use_alter=True,
            ),
            nullable=True,
            default=None,
        )

    def set_creation_audit(self, user_id: UUID):
        self.created_at = func.now()
        self.created_by = user_id

    def set_update_audit(self, user_id: UUID):
        self.updated_at = func.now()
        self.updated_by = user_id

    def set_deletion_audit(self, user_id: UUID):
        self.deleted_at = func.now()
        self.deleted_by = user_id


# ==========================================
# RBAC & USER MODELS
# ==========================================


@table_registry.mapped_as_dataclass
class User(AuditMixin):
    __tablename__ = 'users'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )

    username: Mapped[str]
    email: Mapped[str] = mapped_column()
    password_hash: Mapped[str]
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        Index(
            'uq_users_username_ci',
            func.lower(column('username')),
            unique=True,
            postgresql_where=(column('deleted_at').is_(None)),
        ),
        Index(
            'uq_users_email_ci',
            func.lower(column('email')),
            unique=True,
            postgresql_where=(column('deleted_at').is_(None)),
        ),
    )


@table_registry.mapped_as_dataclass
class AccessProfile(AuditMixin):
    __tablename__ = 'access_profiles'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(500))
    system_key: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True, default=None
    )
    permissions: Mapped[list[AccessProfilePermission]] = relationship(
        back_populates='profile', init=False
    )
    assignments: Mapped[list[UserAccessProfile]] = relationship(
        back_populates='profile', init=False
    )

    __table_args__ = (
        Index(
            'uq_access_profiles_name_ci_active',
            func.lower(column('name')),
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class Permission(AuditMixin):
    __tablename__ = 'permissions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    code: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(String(500))
    profiles: Mapped[list[AccessProfilePermission]] = relationship(
        back_populates='permission', init=False
    )


@table_registry.mapped_as_dataclass
class AccessProfilePermission(AuditMixin):
    __tablename__ = 'access_profile_permissions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    profile_id: Mapped[UUID] = mapped_column(ForeignKey('access_profiles.id'))
    permission_id: Mapped[UUID] = mapped_column(ForeignKey('permissions.id'))
    profile: Mapped[AccessProfile] = relationship(
        back_populates='permissions', init=False
    )
    permission: Mapped[Permission] = relationship(
        back_populates='profiles', init=False
    )

    __table_args__ = (
        Index(
            'uq_access_profile_permissions_active',
            'profile_id',
            'permission_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class UserAccessProfile(AuditMixin):
    __tablename__ = 'user_access_profiles'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    profile_id: Mapped[UUID] = mapped_column(ForeignKey('access_profiles.id'))
    profile: Mapped[AccessProfile] = relationship(
        back_populates='assignments', init=False
    )

    __table_args__ = (
        Index(
            'uq_user_access_profiles_active',
            'user_id',
            'profile_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class RbacChange(AuditMixin):
    __tablename__ = 'rbac_changes'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[UUID]

    __table_args__ = (
        Index(
            'ix_rbac_changes_created_at_id_desc',
            column('created_at').desc(),
            column('id').desc(),
        ),
    )


# ==========================================
# INSTITUTIONAL AFFILIATION MODELS
# ==========================================


@table_registry.mapped_as_dataclass
class Institution(AuditMixin):
    __tablename__ = 'institutions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    name: Mapped[str] = mapped_column(String(255))

    __table_args__ = (
        Index(
            'uq_institutions_name_ci_active',
            func.lower(column('name')),
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index('ix_institutions_name_id', func.lower(column('name')), 'id'),
    )


@table_registry.mapped_as_dataclass
class Laboratory(AuditMixin):
    __tablename__ = 'laboratories'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    institution_id: Mapped[UUID] = mapped_column(ForeignKey('institutions.id'))
    name: Mapped[str] = mapped_column(String(255))

    __table_args__ = (
        UniqueConstraint(
            'id', 'institution_id', name='uq_laboratories_id_institution_id'
        ),
        Index(
            'uq_laboratories_institution_name_ci_active',
            'institution_id',
            func.lower(column('name')),
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'ix_laboratories_institution_name_id',
            'institution_id',
            func.lower(column('name')),
            'id',
        ),
    )


@table_registry.mapped_as_dataclass
class UserInstitutionalAffiliation(AuditMixin):
    __tablename__ = 'user_institutional_affiliations'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    institution_id: Mapped[UUID] = mapped_column(ForeignKey('institutions.id'))
    laboratory_id: Mapped[UUID | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ['laboratory_id', 'institution_id'],
            ['laboratories.id', 'laboratories.institution_id'],
            name='fk_affiliations_laboratory_institution',
        ),
        Index(
            'uq_affiliations_active_institution',
            'user_id',
            'institution_id',
            unique=True,
            postgresql_where=(
                column('deleted_at').is_(None)
                & column('laboratory_id').is_(None)
            ),
        ),
        Index(
            'uq_affiliations_active_laboratory',
            'user_id',
            'institution_id',
            'laboratory_id',
            unique=True,
            postgresql_where=(
                column('deleted_at').is_(None)
                & column('laboratory_id').is_not(None)
            ),
        ),
        Index(
            'ix_affiliations_active_scope',
            'user_id',
            'institution_id',
            'laboratory_id',
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class InstitutionalChange(AuditMixin):
    __tablename__ = 'institutional_changes'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    action: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[UUID]

    __table_args__ = (
        Index(
            'ix_institutional_changes_created_at_id_desc',
            column('created_at').desc(),
            column('id').desc(),
        ),
    )


# ==========================================
# PROCESS ENGINE & FORM MODELS
# ==========================================


@table_registry.mapped_as_dataclass
class ProcessTemplate(AuditMixin):
    __tablename__ = 'process_templates'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    key: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Spec 043: ordem em GET /processes/templates, declarada no YAML.
    display_order: Mapped[int | None] = mapped_column(
        Integer, nullable=True, default=None
    )

    versions: Mapped[list[ProcessTemplateVersion]] = relationship(
        back_populates='template', init=False
    )


@table_registry.mapped_as_dataclass
class ProcessTemplateVersion(AuditMixin):
    __tablename__ = 'process_template_versions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    template_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_templates.id')
    )
    version_number: Mapped[int] = mapped_column(Integer)
    definition_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True)

    template: Mapped[ProcessTemplate] = relationship(
        back_populates='versions', init=False
    )
    instances: Mapped[list[ProcessInstance]] = relationship(
        back_populates='template_version', init=False
    )

    __table_args__ = (
        Index(
            'uq_process_template_version_active',
            'template_id',
            'version_number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class FormTemplate(AuditMixin):
    __tablename__ = 'form_templates'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    key: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(255))
    version: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    fields: Mapped[list[FormField]] = relationship(
        back_populates='form_template', init=False
    )
    instances: Mapped[list[FormInstance]] = relationship(
        back_populates='form_template', init=False
    )


@table_registry.mapped_as_dataclass
class FormField(AuditMixin):
    __tablename__ = 'form_fields'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    form_template_id: Mapped[UUID] = mapped_column(
        ForeignKey('form_templates.id')
    )
    field_key: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(255))
    field_type: Mapped[str] = mapped_column(String(32))
    help_text: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    options: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    validation_rules: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    ai_evaluation_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    ai_context_instructions: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    ai_validation_rules: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )

    form_template: Mapped[FormTemplate] = relationship(
        back_populates='fields', init=False
    )

    __table_args__ = (
        Index(
            'uq_form_fields_key_active',
            'form_template_id',
            'field_key',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class CollectionTemplate(AuditMixin):
    """Template de coleta de dados do catálogo global (Spec 041).

    O travamento estrutural não fica gravado: deriva dos processos
    vinculados com a definição das amostras concluída.
    """

    __tablename__ = 'collection_templates'
    __table_args__ = (
        CheckConstraint(
            'min_experiments >= 1',
            name='ck_collection_templates_min_experiments',
        ),
        CheckConstraint(
            'min_replicates >= 1',
            name='ck_collection_templates_min_replicates',
        ),
    )

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    name: Mapped[str] = mapped_column(String(255))
    min_experiments: Mapped[int] = mapped_column(Integer)
    min_replicates: Mapped[int] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )


@table_registry.mapped_as_dataclass
class CollectionTemplateColumn(AuditMixin):
    """Coluna de um template de coleta (Spec 041); a exclusão é lógica."""

    __tablename__ = 'collection_template_columns'
    __table_args__ = (
        CheckConstraint(
            "column_type IN ('text', 'integer', 'decimal', 'date', 'select')",
            name='ck_collection_template_columns_type',
        ),
        CheckConstraint(
            'position >= 1', name='ck_collection_template_columns_position'
        ),
        Index(
            'uq_collection_template_columns_key_active',
            'collection_template_id',
            'key',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_collection_template_columns_position_active',
            'collection_template_id',
            'position',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    collection_template_id: Mapped[UUID] = mapped_column(
        ForeignKey('collection_templates.id')
    )
    label: Mapped[str] = mapped_column(String(255))
    key: Mapped[str] = mapped_column(String(64))
    column_type: Mapped[str] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer)
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    options: Mapped[list[str] | None] = mapped_column(
        JSONB, nullable=True, default=None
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
        nullable=True, default=None
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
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
class Phase(AuditMixin):
    __tablename__ = 'phases'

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
        server_default=func.now(), default_factory=datetime.utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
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
        nullable=True, default=None
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    activity_run: Mapped[ActivityRun] = relationship(
        back_populates='tasks', init=False
    )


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
        nullable=True, default=None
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
        server_default=func.now(), default_factory=datetime.utcnow
    )

    form_instance: Mapped[FormInstance] = relationship(
        back_populates='reviews', init=False
    )
    form_field: Mapped[FormField] = relationship(init=False)

    __table_args__ = (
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
        server_default=func.now(), default_factory=datetime.utcnow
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


@table_registry.mapped_as_dataclass
class Assignment(AuditMixin):
    __tablename__ = 'assignments'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    role_key: Mapped[str] = mapped_column(String(64))
    assigned_by: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    assigned_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), default_factory=datetime.utcnow
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    laboratory_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('laboratories.id'), nullable=True, default=None
    )

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='assignments', init=False
    )

    __table_args__ = (
        Index(
            'uq_assignments_active',
            'process_instance_id',
            'user_id',
            unique=True,
            postgresql_where=(
                column('revoked_at').is_(None) & column('deleted_at').is_(None)
            ),
        ),
    )


@table_registry.mapped_as_dataclass
class ConflictInterestDeclaration(AuditMixin):
    __tablename__ = 'conflict_interest_declarations'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    assignment_id: Mapped[UUID] = mapped_column(ForeignKey('assignments.id'))
    has_conflict: Mapped[bool] = mapped_column(Boolean)
    justification: Mapped[str] = mapped_column(Text)
    declared_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), default_factory=datetime.utcnow
    )

    __table_args__ = (
        Index(
            'ix_conflict_declarations_assignment_time',
            'assignment_id',
            column('declared_at').desc(),
            column('id').desc(),
        ),
    )


@table_registry.mapped_as_dataclass
class RoleAssignmentInvite(AuditMixin):
    """Convite de designação por link (Spec 028).

    Linha única e mutável por identidade (processo + papel + e-mail) — ao
    contrário de `Assignment`, um reenvio atualiza `token_hash`/`expires_at`
    na mesma linha em vez de criar um novo ciclo; a trilha de "quem reenviou
    quando" vive em `AuditEvent`, não em linhas adicionais (research.md R2).
    `status` fica restrito a 'pending'/'accepted'/'revoked' na camada de
    aplicação — sem CHECK de banco, mesmo padrão de `Assignment.role_key`.
    Expirado é estado derivado (`status == 'pending' and expires_at < now`),
    nunca gravado.
    """

    __tablename__ = 'role_assignment_invites'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    role_key: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(320))
    token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column()
    laboratory_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('laboratories.id'), nullable=True, default=None
    )
    channel: Mapped[str] = mapped_column(String(32), default='link')
    status: Mapped[str] = mapped_column(String(16), default='pending')
    accepted_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    accepted_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    revoked_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_role_assignment_invites_pending',
            'process_instance_id',
            'role_key',
            'email',
            unique=True,
            postgresql_where=(
                (column('status') == 'pending')
                & column('deleted_at').is_(None)
            ),
        ),
        Index(
            'uq_role_assignment_invites_token_hash',
            'token_hash',
            unique=True,
        ),
    )


@table_registry.mapped_as_dataclass
class PasswordResetToken(AuditMixin):
    """Token de redefinição de senha (Spec 039).

    Só o hash SHA-256 é persistido. O estado é derivado: válido enquanto
    `used_at`, `deleted_at` (substituído por um pedido mais recente) forem
    nulos e `expires_at` estiver no futuro.
    """

    __tablename__ = 'password_reset_tokens'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column()
    used_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_password_reset_tokens_token_hash', 'token_hash', unique=True
        ),
        Index('ix_password_reset_tokens_user_id', 'user_id'),
    )


@table_registry.mapped_as_dataclass
class AuditEvent(AuditMixin):
    __tablename__ = 'audit_events'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    event_type: Mapped[str] = mapped_column(String(64))
    activity_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('activity_runs.id'), nullable=True, default=None
    )
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    context_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    occurred_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), default_factory=datetime.utcnow
    )

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='audit_events', init=False
    )

    __table_args__ = (
        Index(
            'ix_audit_events_process_time',
            'process_instance_id',
            column('occurred_at').desc(),
        ),
    )


# ---------------------------------------------------------------------------
# Spec 031 — Definição e Preparação das Amostras (estudo cego)
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class StudySubstance(AuditMixin):
    """Substância cadastrada num processo pelo Grupo de Seleção (Spec 031).

    O CAS é único entre as substâncias ativas do processo e pode se repetir
    em outro processo (FR-005). A SDS original vive num `Artifact`.
    """

    __tablename__ = 'study_substances'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    chemical_name: Mapped[str] = mapped_column(String(255))
    cas_number: Mapped[str] = mapped_column(String(12))
    lot: Mapped[str] = mapped_column(String(64))
    safe_handling_instructions: Mapped[str] = mapped_column(Text)
    purity: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )
    solubility: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    sds_artifact_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('artifacts.id'), nullable=True, default=None
    )
    # Spec 040. Gabarito do estudo: só o Grupo de Seleção lê.
    reference_classification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    storage_temperature_regime: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    storage_temperature_min: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    storage_temperature_max: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    vial_nominal_quantity: Mapped[float | None] = mapped_column(
        Float, nullable=True, default=None
    )
    vial_unit: Mapped[str | None] = mapped_column(
        String(16), nullable=True, default=None
    )
    packaging_type: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None
    )
    expiration_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, default=None
    )
    # Frascos de reserva; cada reenvio (Spec 040) debita um.
    reserve_vials_count: Mapped[int] = mapped_column(
        Integer, server_default='0', default=0
    )
    ghs_hazard_pictograms: Mapped[list[str]] = mapped_column(
        ARRAY(String(5)),
        server_default='{}',
        nullable=False,
        default_factory=list,
    )

    __table_args__ = (
        Index(
            'uq_study_substances_process_cas_active',
            'process_instance_id',
            'cas_number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class BlindSampleCode(AuditMixin):
    """Frasco: a combinação substância × laboratório com o código cego.

    O código é opaco e único entre os códigos ativos do processo (FR-011);
    cada laboratório tem um único código ativo por substância (FR-012).
    """

    __tablename__ = 'blind_sample_codes'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    substance_id: Mapped[UUID] = mapped_column(
        ForeignKey('study_substances.id')
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    code: Mapped[str] = mapped_column(String(8))
    # Código que este substitui, quando nasce de um reenvio (Spec 040). Só
    # o Grupo de Seleção vê o vínculo.
    replaces_code_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('blind_sample_codes.id'), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_blind_sample_codes_process_code_active',
            'process_instance_id',
            'code',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_blind_sample_codes_substance_lab_active',
            'substance_id',
            'laboratory_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class SampleReceipt(AuditMixin):
    """Registro de recebimento de um frasco pelo laboratório (Spec 040).

    Um por frasco, sem alteração depois de gravado (FR-022).
    """

    __tablename__ = 'sample_receipts'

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
    blind_sample_code_id: Mapped[UUID] = mapped_column(
        ForeignKey('blind_sample_codes.id')
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    opened_at: Mapped[datetime]
    temperature_celsius: Mapped[float] = mapped_column(Float)
    package_state: Mapped[str] = mapped_column(String(16))
    conforming: Mapped[bool] = mapped_column(Boolean)
    deviations: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, default_factory=list
    )
    notes: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_sample_receipts_code_active',
            'blind_sample_code_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class SampleReceiptNonconformity(AuditMixin):
    """Inconformidade de um registro fora de ordem (Spec 040).

    Decidida só pelo Grupo de Seleção de Amostras: aceitar com ressalva,
    reenviar ou desclassificar.
    """

    __tablename__ = 'sample_receipt_nonconformities'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    receipt_id: Mapped[UUID] = mapped_column(
        ForeignKey('sample_receipts.id'), unique=True
    )
    laboratory_id: Mapped[UUID] = mapped_column(ForeignKey('laboratories.id'))
    status: Mapped[str] = mapped_column(String(16), default='OPEN')
    decision: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    justification: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Orientação visível ao laboratório, ao contrário da justificativa.
    lab_guidance: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    decided_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    replacement_code_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('blind_sample_codes.id'), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'ix_sample_receipt_nonconformities_process_status',
            'process_instance_id',
            'status',
        ),
    )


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


@table_registry.mapped_as_dataclass
class SampleDisposal(AuditMixin):
    """Destinação dos frascos de um laboratório numa execução (Spec 055).

    Um por execução de ``sample_disposal``; não muda depois de gravado.
    Quem aceitou o termo é o ``created_by``.
    """

    __tablename__ = 'sample_disposals'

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
    term_version: Mapped[int] = mapped_column(Integer)
    term_text: Mapped[str] = mapped_column(Text)
    term_accepted_at: Mapped[datetime]
    mtr_artifact_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('artifacts.id'), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_sample_disposals_run_active',
            'activity_run_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class SampleDisposalItem(AuditMixin):
    """Balanço de um frasco recebido na destinação (Spec 055)."""

    __tablename__ = 'sample_disposal_items'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    disposal_id: Mapped[UUID] = mapped_column(
        ForeignKey('sample_disposals.id')
    )
    blind_sample_code_id: Mapped[UUID] = mapped_column(
        ForeignKey('blind_sample_codes.id')
    )
    received_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    consumed_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    disposed_quantity: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    unit: Mapped[str] = mapped_column(String(16))
    method: Mapped[str] = mapped_column(String(32))
    tracking_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            'received_quantity >= 0',
            name='ck_sample_disposal_items_received',
        ),
        CheckConstraint(
            'consumed_quantity >= 0',
            name='ck_sample_disposal_items_consumed',
        ),
        CheckConstraint(
            'disposed_quantity >= 0',
            name='ck_sample_disposal_items_disposed',
        ),
        CheckConstraint(
            'consumed_quantity + disposed_quantity = received_quantity',
            name='ck_sample_disposal_items_balance',
        ),
        CheckConstraint(
            'length(trim(unit)) > 0', name='ck_sample_disposal_items_unit'
        ),
        CheckConstraint(
            "method IN ('certified_disposal', 'autoclaving', "
            "'incineration', 'return')",
            name='ck_sample_disposal_items_method',
        ),
        CheckConstraint(
            "method <> 'return' OR tracking_code IS NOT NULL",
            name='ck_sample_disposal_items_tracking_code',
        ),
        UniqueConstraint(
            'disposal_id',
            'blind_sample_code_id',
            name='uq_sample_disposal_items_code',
        ),
    )


# ---------------------------------------------------------------------------
# Spec 056 — Avaliação independente do Comitê ad hoc
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class BlindLabel(AuditMixin):
    """Rótulo cego de um laboratório ou de uma substância (Spec 056, R3).

    Nasce no primeiro acesso do comitê aos dados da avaliação aberta e não
    muda depois. `subject_id` aponta para `laboratories` ou
    `study_substances`, conforme `subject_type`, por isso fica sem FK.
    """

    __tablename__ = 'blind_labels'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    subject_type: Mapped[str] = mapped_column(String(16))
    subject_id: Mapped[UUID]
    number: Mapped[int] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint(
            "subject_type IN ('laboratory', 'substance')",
            name='ck_blind_labels_subject_type',
        ),
        CheckConstraint('number >= 1', name='ck_blind_labels_number'),
        Index(
            'uq_blind_labels_subject_active',
            'process_instance_id',
            'subject_type',
            'subject_id',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_blind_labels_number_active',
            'process_instance_id',
            'subject_type',
            'number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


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


# ---------------------------------------------------------------------------
# Spec 013 — Avaliação Configurável por IA na Submissão e Triagem
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class EvaluationDefinition(AuditMixin):
    """Item da biblioteca: a intenção regulatória de verificar algo."""

    __tablename__ = 'evaluation_definitions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    name: Mapped[str] = mapped_column(String(255))
    slug: Mapped[str] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    mode: Mapped[str] = mapped_column(String(16), default='simple')

    versions: Mapped[list['EvaluationVersion']] = relationship(
        back_populates='definition', init=False
    )
    assignments: Mapped[list['EvaluationAssignment']] = relationship(
        back_populates='definition', init=False
    )

    __table_args__ = (
        Index(
            'uq_evaluation_definitions_slug_active',
            'slug',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class EvaluationVersion(AuditMixin):
    """Versão publicável e imutável de uma avaliação."""

    __tablename__ = 'evaluation_versions'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    definition_id: Mapped[UUID] = mapped_column(
        ForeignKey('evaluation_definitions.id')
    )
    version_number: Mapped[int] = mapped_column(Integer)
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default='draft')
    references: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    test_run_count: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    published_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )

    definition: Mapped[EvaluationDefinition] = relationship(
        back_populates='versions', init=False
    )
    criteria: Mapped[list['EvaluationCriterion']] = relationship(
        back_populates='version', init=False
    )
    test_runs: Mapped[list['EvaluationTestRun']] = relationship(
        back_populates='version', init=False
    )

    __table_args__ = (
        Index(
            'uq_evaluation_versions_number_active',
            'definition_id',
            'version_number',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
        Index(
            'uq_evaluation_versions_single_draft',
            'definition_id',
            unique=True,
            postgresql_where=(
                column('deleted_at').is_(None) & (column('status') == 'draft')
            ),
        ),
    )


@table_registry.mapped_as_dataclass
class EvaluationCriterion(AuditMixin):
    """Unidade de verificação dentro de uma versão de avaliação."""

    __tablename__ = 'evaluation_criteria'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    version_id: Mapped[UUID] = mapped_column(
        ForeignKey('evaluation_versions.id')
    )
    statement: Mapped[str] = mapped_column(Text)
    check_type: Mapped[str] = mapped_column(String(32))
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    polarity: Mapped[str] = mapped_column(String(16), default='positive')
    required_evidence: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    severity: Mapped[str] = mapped_column(String(16), default='medium')
    on_missing_info: Mapped[str] = mapped_column(
        String(16), default='indeterminate'
    )
    recommendation_hint: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )

    version: Mapped[EvaluationVersion] = relationship(
        back_populates='criteria', init=False
    )

    __table_args__ = (
        Index(
            'ix_evaluation_criteria_version_order',
            'version_id',
            'order_index',
        ),
    )


@table_registry.mapped_as_dataclass
class EvaluationReference(AuditMixin):
    """Entrada versionada do catálogo de referências normativas."""

    __tablename__ = 'evaluation_references'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    identifier: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(255))
    version_label: Mapped[str] = mapped_column(String(64))
    reference_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'uq_evaluation_references_id_version_active',
            'identifier',
            'version_label',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


@table_registry.mapped_as_dataclass
class EvaluationAssignment(AuditMixin):
    """Associação de uma avaliação a um alvo de um formulário."""

    __tablename__ = 'evaluation_assignments'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    form_template_id: Mapped[UUID] = mapped_column(
        ForeignKey('form_templates.id')
    )
    definition_id: Mapped[UUID] = mapped_column(
        ForeignKey('evaluation_definitions.id')
    )
    target_type: Mapped[str] = mapped_column(String(16))
    pinned_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('evaluation_versions.id'), nullable=True, default=None
    )
    field_keys: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    definition: Mapped[EvaluationDefinition] = relationship(
        back_populates='assignments', init=False
    )

    __table_args__ = (
        Index('ix_evaluation_assignments_template', 'form_template_id'),
        Index(
            'uq_evaluation_assignments_active',
            'form_template_id',
            'definition_id',
            'target_type',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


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
    status: Mapped[str] = mapped_column(String(16), default='in_progress')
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


@table_registry.mapped_as_dataclass
class EvaluationTestRun(AuditMixin):
    """Execução do modo de teste sobre um conteúdo de exemplo."""

    __tablename__ = 'evaluation_test_runs'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    version_id: Mapped[UUID] = mapped_column(
        ForeignKey('evaluation_versions.id')
    )
    sample_content: Mapped[str] = mapped_column(Text)
    result_payload: Mapped[Any | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    real_cost: Mapped[float] = mapped_column(Float, default=0.0)

    version: Mapped[EvaluationVersion] = relationship(
        back_populates='test_runs', init=False
    )

    __table_args__ = (
        Index(
            'ix_evaluation_test_runs_version_time',
            'version_id',
            column('created_at').desc(),
        ),
    )


# ---------------------------------------------------------------------------
# Spec 058 — Preferências de notificação
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class NotificationPreference(AuditMixin):
    """Escolha de uma pessoa para uma categoria de aviso.

    A linha ativa é a escolha; sem linha, a categoria está ligada. As
    excluídas são o histórico.
    """

    __tablename__ = 'notification_preferences'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    category: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(Boolean)

    __table_args__ = (
        CheckConstraint(
            "category IN ('tasks', 'progress', 'bench')",
            name='ck_notification_preferences_category',
        ),
        Index(
            'uq_notification_preferences_active',
            'user_id',
            'category',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


# ---------------------------------------------------------------------------
# Spec 036 — Base de notificações
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class Notification(AuditMixin):
    """Um envio de mensagem: registro do pedido e item da fila.

    Gravado na mesma transação da operação de negócio que o pede (FR-002) e
    processado por `pivma.infra.notifications.worker`. O conteúdo fica cifrado
    em `payload_encrypted` e é apagado quando o envio chega a um estado final
    (`sent`, `failed`, `cancelled`), FR-009.
    """

    __tablename__ = 'notifications'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    kind: Mapped[str] = mapped_column(String(64))
    channel: Mapped[str] = mapped_column(String(16))
    recipient: Mapped[str] = mapped_column(String(320))
    next_attempt_at: Mapped[datetime] = mapped_column()
    payload_encrypted: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Ordem dos pedidos do mesmo objeto, calculada na aplicação: em uma
    # transação longa `created_at` (now() do banco) seria igual para todos.
    requested_at: Mapped[datetime] = mapped_column(
        default_factory=datetime.utcnow
    )
    subject_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    subject_id: Mapped[UUID | None] = mapped_column(
        nullable=True, default=None
    )
    process_instance_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('process_instances.id'), nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(String(16), default='pending')
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    error_code: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    error_detail: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=None
    )

    __table_args__ = (
        Index(
            'ix_notifications_pending_due',
            'next_attempt_at',
            postgresql_where=(
                (column('status') == 'pending')
                & column('deleted_at').is_(None)
            ),
        ),
        Index('ix_notifications_subject', 'subject_type', 'subject_id'),
    )


@table_registry.mapped_as_dataclass
class Alert(AuditMixin):
    """Aviso de um acontecimento para um usuário, dentro da plataforma.

    Separado da fila de e-mail (`Notification`): guarda o dono, o destino
    para o front montar a rota e se o dono já leu (Spec 047). Gravado na
    mesma transação da operação de negócio (FR-003).
    """

    __tablename__ = 'alerts'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    kind: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(32))
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    target_id: Mapped[UUID | None] = mapped_column(nullable=True, default=None)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default_factory=dict)
    read_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            "(target_type = 'process') = (target_id IS NULL)",
            name='ck_alerts_target_id_by_type',
        ),
        Index(
            'ix_alerts_user_created',
            'user_id',
            column('created_at').desc(),
        ),
        Index(
            'ix_alerts_user_unread',
            'user_id',
            postgresql_where=column('read_at').is_(None),
        ),
    )
