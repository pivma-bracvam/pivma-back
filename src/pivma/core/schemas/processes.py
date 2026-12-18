"""Schemas de processos, formulários e tarefas."""

from datetime import datetime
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
    CollectionTemplateRef,
    FieldReviewSummary,
    LaboratoryRef,
    ListEnvelope,
    ListPage,
    NoFilters,
    ParticipantRole,
    PhaseRef,
    ProcessLifecycle,
    ProcessRef,
    TemplateRef,
    UserRef,
    Verdict,
    obsolete,
)


class CreateProcessRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    template_key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=3, max_length=255)
    initial_notes: str | None = None
    collection_template_id: UUID | None = Field(
        default=None,
        description=(
            'Template de coleta do processo; exige '
            'collection_templates.manage (Spec 041)'
        ),
    )


SubmissionState = Literal['draft', 'submitted']


class ProcessInstanceDetail(BaseModel):
    id: UUID
    code: str
    title: str
    status: ProcessLifecycle
    template: TemplateRef = Field(description='Template e versão do processo')
    started_at: datetime | None = None
    closed_at: datetime | None = None
    closure_reason: str | None = None
    verdict: Verdict | None = Field(
        default=None, description='Resultado; nulo sem deliberação final'
    )
    collection_template_id: UUID | None = Field(
        default=None, description='Template de coleta vinculado'
    )
    available_actions: list[Literal['DELETE', 'ARCHIVE']] = Field(
        default_factory=list
    )
    model_config = ConfigDict(from_attributes=True)


class ProcessLifecycleResponse(BaseModel):
    id: UUID
    status: ProcessLifecycle | None = None
    available_actions: list[Literal['DELETE', 'ARCHIVE']] = Field(
        default_factory=list
    )


class AttachmentMetadata(BaseModel):
    artifact_id: UUID
    filename: str
    size: int
    mime_type: str | None = None
    extension: str
    checksum_sha256: str
    uploaded_at: datetime
    model_config = ConfigDict(from_attributes=True)


class AttachmentUploadResponse(BaseModel):
    field_key: str
    attachment: AttachmentMetadata
    replaced_previous: bool = False


class AttachmentRemovedResponse(BaseModel):
    field_key: str
    removed: bool = True


class FormFieldDefinition(BaseModel):
    field_key: str
    label: str
    help_text: str | None = None
    field_type: str
    is_required: bool
    order_index: int
    section: str | None = None
    options: Any | None = None
    validation_rules: dict | None = None
    ai_evaluation_enabled: bool = False
    ai_context_instructions: str | None = None
    ai_validation_rules: dict | None = None
    attachment: AttachmentMetadata | None = None
    model_config = ConfigDict(from_attributes=True)


class FormInstanceResponse(BaseModel):
    form_instance_id: UUID
    template_key: str
    is_submitted: bool
    fields: list[FormFieldDefinition]
    values: dict[str, Any]
    reviews: dict[str, FieldReviewSummary]
    previous_reviews: dict[str, FieldReviewSummary]


class SaveFormValuesRequest(BaseModel):
    values: dict[str, Any]


class SubmitFormRequest(BaseModel):
    values: dict[str, Any]


class ReplaceSubmissionRequest(BaseModel):
    """Payload completo para a submissão ainda em elaboração."""

    model_config = ConfigDict(extra='forbid')

    title: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=3, max_length=255),
    ]
    values: dict[str, Any]


class PatchSubmissionRequest(BaseModel):
    """Payload parcial; valores ausentes permanecem no rascunho."""

    model_config = ConfigDict(extra='forbid')

    title: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=3, max_length=255),
    ] = None
    values: dict[str, Any] | None = None

    @model_validator(mode='after')
    def require_editable_attribute(self):
        if 'title' in self.model_fields_set and self.title is None:
            raise ValueError('title não pode ser nulo.')
        if 'values' in self.model_fields_set and self.values is None:
            raise ValueError('values não pode ser nulo.')
        if self.title is None and (self.values is None or not self.values):
            raise ValueError('Informe title e/ou values para atualizar.')
        return self


class ProcessSubmissionResponse(BaseModel):
    id: UUID
    title: str
    status: ProcessLifecycle
    template_key: str
    version_number: int
    run_number: int
    form_instance_id: UUID
    is_submitted: bool
    values: dict[str, Any]


class ActivityCompletionResponse(BaseModel):
    activity_key: str
    run_number: int
    status: str
    artifact_id: UUID | None = None
    pre_evaluation: dict[str, Any] | None = None


