"""Schemas de participantes, convites e homologação da estrutura."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from pivma.core.schemas.common import (
    LaboratoryRef,
    ListPage,
    NoFilters,
    ParticipantRole,
    ProcessRef,
    UserRef,
    audit_ref,
    obsolete_audit,
    plain_email,
)

# ==========================================
# PROCESS PARTICIPANT & CONFLICT SCHEMAS
# ==========================================

LABORATORY_ROLE_KEYS = frozenset({
    'lead_laboratory',
    'participating_laboratory',
})

ParticipantJustification = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]


class ParticipantAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_default=True)

    user_id: UUID
    role_key: ParticipantRole
    laboratory_id: UUID | None = None

    @field_validator('laboratory_id')
    @classmethod
    def validate_laboratory_requirement(cls, value, info):
        role = info.data.get('role_key')
        if role is None:
            return value
        if role in LABORATORY_ROLE_KEYS and value is None:
            raise ValueError(
                'Informe o laboratório para cargos de laboratório.'
            )
        if role not in LABORATORY_ROLE_KEYS and value is not None:
            raise ValueError('Este cargo não aceita laboratório.')
        return value


class ParticipantAssignmentPublic(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: UUID
    process: ProcessRef = Field(description='Processo da designação')
    user: UserRef = Field(description='Pessoa designada')
    role_key: str
    laboratory: LaboratoryRef | None = Field(
        description=(
            'Laboratório da designação; nulo fora dos cargos de laboratório'
        )
    )
    assigned_by: UUID = obsolete_audit('assigned_by')
    assigned_by_user: UserRef | None = Field(
        description='Quem designou; nulo se a pessoa não existir mais'
    )
    assigned_at: datetime
    revoked_at: datetime | None
    active: bool
    effective: bool
    has_conflict: bool | None
    latest_declared_at: datetime | None


class ConflictDeclarationCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    has_conflict: bool
    justification: ParticipantJustification


class ConflictDeclarationPublic(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: UUID
    assignment_id: UUID
    has_conflict: bool
    justification: str
    declared_at: datetime


class ParticipantHistoryItem(BaseModel):
    model_config = ConfigDict(extra='forbid')

    assignment: ParticipantAssignmentPublic
    declarations: list[ConflictDeclarationPublic]


# ==========================================
# ROLE ASSIGNMENT INVITES (Spec 028)
# ==========================================

InviteChannel = Literal['link', 'email']


class InviteCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_default=True)

    email: Annotated[str, Field(json_schema_extra={'format': 'email'})]
    role_key: ParticipantRole
    laboratory_id: UUID | None = None
    channel: InviteChannel = 'link'

    @field_validator('email', mode='before')
    @classmethod
    def validate_email_preserving_case(cls, value):
        return plain_email(value)

    @field_validator('laboratory_id')
    @classmethod
    def validate_laboratory_requirement(cls, value, info):
        role = info.data.get('role_key')
        if role is None:
            return value
        if role in LABORATORY_ROLE_KEYS and value is None:
            raise ValueError(
                'Informe o laboratório para cargos de laboratório.'
            )
        if role not in LABORATORY_ROLE_KEYS and value is not None:
            raise ValueError('Este cargo não aceita laboratório.')
        return value


class InviteDeliveryPublic(BaseModel):
    """Situação do envio automático do convite (Spec 036, FR-017)."""

    model_config = ConfigDict(extra='forbid')

    status: Literal['PENDING', 'SENT', 'FAILED', 'CANCELLED']
    attempts: int
    last_attempt_at: datetime | None
    sent_at: datetime | None
    error_code: str | None


class InvitePublic(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: UUID
    process: ProcessRef = Field(description='Processo do convite')
    role_key: str
    laboratory: LaboratoryRef | None = Field(
        description=(
            'Laboratório do convite; nulo fora dos cargos de laboratório'
        )
    )
    email: str
    channel: str
    status: Literal['PENDING', 'ACCEPTED', 'REVOKED']
    expired: bool
    expires_at: datetime
    created_by: UUID = obsolete_audit('created_by')
    created_by_user: UserRef | None = audit_ref('convidou')
    created_at: datetime
    accepted_at: datetime | None
    accepted_by: UUID | None = obsolete_audit('accepted_by')
    accepted_by_user: UserRef | None = audit_ref('aceitou')
    revoked_at: datetime | None
    revoked_by: UUID | None = obsolete_audit('revoked_by')
    revoked_by_user: UserRef | None = audit_ref('revogou')
    delivery: InviteDeliveryPublic | None = Field(
        default=None,
        description=(
            'Situação do envio mais recente do convite (Spec 036); nulo no '
            'canal `link`'
        ),
    )


class InviteCreatedResponse(InvitePublic):
    token: str


class InvitePreview(BaseModel):
    model_config = ConfigDict(extra='forbid')

    role_key: str
    process_code: str
    process_title: str
    masked_email: str
    expires_at: datetime
    expired: bool


class InviteAcceptResponse(BaseModel):
    model_config = ConfigDict(extra='forbid')

    invite: InvitePublic
    assignment_id: UUID
    process_id: UUID
    role_key: str


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class ParticipantListResponse(
    ListPage[ParticipantAssignmentPublic, NoFilters]
):
    """Designações ativas do processo visíveis ao usuário."""


class ParticipantHistoryListResponse(
    ListPage[ParticipantHistoryItem, NoFilters]
):
    """Histórico de designações e declarações de conflito."""


class InviteListResponse(ListPage[InvitePublic, NoFilters]):
    """Convites do processo que o usuário pode gerir."""


class ParticipantCandidateListResponse(ListPage[UserRef, NoFilters]):
    """Pessoas elegíveis para assumir um cargo no processo."""


# ==========================================
# HOMOLOGAÇÃO DA ESTRUTURA (Spec 042)
# ==========================================

StructurePendingCode = Literal[
    'activity_not_completed',
    'role_without_designation',
    'laboratory_without_codes',
    'codes_without_laboratory',
    'collection_template_missing',
    'results_rows_over_limit',
]
StructureOutcome = Literal['APPROVED', 'REJECTED']
DecisionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3)
]


class StructurePending(BaseModel):
    code: StructurePendingCode
    message: str
    laboratory: LaboratoryRef | None = Field(
        description='Laboratório da pendência, quando houver'
    )


class StructureDesignation(BaseModel):
    assignment_id: UUID
    user: UserRef
    laboratory: LaboratoryRef | None
    is_effective: bool = Field(description='A designação vale hoje (Spec 035)')


class StructureSamples(BaseModel):
    """Só contagens: nada do cegamento (FR-006)."""

    substance_count: int
    laboratory_count: int = Field(
        description='Laboratórios com código cego ativo'
    )
    code_count: int = Field(description='Códigos cegos ativos')


class StructurePoint(BaseModel):
    activity_key: str
    name: str
    activity_type: str
    status: str
    run_number: int | None = Field(description='Execução mais recente')
    designations: list[StructureDesignation] | None = Field(
        description='Designações ativas do cargo; só em `role_assignment`'
    )
    samples: StructureSamples | None = Field(
        description='Contagens das amostras; só em `sample_definition`'
    )
    pending: list[StructurePending]


class RejectedPoint(BaseModel):
    model_config = ConfigDict(extra='forbid')

    activity_key: str
    reason: DecisionText = Field(description='Motivo da reprovação')


class StructureDecisionPublic(BaseModel):
    id: UUID
    run_number: int = Field(description='Execução da homologação decidida')
    outcome: StructureOutcome
    justification: str
    rejected_points: list[RejectedPoint] | None
    decided_by: UserRef
    decided_at: datetime


class StructureApprovalPanel(BaseModel):
    status: str = Field(description='Status da homologação')
    run_number: int | None = Field(
        description='Execução mais recente; nula antes da primeira abertura'
    )
    blocked_reason: str | None
    points: list[StructurePoint]
    decisions: list[StructureDecisionPublic] = Field(
        description='Da mais recente para a mais antiga'
    )


class StructureDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    outcome: StructureOutcome
    justification: DecisionText
    rejected_points: list[RejectedPoint] | None = Field(
        default=None,
        description='Pontos reprovados; obrigatório só na reprovação',
    )

    @model_validator(mode='after')
    def check_rejected_points(self):
        if self.outcome == 'APPROVED':
            if self.rejected_points is not None:
                raise ValueError('A aprovação não leva pontos reprovados.')
            return self
        if not self.rejected_points:
            raise ValueError('Informe ao menos um ponto reprovado.')
        keys = [point.activity_key for point in self.rejected_points]
        if len(keys) != len(set(keys)):
            raise ValueError('Ponto reprovado repetido.')
        return self


class ReopenedPoint(BaseModel):
    activity_key: str
    run_number: int = Field(description='Execução nova do ponto')


class RoleAssignmentCompletionResponse(BaseModel):
    activity_key: str
    run_number: int = Field(description='Execução concluída')
    status: str = Field(description='Status da atribuição de cargo')


class StructureDecisionResponse(BaseModel):
    decision_id: UUID
    outcome: StructureOutcome
    status: str = Field(description='Status da homologação após a decisão')
    reopened: list[ReopenedPoint]
