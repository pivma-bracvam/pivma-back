"""Modelos do catálogo: instituições, templates e avaliações por IA."""

from datetime import date, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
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

if TYPE_CHECKING:
    from pivma.infra.db.models.processes import FormInstance, ProcessInstance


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
    status: Mapped[str] = mapped_column(String(16), default='DRAFT')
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
        status_check('evaluation_versions', 'DRAFT', 'PUBLISHED'),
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
                column('deleted_at').is_(None) & (column('status') == 'DRAFT')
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
