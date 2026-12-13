"""Schemas do catálogo: instituições, templates e avaliações por IA."""

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from pivma.core.schemas.common import (
    CatalogAuditRefs,
    ConsolidatedResult,
    InstitutionRef,
    LaboratoryRef,
    ListPage,
    NoFilters,
    UserRef,
    audit_ref,
    obsolete,
    obsolete_audit,
)

# ==========================================
# INSTITUTIONAL AFFILIATION SCHEMAS
# ==========================================


InstitutionalName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]


class InstitutionCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: InstitutionalName


class InstitutionUpdate(InstitutionCreate):
    pass


class InstitutionPublic(InstitutionRef):
    created_by: UUID | None = obsolete_audit('created_by')
    created_at: datetime
    updated_by: UUID | None = obsolete_audit('updated_by')
    updated_at: datetime | None
    deleted_by: UUID | None = obsolete_audit('deleted_by')
    deleted_at: datetime | None


class InstitutionDetail(InstitutionPublic, CatalogAuditRefs):
    """Instituição numa resposta de um objeto só (Spec 053)."""


class LaboratoryCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    institution_id: UUID
    name: InstitutionalName


class LaboratoryUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: InstitutionalName


class LaboratoryPublic(BaseModel):
    id: UUID
    name: str
    active: bool
    institution: InstitutionRef = Field(
        description='Instituição do laboratório'
    )
    created_by: UUID | None = obsolete_audit('created_by')
    created_at: datetime
    updated_by: UUID | None = obsolete_audit('updated_by')
    updated_at: datetime | None
    deleted_by: UUID | None = obsolete_audit('deleted_by')
    deleted_at: datetime | None


class LaboratoryDetail(LaboratoryPublic, CatalogAuditRefs):
    """Laboratório numa resposta de um objeto só (Spec 053)."""


class AffiliationCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    institution_id: UUID
    laboratory_id: UUID | None = None


class AffiliationPublic(BaseModel):
    id: UUID
    user: UserRef = Field(description='Pessoa afiliada')
    institution: InstitutionRef
    laboratory: LaboratoryRef | None
    active: bool
    created_by: UUID | None = obsolete_audit('created_by')
    created_at: datetime
    updated_by: UUID | None = obsolete_audit('updated_by')
    updated_at: datetime | None
    deleted_by: UUID | None = obsolete_audit('deleted_by')
    deleted_at: datetime | None
    model_config = ConfigDict(extra='forbid')


class AffiliationDetail(AffiliationPublic, CatalogAuditRefs):
    """Vínculo numa resposta de um objeto só (Spec 053)."""


class SelfAffiliationPublic(BaseModel):
    id: UUID
    institution: InstitutionRef
    laboratory: LaboratoryRef | None
    model_config = ConfigDict(extra='forbid')


class InstitutionalChangePublic(BaseModel):
    id: UUID
    action: str
    target_type: str
    target_id: UUID
    actor_user_id: UUID | None = obsolete('actor.id')
    actor: UserRef | None = Field(
        description='Quem fez a alteração; nulo nas feitas pelo sistema'
    )
    occurred_at: datetime
    model_config = ConfigDict(extra='forbid')


# ==========================================
# TEMPLATES DE COLETA (Spec 041)
# ==========================================

CatalogText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]
ColumnType = Literal['text', 'integer', 'decimal', 'date', 'select']
ColumnKey = Annotated[
    str, StringConstraints(pattern=r'^[a-z][a-z0-9_]{0,63}$')
]
# Maior valor da coluna `Integer` do PostgreSQL.
MAX_INTEGER = 2_147_483_647
Minimum = Annotated[int, Field(ge=1, le=MAX_INTEGER)]
ColumnPosition = Annotated[int, Field(ge=1, le=MAX_INTEGER)]


class CollectionTemplateCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: CatalogText
    description: str | None = None
    min_experiments: Minimum = Field(description='Mínimo de experimentos')
    min_replicates: Minimum = Field(description='Mínimo de réplicas')


class CollectionTemplateColumnCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    key: ColumnKey = Field(description='Chave técnica, usada no cabeçalho')
    label: CatalogText
    type: ColumnType
    required: bool = False
    options: list[CatalogText] | None = Field(
        default=None, description='Opções, só no tipo select'
    )
    position: ColumnPosition | None = Field(
        default=None,
        description='Posição; sem ela, a coluna vai para o fim',
    )


def _reject_nulls(model: BaseModel, nullable: frozenset[str]) -> None:
    """No `PATCH`, `null` explícito só limpa os campos de `nullable`."""
    if any(
        getattr(model, field) is None
        for field in model.model_fields_set - nullable
    ):
        raise ValueError('Campos de atualização não podem ser nulos.')


class CollectionTemplateUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: CatalogText | None = None
    description: str | None = None
    min_experiments: Minimum | None = None
    min_replicates: Minimum | None = None

    @model_validator(mode='after')
    def reject_nulls(self):
        _reject_nulls(self, frozenset({'description'}))
        return self