TaskStatus = Literal['READY', 'COMPLETED', 'CANCELLED']
# Execução que tem tarefa; a bloqueada não tem (Spec 036, R11).
ActivityRunStatus = Literal[
    'IN_PROGRESS', 'COMPLETED', 'CANCELLED', 'WAIVED', 'SUPERSEDED'
]


class TaskSummary(BaseModel):
    id: UUID
    process: ProcessRef
    # Atividade, execução e fase da tarefa: permitem agrupar por atividade
    # (ex.: kanban da etapa 1) sem uma chamada por tarefa.
    activity_key: str
    activity_run_number: int
    phase: PhaseRef
    title: str
    assigned_role: str | None = None
    status: TaskStatus
    due_date: datetime | None = None
    can_act: bool = Field(
        description=(
            'O usuário pode agir nesta tarefa: tem concessão de editar a '
            'atividade e não tem conflito de interesse vigente no processo'
        )
    )
    laboratory: LaboratoryRef | None = Field(
        default=None,
        description=(
            'Laboratório da execução; nulo em atividade de execução única'
        ),
    )
    activity_run_status: ActivityRunStatus = Field(
        description='Status da execução da tarefa'
    )
    model_config = ConfigDict(from_attributes=True)


class TaskFiltersApplied(BaseModel):
    status: list[TaskStatus] = Field(
        description='Status pedidos; vazio = todos'
    )
    activity_key: list[str] = Field(
        description='Atividades pedidas; vazio = todas'
    )
    phase_order: int | None = Field(description='Ordem da fase')
    process_id: UUID | None = Field(description='Processo')
    role: str | None = Field(description='Cargo da tarefa')
    actionable: bool = Field(
        description='Só tarefas em que o usuário pode agir'
    )
    current_run: bool = Field(
        description='Só a rodada vigente de cada atividade (padrão)'
    )
    overdue: bool = Field(description='Só tarefas abertas com prazo vencido')


class TaskFacets(BaseModel):
    activity_key: dict[str, int] = Field(
        description='Quantidade de tarefas por atividade'
    )
    status: dict[str, int] = Field(
        description='Quantidade de tarefas por status'
    )


class TaskListSummary(BaseModel):
    ai_pre_evaluation_in_progress: int = Field(
        description='Processos visíveis com pré-avaliação por IA em andamento'
    )


class TaskListResponse(
    ListEnvelope[TaskSummary, TaskFiltersApplied, TaskFacets, TaskListSummary]
):
    """Lista de tarefas no padrão de listagem (Spec 032)."""


class TaskDetail(BaseModel):
    id: UUID
    process_id: UUID = obsolete('process.id')
    process: ProcessRef = Field(description='Processo da tarefa')
    phase: PhaseRef = Field(description='Etapa da atividade da tarefa')
    activity_key: str
    activity_run_number: int
    title: str
    status: str
    is_blocked: bool
    blocked_reason: str | None = None
    due_date: datetime | None = None
    laboratory: LaboratoryRef | None = Field(
        default=None,
        description=(
            'Laboratório da execução; nulo em atividade de execução única'
        ),
    )
    activity_run_status: ActivityRunStatus = Field(
        description='Status da execução da tarefa'
    )


class TimelineEvent(BaseModel):
    id: UUID
    event_type: str
    user_id: UUID | None = obsolete('user.id', default=None)
    user: UserRef | None = Field(
        default=None,
        description=(
            'Autor do evento; nulo sem autor ou quando o usuário não pode '
            'identificá-lo'
        ),
    )
    activity_run_id: UUID | None = None
    occurred_at: datetime
    context_data: dict | None = None
    model_config = ConfigDict(from_attributes=True)


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class ProcessListFilters(BaseModel):
    status: ProcessLifecycle | None = Field(
        description='Status do processo; nulo = todos, menos os arquivados'
    )
    mine: bool = Field(
        description='Só processos em que o usuário é o proponente'
    )
    role: ParticipantRole | None = Field(
        description='Só processos em que o usuário tem este cargo efetivo'
    )
    submission_state: SubmissionState | None = Field(
        description=(
            'Estado da submissão: `draft` nunca foi enviada; `submitted` '
            'foi enviada ao menos uma vez. Nulo = todos'
        )
    )
    verdict: Verdict | None = Field(
        description='Resultado da deliberação final; nulo = todos'
    )


# ==========================================
# ANDAMENTO DO PROCESSO (Spec 048)
# ==========================================
# Só os campos do contrato: nada de substância, código cego, formulário,
# recebimento ou resultado (FR-007). `extra='forbid'` em todos.