class CollectionTemplateColumnUpdate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    key: ColumnKey | None = None
    label: CatalogText | None = None
    type: ColumnType | None = None
    required: bool | None = None
    options: list[CatalogText] | None = Field(
        default=None, description='`null` remove as opções'
    )
    position: ColumnPosition | None = None

    @model_validator(mode='after')
    def reject_nulls(self):
        _reject_nulls(self, frozenset({'options'}))
        return self


class CollectionTemplateColumnPublic(BaseModel):
    id: UUID
    key: str
    label: str
    type: ColumnType
    required: bool
    options: list[str] | None
    position: int


class CollectionTemplateSummary(BaseModel):
    id: UUID
    name: str
    description: str | None
    min_experiments: int
    min_replicates: int
    locked: bool = Field(
        description=(
            'Estrutura travada: um processo vinculado já começou a Etapa 3'
        )
    )
    created_by: UUID | None = obsolete_audit('created_by')
    created_at: datetime
    updated_by: UUID | None = obsolete_audit('updated_by')
    updated_at: datetime | None


class CollectionTemplatePublic(CollectionTemplateSummary):
    columns: list[CollectionTemplateColumnPublic] = Field(
        description='Colunas ativas, por posição'
    )
    created_by_user: UserRef | None = audit_ref('criou')
    updated_by_user: UserRef | None = audit_ref('alterou')


# ==========================================
# PROCESS, FORM & TRIAGE SCHEMAS
# ==========================================


class ProcessTemplateSummary(BaseModel):
    id: UUID
    key: str
    name: str
    description: str | None = None
    is_active: bool
    model_config = ConfigDict(from_attributes=True)


class ProcessTemplateDetail(BaseModel):
    id: UUID
    key: str
    name: str
    version_number: int
    definition: dict
    model_config = ConfigDict(from_attributes=True)


class FormFieldUpdateDefinition(BaseModel):
    field_key: str
    label: str
    help_text: str | None = None
    field_type: str = 'text'
    is_required: bool = False
    order_index: int = 0
    section: str | None = 'Geral'
    options: Any | None = None
    validation_rules: dict[str, Any] | None = None
    ai_evaluation_enabled: bool = False
    ai_context_instructions: str | None = None
    ai_validation_rules: dict[str, Any] | None = None
    model_config = ConfigDict(extra='ignore')


class UpdateFormTemplateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    fields: list[FormFieldUpdateDefinition]


class FormTemplateDetailResponse(BaseModel):
    id: UUID
    key: str
    name: str
    version: int
    description: str | None = None
    fields: list[FormFieldUpdateDefinition]
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Spec 013 — Avaliação Configurável por IA
# ---------------------------------------------------------------------------

EvaluationMode = Literal['simple', 'advanced']
CheckType = Literal[
    'presence',
    'conformity',
    'quality',
    'comparison',
    'cross_field_consistency',
]
CriterionPolarity = Literal['positive', 'negative', 'consistency']
CriterionSeverity = Literal['info', 'low', 'medium', 'high', 'critical']
CriterionOnMissing = Literal['non_compliant', 'indeterminate']
AssignmentTargetType = Literal[
    'field', 'field_set', 'document', 'form', 'process'
]
ItemConclusion = Literal[
    'compliant', 'non_compliant', 'partial', 'indeterminate'
]

EvaluationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=255)
]
Statement = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=2000),
]


class CriterionInput(BaseModel):
    id: UUID | None = None
    order_index: int = Field(0, ge=0)
    statement: Statement
    check_type: CheckType
    polarity: CriterionPolarity = 'positive'
    required_evidence: str | None = None
    severity: CriterionSeverity = 'medium'
    on_missing_info: CriterionOnMissing = 'indeterminate'
    recommendation_hint: str | None = None


class CriterionPublic(BaseModel):
    id: UUID
    order_index: int
    statement: str
    check_type: str
    polarity: str
    required_evidence: str | None = None
    severity: str
    on_missing_info: str
    recommendation_hint: str | None = None
    model_config = ConfigDict(from_attributes=True)


class CreateEvaluationRequest(BaseModel):
    name: EvaluationName
    description: str | None = None
    mode: EvaluationMode = 'simple'
    objective: Statement


class EvaluationVersionSummary(BaseModel):
    version_number: int
    status: str
    criteria_count: int = 0
    test_run_count: int = 0
    published_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class EvaluationVersionResponse(BaseModel):
    version_number: int
    status: str
    objective: str
    references: list[dict[str, Any]] = Field(default_factory=list)
    test_run_count: int
    published_at: datetime | None = None
    criteria: list[CriterionPublic] = Field(default_factory=list)


class EvaluationDefinitionResponse(BaseModel):
    id: UUID
    name: str
    slug: str
    mode: str
    description: str | None = None
    versions: list[EvaluationVersionSummary] = Field(default_factory=list)


class EvaluationDefinitionSummary(BaseModel):
    id: UUID
    name: str
    slug: str
    mode: str
    latest_version: EvaluationVersionSummary | None = None
    published_versions: int = 0
    assignments_count: int = 0


class PatchEvaluationVersionRequest(BaseModel):
    objective: Statement | None = None
    references: list[UUID] | None = None
    criteria: list[CriterionInput] | None = None


class PublishResponse(BaseModel):
    version_number: int
    status: str
    published_at: datetime | None = None
    test_warning: bool


class SuggestCriteriaRequest(BaseModel):
    objective: Statement
    target_type: AssignmentTargetType


class SuggestedCriterionPublic(BaseModel):
    statement: str
    check_type: str
    polarity: str
    suggested_severity: str


class SuggestCriteriaResponse(BaseModel):
    suggestions: list[SuggestedCriterionPublic] = Field(default_factory=list)


class EvaluationTestRequest(BaseModel):
    sample_content: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1)
    ]


class CriterionTestResult(BaseModel):
    criterion_id: UUID | None = None
    statement: str
    check_type: str
    severity: str
    conclusion: str
    is_alert: bool
    evidence_excerpt: str | None = None
    evidence_location: str | None = None
    justification: str | None = None
    recommendation: str | None = None


class EvaluationTestResponse(BaseModel):
    results: list[CriterionTestResult] = Field(default_factory=list)
    consolidated_result: ConsolidatedResult
    real_cost: float


class ReferenceCreateRequest(BaseModel):
    identifier: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    ]
    label: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    ]
    version_label: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
    ]
    reference_date: date | None = None


class ReferencePublic(BaseModel):
    id: UUID
    identifier: str
    label: str
    version_label: str
    reference_date: date | None = None
    model_config = ConfigDict(from_attributes=True)


class ReferenceImpactVersion(BaseModel):
    definition_id: UUID
    version_number: int


class ReferenceImpactResponse(BaseModel):
    evaluation_versions: list[ReferenceImpactVersion] = Field(
        default_factory=list
    )
    runs_count: int = 0


class EvaluationAssignmentInput(BaseModel):
    definition_id: UUID
    pinned_version_id: UUID | None = None
    target_type: AssignmentTargetType
    field_keys: list[str] = Field(default_factory=list)
    enabled: bool = True


class EvaluationAssignmentPublic(BaseModel):
    id: UUID
    definition_id: UUID
    definition_name: str
    pinned_version_id: UUID | None = None
    effective_version_number: int | None = None
    target_type: str
    field_keys: list[str] = Field(default_factory=list)
    enabled: bool


class ReplaceAssignmentsRequest(BaseModel):
    assignments: list[EvaluationAssignmentInput] = Field(default_factory=list)


class AssignmentsResponse(BaseModel):
    template_key: str
    assignments: list[EvaluationAssignmentPublic] = Field(default_factory=list)


class EvaluableFieldPublic(BaseModel):
    field_key: str
    label: str
    assignments: list[dict[str, Any]] = Field(default_factory=list)


class EvaluableFieldsResponse(BaseModel):
    fields: list[EvaluableFieldPublic] = Field(default_factory=list)


class AgreementMetricsResponse(BaseModel):
    overall_agreement_rate: float | None = None
    total_feedback: int = 0
    by_check_type: dict[str, float] = Field(default_factory=dict)
    most_contested_criteria: list[dict[str, Any]] = Field(default_factory=list)
    runs_with_most_disagreements: list[dict[str, Any]] = Field(
        default_factory=list
    )


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class InstitutionListResponse(ListPage[InstitutionPublic, NoFilters]):
    """Instituições."""


class LaboratoryListResponse(ListPage[LaboratoryPublic, NoFilters]):
    """Laboratórios."""


class AffiliationListResponse(ListPage[AffiliationPublic, NoFilters]):
    """Afiliações de um usuário."""


class SelfAffiliationListResponse(ListPage[SelfAffiliationPublic, NoFilters]):
    """Afiliações ativas do usuário logado."""


class CollectionTemplateListResponse(
    ListPage[CollectionTemplateSummary, NoFilters]
):
    """Catálogo de templates de coleta, por nome (Spec 041)."""


class InstitutionalChangeListResponse(
    ListPage[InstitutionalChangePublic, NoFilters]
):
    """Trilha de alterações do catálogo institucional."""


class ProcessTemplateListResponse(ListPage[ProcessTemplateSummary, NoFilters]):
    """Templates de processo ativos."""


class EvaluationListFilters(BaseModel):
    search: str | None = Field(description='Busca pelo nome da avaliação')


class EvaluationListResponse(
    ListPage[EvaluationDefinitionSummary, EvaluationListFilters]
):
    """Biblioteca de avaliações de IA."""


class ReferenceListResponse(ListPage[ReferencePublic, NoFilters]):
    """Referências normativas das avaliações de IA."""