PhaseStatus = Literal['NOT_STARTED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED']
ActivityStatus = Literal['BLOCKED', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED']


class ProgressPhase(BaseModel):
    key: str = Field(description='Chave da fase no template')
    name: str = Field(description='Nome da fase')
    order: int = Field(description='Ordem da fase no processo')
    model_config = ConfigDict(extra='forbid')


class ViewerRole(BaseModel):
    role_key: ParticipantRole
    laboratory: LaboratoryRef | None = Field(
        description='Laboratório da designação; nulo fora dos cargos de lab'
    )
    assigned_at: datetime = Field(description='Data da designação')
    model_config = ConfigDict(extra='forbid')


class ProcessListItem(ProcessInstanceDetail):
    current_phase: ProgressPhase | None = Field(
        description=(
            'Fase de maior ordem com atividade em andamento; nula sem '
            'atividade em andamento ou fora de `OPEN`'
        )
    )
    open_activity_count: int = Field(
        ge=0,
        description=(
            'Execuções em andamento que o usuário vê; zero fora de `OPEN`'
        ),
    )
    my_roles: list[ViewerRole] = Field(
        description='Designações efetivas do usuário no processo'
    )


class ProgressPerson(BaseModel):
    user: UserRef = Field(description='Pessoa no cargo, sem e-mail')
    laboratory: LaboratoryRef | None = Field(
        description='Laboratório da designação; nulo fora dos cargos de lab'
    )
    model_config = ConfigDict(extra='forbid')


class ProgressRole(BaseModel):
    role_key: ParticipantRole
    occupied: bool = Field(
        description=(
            'Se alguém ocupa o cargo, mesmo que o usuário não veja quem'
        )
    )
    people: list[ProgressPerson] = Field(
        description='Quem ocupa o cargo e o usuário pode ver'
    )
    model_config = ConfigDict(extra='forbid')


class ProgressRun(BaseModel):
    started_at: datetime = Field(description='Início da execução aberta')
    laboratory: LaboratoryRef | None = Field(
        description='Laboratório da execução; nulo em atividade única'
    )
    model_config = ConfigDict(extra='forbid')


class ProgressActivity(BaseModel):
    key: str = Field(description='Chave da atividade')
    name: str = Field(description='Nome da atividade')
    status: ActivityStatus = Field(description='Situação da atividade')
    conditional: bool = Field(
        description=(
            'Só abre se algo acontecer (retorno da submissão, problema no '
            'recebimento); `BLOCKED` aqui não é uma etapa certa'
        )
    )
    open_runs: list[ProgressRun] = Field(
        description=(
            'Execuções em andamento que o usuário vê; vazia fora de `OPEN`'
        )
    )
    model_config = ConfigDict(extra='forbid')


class ProgressPhaseStatus(ProgressPhase):
    status: PhaseStatus = Field(description='Situação da fase')
    activities: list[ProgressActivity] = Field(
        description='Atividades da fase, na ordem do template'
    )


class ProcessProgress(BaseModel):
    process_id: UUID
    my_roles: list[ViewerRole] = Field(
        description='Designações efetivas do usuário no processo'
    )
    current_phase: ProgressPhase | None = Field(
        description='Mesma regra de `ProcessListItem.current_phase`'
    )
    phases: list[ProgressPhaseStatus] = Field(
        description='Todas as fases do processo, em ordem, com as atividades'
    )
    roles: list[ProgressRole] = Field(
        description=(
            'Os cargos que o usuário pode ver, na ordem do catálogo, '
            'inclusive os vazios'
        )
    )
    model_config = ConfigDict(extra='forbid')


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class ProcessListResponse(ListPage[ProcessListItem, ProcessListFilters]):
    """Processos visíveis ao usuário."""


class TimelineListResponse(ListPage[TimelineEvent, NoFilters]):
    """Eventos da linha do tempo visíveis ao usuário, em ordem cronológica."""


# ==========================================
# FECHAMENTO DA BANCADA (Spec 055)
# ==========================================


class ProcessCollectionTemplateUpdate(BaseModel):
    collection_template_id: UUID = Field(
        description='Template de coleta que o processo passa a usar'
    )
    model_config = ConfigDict(extra='forbid')


class ProcessCollectionTemplatePublic(BaseModel):
    process_id: UUID
    collection_template: CollectionTemplateRef
    previous_collection_template: CollectionTemplateRef | None = Field(
        description='Template vinculado antes; nulo no primeiro vínculo'
    )
