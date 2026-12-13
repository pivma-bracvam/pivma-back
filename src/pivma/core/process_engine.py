from dataclasses import dataclass
from datetime import date
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.sql import ColumnElement

from pivma.core.access.access_matrix import (
    current_access_matrix,
)
from pivma.core.access.authorization import (
    PROPONENT_ROLE_KEY,
    active_participant_process_scope,
    effective_laboratory_ids,
    global_cargos,
    has_current_conflict,
    has_platform_wide_access,
    has_process_review_access,
    is_active_effective_proponent,
    matrix_grant_clause,
    process_cargos_scope,
    user_cargos,
)
from pivma.core.errors import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
    form_field_errors,
)
from pivma.core.services.notifications import alerts
from pivma.core.services.notifications.preferences import (
    TASKS,
    EmailRecipients,
    email_recipients,
)
from pivma.core.workflow import engine
from pivma.core.workflow.definition import (
    PER_LABORATORY,
    compute_activity_due_date,
    template_activity_data,
)
from pivma.core.workflow.engine import (
    advance_from,
    cancel_open_work,
    complete_run,
    utc_now,
)
from pivma.core.workflow.states import (
    IMMUTABLE_PROCESS_STATUSES,
    TERMINAL_PROCESS_STATUSES,
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Artifact,
    Assignment,
    AuditEvent,
    Decision,
    EvaluationAssignment,
    EvaluationRun,
    FieldReview,
    FormField,
    FormInstance,
    FormTemplate,
    FormValue,
    Phase,
    ProcessCodeSequence,
    ProcessInstance,
    ProcessTemplate,
    ProcessTemplateVersion,
    RoleAssignmentInvite,
    Task,
    User,
)
from pivma.infra.notifications.channels import email_channel_available
from pivma.infra.notifications.outbox import (
    cancel_pending_notifications,
    cancel_process_notifications,
    enqueue_notification,
)
from pivma.infra.notifications.renderers import SUBMISSION_RETURNED_EMAIL
from pivma.infra.settings import Settings

LIFECYCLE_DELETE = 'DELETE'
LIFECYCLE_ARCHIVE = 'ARCHIVE'
# Ciclo de vida do processo (Spec 030): é tudo o que o processo guarda. A
# posição no fluxo (submissão, pré-avaliação, triagem...) vem das fases e
# atividades.
STATUS_OPEN = 'OPEN'
STATUS_CLOSED = 'CLOSED'
STATUS_CANCELLED = 'CANCELLED'
STATUS_ARCHIVED = 'ARCHIVED'

# Alvos de avaliação por IA que se prendem a `field_keys` do formulário.
FIELD_TARGET_TYPES = frozenset({'field', 'field_set', 'document'})

# Título de tarefa da triagem preservado do antigo caminho bespoke
# (`_unblock_triage_activity`, removido na Issue #22) — o motor genérico
# usaria `act.name` ("Triagem e Decisão BraCVAM") por padrão; este texto é
# passado explicitamente a `_advance_dependent_activities` para não mudar o
# que já é exibido a quem faz a triagem hoje.
TRIAGE_TASK_TITLE = 'Realizar Triagem da Proposta'

# Revisão do retorno (Spec 030, US4): atividade do proponente aberta quando a
# pré-avaliação por IA ou a triagem devolvem a submissão.
RETURN_REVIEW_KEY = 'submission_return_review'
RETURN_REVIEW_ACTIVITY_TYPE = 'return_review'
RETURN_SOURCE_AI = 'AI_PRE_EVALUATION'
RETURN_SOURCE_TRIAGE = 'TRIAGE'
RETURN_EMAIL_CANCEL_REASON = 'return_review_cancelled'


def lifecycle_available_actions(
    *,
    status: str,
    can_delete: bool,
    can_review: bool,
) -> list[str]:
    """Calcula as operações que o ator pode tentar no processo."""
    actions: list[str] = []
    if status not in TERMINAL_PROCESS_STATUSES and can_delete:
        actions.append(LIFECYCLE_DELETE)
    if status in {STATUS_CLOSED, STATUS_CANCELLED} and can_review:
        actions.append(LIFECYCLE_ARCHIVE)
    return actions


async def process_visibility_clause(
    session: AsyncSession, user_id: UUID
) -> ColumnElement | None:
    """Quem vê o cabeçalho de um processo (Spec 018; Spec 030, FR-015).

    `None` significa "sem restrição" — Admin e BraCVAM, que têm concessão de
    ver em toda atividade. Os demais veem os processos em que têm atribuição
    ativa, em qualquer cargo; o conteúdo de cada atividade segue as
    concessões (`require_activity_access`), não esta cláusula.
    """
    if await has_platform_wide_access(session, user_id):
        return None
    return ProcessInstance.id.in_(active_participant_process_scope(user_id))


def proponent_process_clause(user_id: UUID) -> ColumnElement:
    """Processos em que o usuário tem o cargo de proponente ativo."""
    return role_process_clause(user_id, PROPONENT_ROLE_KEY)


def role_process_clause(user_id: UUID, role_key: str) -> ColumnElement:
    """Processos em que o usuário tem o cargo `role_key` efetivo."""
    return exists(
        process_cargos_scope(user_id).where(
            Assignment.process_instance_id == ProcessInstance.id,
            Assignment.role_key == role_key,
        )
    )


def submission_state_clause(state: str) -> ColumnElement:
    """`submitted`: a proposta foi enviada ao menos uma vez.

    A revisão abre outra execução com formulário novo, mas a submissão
    devolvida segue `submitted`. `draft` é o que nunca foi enviado.
    """
    was_submitted = exists(
        select(FormInstance.id)
        .join(ActivityRun, FormInstance.activity_run_id == ActivityRun.id)
        .join(
            ActivityInstance,
            ActivityRun.activity_instance_id == ActivityInstance.id,
        )
        .where(
            ActivityInstance.process_instance_id == ProcessInstance.id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
            ActivityRun.deleted_at.is_(None),
            FormInstance.deleted_at.is_(None),
            FormInstance.is_submitted.is_(True),
        )
    )
    return was_submitted if state == 'submitted' else ~was_submitted


async def activity_view_clause(
    session: AsyncSession, user_id: UUID
) -> ColumnElement[bool]:
    """Filtro SQL das atividades que o usuário vê (Spec 051, FR-011).

    Algum cargo do usuário, global ou designado no processo da atividade,
    tem o nível ver na matriz de acesso. O escopo de laboratório fica em
    `laboratory_run_visibility_clause`.
    """
    cargos = await global_cargos(session, user_id)
    return matrix_grant_clause(user_id, cargos, 'view')


async def _guard_against_current_conflict(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> None:
    if await has_current_conflict(session, user_id, process_id):
        raise AuthorizationError(
            'Usuário com conflito de interesse vigente neste processo.'
        )


async def available_lifecycle_actions(
    session: AsyncSession, process: ProcessInstance, user_id: UUID
) -> list[str]:
    """Projeta ações aplicáveis sem substituir a autorização do comando."""
    can_delete = await is_active_effective_proponent(
        session, user_id, process.id
    ) or await has_platform_wide_access(session, user_id)
    review_access = await has_process_review_access(session, user_id)
    if review_access and await has_current_conflict(
        session, user_id, process.id
    ):
        review_access = False
    return lifecycle_available_actions(
        status=process.status,
        can_delete=can_delete,
        can_review=review_access,
    )


async def ensure_process_mutable(
    session: AsyncSession, process_id: UUID, *, code: str | None = None
) -> ProcessInstance:
    """Bloqueia mutações sobre processo terminal, excluído ou inexistente.

    Ignora o filtro global de soft-delete (Spec 022) e checa o status
    diretamente: um processo excluído tem `status=CANCELLED`, já coberto por
    `IMMUTABLE_PROCESS_STATUSES`, então a tentativa é rejeitada com o mesmo
    `409 invalid_transition` de qualquer outro processo terminal, em vez de
    um `404` que quebraria o contrato de erro já coberto por testes.
    """
    process = await session.scalar(
        select(ProcessInstance)
        .where(ProcessInstance.id == process_id)
        .execution_options(skip_soft_delete_filter=True)
    )
    if process is None:
        raise NotFoundError('Processo não encontrado.')
    if process.status in IMMUTABLE_PROCESS_STATUSES:
        raise ConflictError(
            f'Processo em status {process.status!r} não permite mutações.',
            code=code,
        )
    return process


async def _locked_lifecycle_process(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ProcessInstance:
    """Carrega e trava o processo alvo de `DELETE`/`ARCHIVE`.

    Ignora o filtro global de soft-delete: `ARCHIVE` precisa alcançar um
    processo já excluído (seu `CANCELLED` satisfaz a pré-condição de
    arquivamento), e uma segunda tentativa de `DELETE` sobre ele deve cair
    na checagem de status terminal em `delete_process` (409), não em um
    `404` de visibilidade.
    """
    visibility = await process_visibility_clause(session, user_id)
    process_stmt = (
        select(ProcessInstance)
        .where(ProcessInstance.id == process_id)
        .execution_options(skip_soft_delete_filter=True)
    )
    if visibility is not None:
        process_stmt = process_stmt.where(visibility)
    process = await session.scalar(process_stmt.with_for_update())
    if process is None:
        raise NotFoundError('Processo não encontrado.')
    return process


async def _flush_lifecycle_change(
    session: AsyncSession,
    process: ProcessInstance,
    user_id: UUID,
) -> dict[str, Any]:
    await session.flush()
    return {
        'id': process.id,
        'status': process.status,
        'available_actions': await available_lifecycle_actions(
            session, process, user_id
        ),
    }


async def delete_process(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Exclui logicamente (soft-delete) um processo não-terminal.

    Aceito para o proponente efetivo do processo ou para um usuário com
    perfil global Admin/BraCVAM, em qualquer estado não-terminal,
    independentemente de já ter sido formalmente submetido (Spec 022,
    revisão 2026-09-13). Documentos armazenados nunca são removidos.
    """
    process = await _locked_lifecycle_process(session, process_id, user_id)
    is_proponent = await is_active_effective_proponent(
        session, user_id, process_id
    )
    if not is_proponent and not await has_platform_wide_access(
        session, user_id
    ):
        raise AuthorizationError(
            'Somente o proponente efetivo ou um usuário com perfil global '
            'Admin/BraCVAM pode excluir este processo.'
        )
    if process.status in TERMINAL_PROCESS_STATUSES:
        raise ConflictError(
            f'Processo em status {process.status!r} não pode ser excluído.'
        )
    previous_status = process.status
    counts = await cancel_open_work(session, process, actor_id=user_id)
    await _cancel_return_emails(session, process.id, user_id)
    await cancel_process_notifications(
        session,
        process_id=process.id,
        reason='process_deleted',
        actor_id=user_id,
    )
    process.status = STATUS_CANCELLED
    process.closed_at = utc_now()
    process.set_update_audit(user_id)
    process.set_deletion_audit(user_id)
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=user_id,
            event_type='PROCESS_DELETED',
            context_data={
                'previous_status': previous_status,
                'result_status': STATUS_CANCELLED,
                'cancelled_counts': counts,
            },
        )
    )
    return await _flush_lifecycle_change(session, process, user_id)


async def archive_process(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Move um processo terminal para o arquivo histórico."""
    process = await _locked_lifecycle_process(session, process_id, user_id)
    if not await has_process_review_access(session, user_id):
        raise AuthorizationError(
            'Apenas usuários com permissão de revisão podem '
            'arquivar processos.'
        )
    if await has_current_conflict(session, user_id, process_id):
        raise AuthorizationError(
            'Usuário com conflito de interesse vigente neste processo.'
        )
    if process.status not in {STATUS_CLOSED, STATUS_CANCELLED}:
        raise ConflictError(
            f'Processo em status {process.status!r} não pode ser arquivado.'
        )
    previous_status = process.status
    process.status = STATUS_ARCHIVED
    process.set_update_audit(user_id)
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=user_id,
            event_type='PROCESS_ARCHIVED',
            context_data={
                'previous_status': previous_status,
                'result_status': STATUS_ARCHIVED,
            },
        )
    )
    return await _flush_lifecycle_change(session, process, user_id)


async def _cancel_return_emails(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> None:
    """Cancela os avisos pendentes de todos os retornos do processo."""
    run_ids = await session.scalars(
        select(ActivityRun.id)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == RETURN_REVIEW_KEY,
        )
    )
    for run_id in run_ids.all():
        await cancel_pending_notifications(
            session,
            subject=(RETURN_REVIEW_KEY, run_id),
            reason=RETURN_EMAIL_CANCEL_REASON,
            actor_id=user_id,
        )


@dataclass
class TriageContext:
    process: ProcessInstance
    triage_act: ActivityInstance
    triage_run: ActivityRun
    justification: str
    user_id: UUID


BRASILIA = ZoneInfo('America/Sao_Paulo')


async def generate_process_code(
    session: AsyncSession, creator_user_id: UUID
) -> str:
    """Próximo código do ano no horário de Brasília (Spec 043).

    O upsert trava a linha do ano até o fim da transação da criação: uma
    criação simultânea espera e recebe o número seguinte, e o rollback de
    uma criação que falha devolve o número.
    """
    year = utc_now().astimezone(BRASILIA).year
    number = await session.scalar(
        insert(ProcessCodeSequence)
        .values(year=year, last_value=1, created_by=creator_user_id)
        .on_conflict_do_update(
            index_elements=[ProcessCodeSequence.year],
            set_={
                'last_value': ProcessCodeSequence.last_value + 1,
                'updated_at': func.now(),
                'updated_by': creator_user_id,
            },
        )
        .returning(ProcessCodeSequence.last_value)
    )
    return f'VAL-{year}-{number:04d}'


async def instantiate_process(
    session: AsyncSession,
    template_version: ProcessTemplateVersion,
    title: str,
    creator_user_id: UUID,
    collection_template_id: UUID | None = None,
) -> ProcessInstance:
    code = await generate_process_code(session, creator_user_id)
    payload = template_version.definition_payload

    process = ProcessInstance(
        template_version_id=template_version.id,
        code=code,
        title=title,
        status=STATUS_OPEN,
        started_at=utc_now(),
        collection_template_id=collection_template_id,
    )
    process.set_creation_audit(creator_user_id)
    session.add(process)
    try:
        await session.flush()
    except Exception:
        await session.rollback()
        raise

    assignment = Assignment(
        process_instance_id=process.id,
        user_id=creator_user_id,
        role_key='proponent',
        assigned_by=creator_user_id,
    )
    assignment.set_creation_audit(creator_user_id)
    session.add(assignment)

    created_context = {'code': code, 'title': title}
    if collection_template_id is not None:
        created_context['collection_template_id'] = str(collection_template_id)
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=creator_user_id,
            event_type='PROCESS_CREATED',
            context_data=created_context,
        )
    )
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=creator_user_id,
            event_type='PARTICIPANT_ASSIGNED',
            context_data={
                'assignment_id': str(assignment.id),
                'participant_user_id': str(creator_user_id),
                'role_key': 'proponent',
                'laboratory_id': None,
                'result': 'success',
                'source': 'process_creation',
            },
        )
    )

    try:
        await engine.instantiate(session, process, payload, creator_user_id)
    except Exception:
        await session.rollback()
        raise
    return process


AccessLevel = Literal['view', 'edit']


async def require_activity_access(
    session: AsyncSession,
    user_id: UUID,
    activity: ActivityInstance,
    level: AccessLevel,
) -> None:
    """Exige a concessão da matriz de acesso na atividade (Spec 051).

    Sem ver → "não encontrado", sem revelar a atividade (FR-017). Vê mas não
    edita → proibido (FR-018). Conflito de interesse vigente bloqueia a
    edição acima de qualquer concessão (FR-022). O escopo de laboratório
    fica em `require_laboratory_run_access`.
    """
    cargos = await user_cargos(session, user_id, activity.process_instance_id)
    await _check_activity_access(session, user_id, activity, level, cargos)


async def can_view_activity(
    session: AsyncSession, user_id: UUID, activity: ActivityInstance
) -> bool:
    cargos = await user_cargos(session, user_id, activity.process_instance_id)
    return current_access_matrix().allows(cargos, activity.key, 'view')


async def _check_activity_access(
    session: AsyncSession,
    user_id: UUID,
    activity: ActivityInstance,
    level: AccessLevel,
    cargos: set[str],
) -> None:
    """`require_activity_access` com os cargos já lidos."""
    matrix = current_access_matrix()
    if not matrix.allows(cargos, activity.key, 'view'):
        raise NotFoundError(f'Atividade {activity.key!r} não encontrada.')
    if level == 'view':
        return
    if await has_current_conflict(
        session, user_id, activity.process_instance_id
    ):
        raise AuthorizationError(
            'Usuário com conflito de interesse vigente neste processo.'
        )
    if not matrix.allows(cargos, activity.key, 'edit'):
        raise AuthorizationError(
            f'Sem permissão para editar a atividade {activity.key!r}.'
        )


async def get_current_form_instance(  # noqa: PLR0913
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    user_id: UUID | None = None,
    access: AccessLevel = 'view',
    *,
    run_number: int | None = None,
) -> tuple[
    ActivityInstance,
    ActivityRun,
    FormInstance,
    FormTemplate,
    list[FormField],
]:
    if user_id is not None:
        process_exists = await session.scalar(
            select(ProcessInstance.id).where(
                ProcessInstance.id == process_id,
                ProcessInstance.deleted_at.is_(None),
            )
        )
        if process_exists is None:
            raise NotFoundError('Processo não encontrado.')

    stmt = (
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == activity_key,
            ActivityInstance.deleted_at.is_(None),
        )
        .options(
            selectinload(ActivityInstance.runs)
            .selectinload(ActivityRun.form_instances)
            .selectinload(FormInstance.values),
            selectinload(ActivityInstance.runs)
            .selectinload(ActivityRun.form_instances)
            .selectinload(FormInstance.reviews),
        )
        # A execução mais recente decide o formulário corrente: recarrega a
        # coleção para não usar `runs` antigo do identity map da sessão.
        .execution_options(populate_existing=True)
    )
    act = (await session.execute(stmt)).scalar_one_or_none()
    if not act:
        raise NotFoundError(f'Atividade {activity_key!r} não encontrada.')
    if user_id is not None:
        await require_activity_access(session, user_id, act, access)
    if act.execution_scope == PER_LABORATORY:
        # Rota única de formulário escolheria a execução de um laboratório
        # qualquer; as issues da Etapa 3 estendem quando precisarem (R7).
        raise ConflictError(
            f'Atividade {activity_key!r} é executada por laboratório.'
        )

    runs = sorted(
        [r for r in act.runs if r.deleted_at is None],
        key=lambda x: x.run_number,
        reverse=True,
    )
    if not runs:
        raise NotFoundError(f'Sem execuções na atividade {activity_key!r}.')

    current_run = (
        runs[0]
        if run_number is None
        else next((r for r in runs if r.run_number == run_number), None)
    )
    if current_run is None:
        raise NotFoundError(
            f'Execução {run_number} não encontrada na atividade '
            f'{activity_key!r}.'
        )
    form_instances = [
        fi for fi in current_run.form_instances if fi.deleted_at is None
    ]
    if not form_instances:
        raise NotFoundError(f'Sem formulário na atividade {activity_key!r}.')

    form_instance = form_instances[0]

    f_stmt = (
        select(FormTemplate)
        .where(
            FormTemplate.id == form_instance.form_template_id,
            FormTemplate.deleted_at.is_(None),
        )
        .options(selectinload(FormTemplate.fields))
    )
    template = (await session.execute(f_stmt)).scalar_one_or_none()
    if not template:
        raise NotFoundError('Template do formulário não encontrado.')

    fields = sorted(
        [f for f in template.fields if f.deleted_at is None],
        key=lambda x: x.order_index,
    )
    return act, current_run, form_instance, template, fields


async def get_current_activity_run(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    user_id: UUID | None = None,
    access: AccessLevel = 'view',
) -> tuple[ActivityInstance, ActivityRun]:
    """Obtém a ActivityInstance e sua execução mais recente ativa.

    Não exige a presença de FormInstance.
    """
    if user_id is not None:
        process_exists = await session.scalar(
            select(ProcessInstance.id).where(
                ProcessInstance.id == process_id,
                ProcessInstance.deleted_at.is_(None),
            )
        )
        if process_exists is None:
            raise NotFoundError('Processo não encontrado.')

    stmt = (
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == activity_key,
            ActivityInstance.deleted_at.is_(None),
        )
        .options(
            selectinload(ActivityInstance.runs),
        )
        .execution_options(populate_existing=True)
    )
    act = (await session.execute(stmt)).scalar_one_or_none()
    if not act:
        raise NotFoundError(f'Atividade {activity_key!r} não encontrada.')
    if user_id is not None:
        await require_activity_access(session, user_id, act, access)
    if act.execution_scope == PER_LABORATORY:
        # Rota única de formulário escolheria a execução de um laboratório
        # qualquer; as issues da Etapa 3 estendem quando precisarem (R7).
        raise ConflictError(
            f'Atividade {activity_key!r} é executada por laboratório.'
        )

    runs = sorted(
        [r for r in act.runs if r.deleted_at is None],
        key=lambda x: x.run_number,
        reverse=True,
    )
    if not runs:
        raise NotFoundError(f'Sem execuções na atividade {activity_key!r}.')

    return act, runs[0]


def _set_value_on_field(
    form_value: FormValue, field_type: str, val: Any
) -> None:
    if field_type in {'text', 'textarea'}:
        form_value.text_value = str(val) if val is not None else None
    elif field_type == 'integer':
        form_value.numeric_value = int(val) if val is not None else None
    elif field_type == 'float':
        form_value.numeric_value = float(val) if val is not None else None
    elif field_type == 'boolean':
        form_value.boolean_value = bool(val) if val is not None else None
    elif field_type == 'date':
        if isinstance(val, str):
            form_value.date_value = date.fromisoformat(val)
        elif isinstance(val, date):
            form_value.date_value = val
        else:
            form_value.date_value = None
    elif field_type == 'file_upload':
        # Anexos vivem em `file_attachment_id`, gerido pela rota de anexo.
        return
    else:
        form_value.json_value = val


def _clear_form_value(form_value: FormValue) -> None:
    """Limpa todas as colunas de armazenamento antes de gravar um valor."""
    form_value.text_value = None
    form_value.numeric_value = None
    form_value.boolean_value = None
    form_value.date_value = None
    form_value.json_value = None


def _form_value_to_python(  # noqa: PLR0911
    form_value: FormValue, field_type: str
) -> Any:
    if field_type in {'text', 'textarea'}:
        return form_value.text_value
    if field_type == 'integer':
        return (
            int(form_value.numeric_value)
            if form_value.numeric_value is not None
            else None
        )
    if field_type == 'float':
        return (
            float(form_value.numeric_value)
            if form_value.numeric_value is not None
            else None
        )
    if field_type == 'boolean':
        return form_value.boolean_value
    if field_type == 'date':
        return (
            form_value.date_value.isoformat()
            if form_value.date_value
            else None
        )
    if field_type == 'file_upload':
        return None
    return form_value.json_value


def _draft_validation_error(
    field_key: str, code: str, message: str
) -> dict[str, str]:
    return {'field_key': field_key, 'code': code, 'message': message}


def _configured_option_values(options: Any) -> list[Any]:
    if not isinstance(options, list):
        return []
    result: list[Any] = []
    for option in options:
        if isinstance(option, dict) and 'value' in option:
            result.append(option['value'])
        elif isinstance(option, (str, int, float, bool)):
            result.append(option)
    return result


def _draft_value_errors(  # noqa: PLR0912
    fields: list[FormField], values_dict: dict[str, Any]
) -> None:
    field_map = {field.field_key: field for field in fields}
    errors: list[dict[str, str]] = []

    for field_key, value in values_dict.items():
        field = field_map.get(field_key)
        if field is None:
            errors.append(
                _draft_validation_error(
                    field_key,
                    'unknown_field',
                    (
                        f"O campo '{field_key}' não pertence à definição "
                        'do formulário.'
                    ),
                )
            )
            continue

        field_type = field.field_type
        if field_type == 'file_upload':
            errors.append(
                _draft_validation_error(
                    field_key,
                    'file_upload_uses_attachment_endpoint',
                    (
                        'Anexos são enviados pela rota dedicada '
                        '.../form/fields/{field_key}/attachment, não no '
                        'corpo do rascunho.'
                    ),
                )
            )
            continue

        if value is None:
            continue

        compatible = True
        code = 'invalid_type'
        if field_type in {'text', 'textarea'}:
            compatible = isinstance(value, str)
        elif field_type == 'integer':
            compatible = isinstance(value, int) and not isinstance(value, bool)
        elif field_type == 'float':
            compatible = isinstance(value, (int, float)) and not isinstance(
                value, bool
            )
        elif field_type == 'boolean':
            compatible = isinstance(value, bool)
        elif field_type == 'date':
            if isinstance(value, str):
                try:
                    compatible = date.fromisoformat(value).isoformat() == value
                except ValueError:
                    compatible = False
            else:
                compatible = False
        elif field_type == 'select':
            compatible = any(
                value == option
                for option in _configured_option_values(field.options)
            )
            code = 'invalid_option'
        else:
            compatible = False
            code = 'unsupported_field_type'

        if not compatible:
            errors.append(
                _draft_validation_error(
                    field_key,
                    code,
                    f"Valor incompatível com o tipo '{field_type}'.",
                )
            )
            continue

        if field_type in {'integer', 'float'}:
            rules = field.validation_rules or {}
            minimum = rules.get('min')
            maximum = rules.get('max')
            if minimum is not None and value < minimum:
                errors.append(
                    _draft_validation_error(
                        field_key,
                        'min_value',
                        f'O valor deve ser maior ou igual a {minimum}.',
                    )
                )
            if maximum is not None and value > maximum:
                errors.append(
                    _draft_validation_error(
                        field_key,
                        'max_value',
                        f'O valor deve ser menor ou igual a {maximum}.',
                    )
                )

    return errors


def _form_values_error(errors: list[dict[str, str]]) -> ValidationError:
    return ValidationError(
        'Há campos do formulário com valores inválidos.',
        code='invalid_form_values',
        fields=form_field_errors(errors),
    )


def _submission_values_error(errors: list[dict[str, str]]) -> ValidationError:
    return ValidationError(
        'Há campos da submissão com valores inválidos.',
        code='invalid_submission_values',
        fields=form_field_errors(errors),
    )


def _validate_submission_update_values(
    fields: list[FormField],
    values_dict: dict[str, Any],
    *,
    require_complete: bool,
) -> None:
    """Valida valores de PUT/PATCH sem alterar a sessão."""
    type_errors = _draft_value_errors(fields, values_dict)
    if type_errors:
        raise _submission_values_error(type_errors)

    non_file_fields = [f for f in fields if f.field_type != 'file_upload']
    errors: list[dict[str, str]] = []
    if require_complete:
        for field in non_file_fields:
            if field.field_key not in values_dict:
                errors.append(
                    _draft_validation_error(
                        field.field_key,
                        'required_field',
                        (
                            f"O campo '{field.field_key}' deve ser informado "
                            'no PUT completo.'
                        ),
                    )
                )

    for field in non_file_fields:
        if not field.is_required or field.field_key not in values_dict:
            continue
        value = values_dict[field.field_key]
        missing = value is None or (
            isinstance(value, str) and not value.strip()
        )
        if missing:
            errors.append(
                _draft_validation_error(
                    field.field_key,
                    'required_field',
                    f"O campo '{field.field_key}' é obrigatório.",
                )
            )

    if errors:
        raise _submission_values_error(errors)


async def _load_editable_submission(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
) -> tuple[
    ProcessInstance,
    ActivityInstance,
    ActivityRun,
    FormInstance,
    FormTemplate,
    list[FormField],
]:
    """Carrega a submissão atual após autorização e guarda de estado."""
    process = await session.scalar(
        select(ProcessInstance).where(
            ProcessInstance.id == process_id,
            ProcessInstance.deleted_at.is_(None),
        )
    )
    if process is None:
        raise NotFoundError('Processo não encontrado.')

    submission_act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if submission_act is None:
        raise NotFoundError('Processo não encontrado.')
    await require_activity_access(session, user_id, submission_act, 'edit')
    if process.status != STATUS_OPEN:
        raise ConflictError(
            f'Processo em status {process.status!r} não permite edição.'
        )

    (
        act,
        run,
        form_instance,
        template,
        fields,
    ) = await get_current_form_instance(
        session, process_id, 'proposal_submission'
    )
    if form_instance.is_submitted:
        raise ConflictError('O formulário desta execução já foi submetido.')
    return process, act, run, form_instance, template, fields


async def _serialize_submission_values(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
) -> dict[str, Any]:
    field_map = {
        field.id: field
        for field in fields
        if field.field_type != 'file_upload'
    }
    values = await session.scalars(
        select(FormValue).where(
            FormValue.form_instance_id == form_instance_id,
            FormValue.deleted_at.is_(None),
        )
    )
    return {
        field_map[value.form_field_id].field_key: _form_value_to_python(
            value, field_map[value.form_field_id].field_type
        )
        for value in values
        if value.form_field_id in field_map
    }


async def _submission_response(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    run: ActivityRun,
    form_instance: FormInstance,
    template: FormTemplate,
    fields: list[FormField],
) -> dict[str, Any]:
    process_template = await session.get(
        ProcessTemplateVersion, process.template_version_id
    )
    return {
        'id': process.id,
        'title': process.title,
        'status': process.status,
        'template_key': template.key,
        'version_number': process_template.version_number
        if process_template is not None
        else 1,
        'run_number': run.run_number,
        'form_instance_id': form_instance.id,
        'is_submitted': form_instance.is_submitted,
        'values': await _serialize_submission_values(
            session, form_instance.id, fields
        ),
    }


async def update_process_submission(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    *,
    mode: str,
    title: str | None,
    values_dict: dict[str, Any] | None,
) -> dict[str, Any]:
    """Atualiza título e valores do rascunho em uma única transação."""
    (
        process,
        _act,
        run,
        form_instance,
        template,
        fields,
    ) = await _load_editable_submission(session, process_id, user_id)
    values_dict = values_dict or {}
    _validate_submission_update_values(
        fields,
        values_dict,
        require_complete=mode == 'PUT',
    )

    field_map = {field.field_key: field for field in fields}
    active_values = {
        value.form_field_id: value
        for value in await session.scalars(
            select(FormValue).where(
                FormValue.form_instance_id == form_instance.id,
                FormValue.deleted_at.is_(None),
            )
        )
    }
    keys_to_update = (
        [
            field.field_key
            for field in fields
            if field.field_type != 'file_upload'
        ]
        if mode == 'PUT'
        else list(values_dict)
    )
    for field_key in keys_to_update:
        field = field_map[field_key]
        form_value = active_values.get(field.id)
        if form_value is None:
            form_value = FormValue(
                form_instance_id=form_instance.id,
                form_field_id=field.id,
            )
            form_value.set_creation_audit(user_id)
            session.add(form_value)
        else:
            form_value.set_update_audit(user_id)
        _clear_form_value(form_value)
        _set_value_on_field(
            form_value, field.field_type, values_dict[field_key]
        )

    changed_attributes = list(keys_to_update)
    if title is not None:
        process.title = title
        process.set_update_audit(user_id)
        changed_attributes.insert(0, 'title')

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='SUBMISSION_UPDATED',
            context_data={
                'mode': mode,
                'operation': mode,
                'attributes': sorted(set(changed_attributes)),
                'fields': sorted(set(keys_to_update)),
            },
        )
    )
    await session.flush()
    return await _submission_response(
        session, process, run, form_instance, template, fields
    )


async def _visible_process(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ProcessInstance:
    stmt = select(ProcessInstance).where(
        ProcessInstance.id == process_id,
        ProcessInstance.deleted_at.is_(None),
    )
    visibility = await process_visibility_clause(session, user_id)
    if visibility is not None:
        stmt = stmt.where(visibility)
    process = await session.scalar(stmt)
    if process is None:
        raise NotFoundError('Processo não encontrado.')
    return process


async def _visible_submission(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> None:
    """Exige ver a submissão, além do cabeçalho do processo (Spec 030)."""
    await _visible_process(session, process_id, user_id)
    submission_act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if submission_act is None:
        raise NotFoundError('Processo não encontrado.')
    await require_activity_access(session, user_id, submission_act, 'view')


async def list_returned_submission_versions(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> list[dict[str, Any]]:
    """Projeta versões submetidas que foram devolvidas para revisão."""
    await _visible_submission(session, process_id, user_id)
    revision_events = list(
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.event_type == 'REVISION_REQUESTED',
                AuditEvent.deleted_at.is_(None),
            )
            .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        )
    )
    returned_by_run: dict[int, AuditEvent] = {}
    for event in revision_events:
        context = event.context_data or {}
        try:
            previous_run = int(context['new_run_number']) - 1
        except KeyError, TypeError, ValueError:
            continue
        if previous_run > 0 and previous_run not in returned_by_run:
            returned_by_run[previous_run] = event

    if not returned_by_run:
        return []
    return await _load_submission_version_rows(
        session, process_id, returned_by_run
    )


async def get_returned_submission_version(
    session: AsyncSession,
    process_id: UUID,
    run_number: int,
    user_id: UUID,
) -> dict[str, Any]:
    await _visible_submission(session, process_id, user_id)
    revision_events = list(
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.event_type == 'REVISION_REQUESTED',
                AuditEvent.deleted_at.is_(None),
            )
            .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        )
    )
    returned_by_run: dict[int, AuditEvent] = {}
    for event in revision_events:
        context = event.context_data or {}
        try:
            previous_run = int(context['new_run_number']) - 1
        except KeyError, TypeError, ValueError:
            continue
        if previous_run > 0 and previous_run not in returned_by_run:
            returned_by_run[previous_run] = event
    if run_number not in returned_by_run:
        raise NotFoundError('Versão de submissão não encontrada.')
    rows = await _load_submission_version_rows(
        session, process_id, {run_number: returned_by_run[run_number]}
    )
    if not rows:
        raise NotFoundError('Versão de submissão não encontrada.')
    return {
        **rows[0],
        'reviews': await submission_run_reviews(
            session, process_id, run_number
        ),
    }


async def submission_run_reviews(
    session: AsyncSession, process_id: UUID, run_number: int
) -> dict[str, dict[str, Any]]:
    """Pareceres por campo de uma execução da submissão, por `field_key`.

    Só entram pareceres de triagem concluída: o rascunho do triador não é
    consulta histórica (Spec 046). Sem filtro de exclusão em `FormField`: o
    parecer sobrevive ao campo que saiu da definição do formulário. Por isso
    a consulta dispensa o filtro global. A ordem deixa o parecer mais recente
    valer.
    """
    triage_run = aliased(ActivityRun)
    rows = await session.execute(
        select(
            FormField.field_key,
            FieldReview.status,
            FieldReview.comments,
            FieldReview.reviewed_at,
        )
        .join(FormField, FormField.id == FieldReview.form_field_id)
        .join(triage_run, triage_run.id == FieldReview.activity_run_id)
        .join(FormInstance, FormInstance.id == FieldReview.form_instance_id)
        .join(ActivityRun, ActivityRun.id == FormInstance.activity_run_id)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityRun.run_number == run_number,
            triage_run.status == 'COMPLETED',
            FieldReview.deleted_at.is_(None),
            FormInstance.deleted_at.is_(None),
            ActivityRun.deleted_at.is_(None),
            ActivityInstance.deleted_at.is_(None),
        )
        .order_by(FieldReview.reviewed_at)
        .execution_options(skip_soft_delete_filter=True)
    )
    return {
        row.field_key: {
            'status': row.status,
            'comments': row.comments,
            'reviewed_at': row.reviewed_at,
        }
        for row in rows
    }


async def _load_submission_version_rows(
    session: AsyncSession,
    process_id: UUID,
    returned_by_run: dict[int, AuditEvent],
) -> list[dict[str, Any]]:
    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if act is None:
        return []

    runs = list(
        await session.scalars(
            select(ActivityRun)
            .where(
                ActivityRun.activity_instance_id == act.id,
                ActivityRun.run_number.in_(returned_by_run.keys()),
                ActivityRun.status == 'COMPLETED',
                ActivityRun.deleted_at.is_(None),
            )
            .options(
                selectinload(ActivityRun.form_instances),
                selectinload(ActivityRun.artifacts),
            )
            .order_by(ActivityRun.run_number.desc())
        )
    )
    result: list[dict[str, Any]] = []
    for run in runs:
        form_instance = next(
            (
                item
                for item in run.form_instances
                if item.deleted_at is None and item.is_submitted
            ),
            None,
        )
        artifact = next(
            (
                item
                for item in run.artifacts
                if item.key == 'proposal_dossier' and item.deleted_at is None
            ),
            None,
        )
        if form_instance is None or artifact is None:
            continue
        metadata = artifact.metadata_payload or {}
        returned_event = returned_by_run[run.run_number]
        context = returned_event.context_data or {}
        submitted_at = form_instance.submitted_at or run.completed_at
        if submitted_at is None:
            continue
        result.append({
            'run_number': run.run_number,
            'submitted_at': submitted_at,
            'returned_at': returned_event.occurred_at,
            'title': metadata.get('title', ''),
            'return_justification': str(context.get('justification') or ''),
            'values': metadata.get('values') or {},
            'attachments': metadata.get('attachments') or [],
        })
    return result


async def is_artifact_referenced_by_submitted_form(
    session: AsyncSession, artifact_id: UUID
) -> bool:
    """Indica se um anexo ainda compõe algum snapshot submetido."""
    return (
        await session.scalar(
            select(FormValue.id)
            .join(FormInstance, FormInstance.id == FormValue.form_instance_id)
            .where(
                FormValue.file_attachment_id == artifact_id,
                FormValue.deleted_at.is_(None),
                FormInstance.is_submitted.is_(True),
                FormInstance.deleted_at.is_(None),
            )
            .limit(1)
        )
        is not None
    )


async def save_form_values_draft(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    values_dict: dict[str, Any],
    user_id: UUID,
) -> FormInstance:
    await ensure_process_mutable(session, process_id)
    _, current_run, form_instance, _, fields = await get_current_form_instance(
        session, process_id, activity_key, user_id, 'edit'
    )

    if form_instance.is_submitted:
        raise ConflictError('Formulário já submetido.')

    errors = _draft_value_errors(fields, values_dict)
    if errors:
        raise _form_values_error(errors)

    field_map = {f.field_key: f for f in fields}
    val_stmt = select(FormValue).where(
        FormValue.form_instance_id == form_instance.id,
        FormValue.deleted_at.is_(None),
    )
    existing_vals = {
        v.form_field_id: v for v in (await session.execute(val_stmt)).scalars()
    }

    for f_key, val in values_dict.items():
        field = field_map[f_key]
        fv = existing_vals.get(field.id)
        if fv is None:
            fv = FormValue(
                form_instance_id=form_instance.id,
                form_field_id=field.id,
            )
            fv.set_creation_audit(user_id)
            session.add(fv)
        else:
            fv.set_update_audit(user_id)

        _set_value_on_field(fv, field.field_type, val)

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=current_run.id,
            user_id=user_id,
            event_type='FORM_DRAFT_SAVED',
            context_data={'activity_key': activity_key},
        )
    )
    await session.flush()
    return form_instance


def _validate_form_values(
    fields: list[FormField], values_dict: dict[str, Any]
) -> None:
    errors = []
    for field in fields:
        if field.field_type == 'file_upload':
            # Anexos são validados por `_required_attachment_errors`, contra o
            # vínculo `FormValue.file_attachment_id`, não contra `values_dict`.
            continue
        val = values_dict.get(field.field_key)
        missing = val is None or (isinstance(val, str) and not val.strip())
        if field.is_required and (
            field.field_key not in values_dict or missing
        ):
            errors.append(
                f"O campo '{field.label}' ({field.field_key}) é obrigatório."
            )
    if errors:
        raise ValidationError('; '.join(errors))


async def _required_attachment_errors(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
) -> list[dict[str, str]]:
    required = {
        f.id: f
        for f in fields
        if f.field_type == 'file_upload' and f.is_required
    }
    if not required:
        return []
    rows = (
        (
            await session.execute(
                select(FormValue).where(
                    FormValue.form_instance_id == form_instance_id,
                    FormValue.form_field_id.in_(required.keys()),
                    FormValue.deleted_at.is_(None),
                    FormValue.file_attachment_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    satisfied = {fv.form_field_id for fv in rows}
    return [
        {
            'field_key': field.field_key,
            'code': 'attachment_required',
            'message': f"O anexo '{field.label}' é obrigatório.",
        }
        for field_id, field in required.items()
        if field_id not in satisfied
    ]


async def _mark_submitted_attachments(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
    user_id: UUID,
) -> list[dict[str, Any]]:
    file_fields = {
        f.id: f.field_key for f in fields if f.field_type == 'file_upload'
    }
    if not file_fields:
        return []
    form_values = (
        (
            await session.execute(
                select(FormValue).where(
                    FormValue.form_instance_id == form_instance_id,
                    FormValue.form_field_id.in_(file_fields.keys()),
                    FormValue.deleted_at.is_(None),
                    FormValue.file_attachment_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if not form_values:
        return []
    by_artifact = {
        fv.file_attachment_id: file_fields[fv.form_field_id]
        for fv in form_values
    }
    artifacts = (
        (
            await session.execute(
                select(Artifact).where(
                    Artifact.id.in_(by_artifact.keys()),
                    Artifact.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    manifest: list[dict[str, Any]] = []
    for artifact in artifacts:
        artifact.status = 'SUBMITTED'
        artifact.set_update_audit(user_id)
        meta = artifact.metadata_payload or {}
        manifest.append({
            'field_key': by_artifact[artifact.id],
            'artifact_id': str(artifact.id),
            'filename': meta.get('original_filename') or artifact.name,
            'size': artifact.file_size,
            'mime_type': artifact.mime_type,
            'checksum': artifact.checksum_sha256,
        })
    return manifest


async def _save_submitted_values(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
    values_dict: dict[str, Any],
    user_id: UUID,
) -> None:
    field_map = {f.field_key: f for f in fields}
    val_stmt = select(FormValue).where(
        FormValue.form_instance_id == form_instance_id,
        FormValue.deleted_at.is_(None),
    )
    existing_vals = {
        v.form_field_id: v for v in (await session.execute(val_stmt)).scalars()
    }

    for f_key, val in values_dict.items():
        if f_key not in field_map:
            continue
        field = field_map[f_key]
        if field.field_type == 'file_upload':
            continue
        fv = existing_vals.get(field.id)
        if fv is None:
            fv = FormValue(
                form_instance_id=form_instance_id,
                form_field_id=field.id,
            )
            fv.set_creation_audit(user_id)
            session.add(fv)
        else:
            fv.set_update_audit(user_id)

        _set_value_on_field(fv, field.field_type, val)


# ---------------------------------------------------------------------------
# Execução por laboratório (Spec 036)
# ---------------------------------------------------------------------------


# Spec 037 (R2): mesma resposta para a execução de outro laboratório e para
# a execução que não existe.
LABORATORY_RUN_NOT_FOUND = 'Execução do laboratório não encontrada.'


async def require_laboratory_run_access(
    session: AsyncSession,
    user_id: UUID,
    act: ActivityInstance,
    run: ActivityRun,
    level: AccessLevel = 'edit',
) -> None:
    """Acesso à execução de um laboratório (Spec 036 R8; Spec 051 R3).

    Primeiro a concessão da atividade. Depois o escopo de laboratório da
    matriz: quem é do laboratório da execução, ou tem o nível em todos os
    laboratórios, passa. Quem não vê a execução recebe a mesma resposta de
    um laboratório sem execução (FR-001); quem vê e não age nela, proibido.
    """
    cargos = await user_cargos(session, user_id, act.process_instance_id)
    await _check_activity_access(session, user_id, act, level, cargos)
    if run.laboratory_id is None:
        return
    matrix = current_access_matrix()
    laboratories = await effective_laboratory_ids(
        session, user_id, act.process_instance_id
    )

    def reaches(scope: AccessLevel) -> bool:
        return matrix.allows(
            cargos, act.key, scope, run.laboratory_id, laboratories
        )

    if not reaches('view'):
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    if not reaches(level):
        raise AuthorizationError(
            'Só o próprio laboratório age na execução dele.'
        )


async def _find_role_assignment_activity(
    session: AsyncSession, process: ProcessInstance, role_key: str
) -> ActivityInstance | None:
    """Resolve a `ActivityInstance` de `role_assignment` do papel, se houver.

    Extraído de `_maybe_close_role_assignment_activity` para ser reaproveitado
    também por `governance.invites.resend_invite`/`revoke_invite`
    (FR-012/FR-013: ambos precisam saber se a etapa já se encerrou, não só o
    estado do próprio convite).
    """
    version = await session.get(
        ProcessTemplateVersion, process.template_version_id
    )
    payload = version.definition_payload if version else {}
    activity_key = next(
        (
            a['key']
            for p in payload.get('phases', [])
            for a in p.get('activities', [])
            if a.get('activity_type') == 'role_assignment'
            and a.get('target_role_key') == role_key
        ),
        None,
    )
    if activity_key is None:
        return None

    return await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process.id,
            ActivityInstance.key == activity_key,
            ActivityInstance.deleted_at.is_(None),
        )
    )


async def _role_closing_blocker(
    session: AsyncSession, process_id: UUID, role_key: str
) -> str | None:
    """O que impede concluir a atribuição do cargo, ou ``None``.

    ``pending_invites``: há convite pendente para o cargo (Spec 028,
    FR-017). ``role_without_designation``: o cargo não tem designação ativa
    (Spec 042, research R8).
    """
    pending_invite = await session.scalar(
        select(RoleAssignmentInvite.id).where(
            RoleAssignmentInvite.process_instance_id == process_id,
            RoleAssignmentInvite.role_key == role_key,
            RoleAssignmentInvite.status == 'pending',
            RoleAssignmentInvite.deleted_at.is_(None),
        )
    )
    if pending_invite is not None:
        return 'pending_invites'

    active_assignment = await session.scalar(
        select(Assignment.id).where(
            Assignment.process_instance_id == process_id,
            Assignment.role_key == role_key,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
        )
    )
    if active_assignment is None:
        return 'role_without_designation'
    return None


async def _maybe_close_role_assignment_activity(
    session: AsyncSession,
    process: ProcessInstance,
    role_key: str,
    user_id: UUID,
) -> None:
    """Fecha a etapa de atribuição de cargo do papel, se aplicável (Spec 028).

    Chamado ao final de toda designação criada (direta, Spec 006, ou por
    aceite de convite) e de toda revogação de designação ou de convite
    (Spec 042, research R8). Reaproveita ``_complete_activity_run`` +
    ``_advance_dependent_activities`` (Spec 026). Sempre no-op silencioso
    quando não há nada a fechar: papel sem etapa ``role_assignment``
    declarada na versão do template desta instância, etapa já ``COMPLETED``,
    etapa ainda ``BLOCKED`` (sem execução), convite ``pending`` restante
    para o papel (FR-017) — nesse caso a etapa só fecha quando o último
    convite pendente for aceito ou revogado — ou papel sem designação ativa,
    para que a etapa nunca conclua com o cargo vazio.

    Só fecha a primeira execução. A execução reaberta pela homologação
    conclui por ``governance.participants.complete_role_assignment``, para que
    a troca de pessoa não feche no meio (Spec 042, research R14).
    """
    act = await _find_role_assignment_activity(session, process, role_key)
    if act is None or act.status == 'COMPLETED':
        return

    run = await session.scalar(
        select(ActivityRun)
        .where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.deleted_at.is_(None),
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
    )
    if run is None or run.run_number > 1:
        return

    if await _role_closing_blocker(session, process.id, role_key):
        return

    await complete_run(session, run, act, actor_id=user_id)
    await advance_from(session, process, act, actor_id=user_id)


async def submit_activity_form(  # noqa: PLR0914, PLR0915
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    values_dict: dict[str, Any],
    user_id: UUID,
) -> tuple[
    ActivityInstance, ActivityRun, Artifact | None, EvaluationRun | None
]:
    """Envia o formulário da execução atual da atividade.

    Só a submissão da proposta gera o Dossiê de Submissão, a pré-avaliação
    por IA e o avanço da triagem. Os demais formulários, como o plano
    estatístico, concluem a atividade e liberam as dependentes (Spec 042,
    research R13).
    """
    await ensure_process_mutable(session, process_id)
    (
        act,
        current_run,
        form_inst,
        template,
        fields,
    ) = await get_current_form_instance(
        session, process_id, activity_key, user_id, 'edit'
    )

    if form_inst.is_submitted:
        raise ConflictError('O formulário desta execução já foi submetido.')

    _validate_form_values(fields, values_dict)
    attachment_errors = await _required_attachment_errors(
        session, form_inst.id, fields
    )
    if attachment_errors:
        raise _form_values_error(attachment_errors)
    await _save_submitted_values(
        session, form_inst.id, fields, values_dict, user_id
    )
    attachments_manifest = await _mark_submitted_attachments(
        session, form_inst.id, fields, user_id
    )

    form_inst.is_submitted = True
    form_inst.submitted_at = utc_now()
    form_inst.set_update_audit(user_id)

    await complete_run(session, current_run, act, actor_id=user_id)

    p_stmt = select(ProcessInstance).where(ProcessInstance.id == process_id)
    process = (await session.execute(p_stmt)).scalar_one()

    if act.key != 'proposal_submission':
        session.add(
            AuditEvent(
                process_instance_id=process_id,
                activity_run_id=current_run.id,
                user_id=user_id,
                event_type='FORM_SUBMITTED',
                context_data={
                    'activity_key': act.key,
                    'run_number': current_run.run_number,
                },
            )
        )
        await advance_from(session, process, act, actor_id=user_id)
        process.set_update_audit(user_id)
        await session.flush()
        return act, current_run, None, None

    doc_name = (
        f'Dossiê de Submissão - {act.name} (Run #{current_run.run_number})'
    )
    artifact = Artifact(
        process_instance_id=process_id,
        activity_run_id=current_run.id,
        key='proposal_dossier',
        name=doc_name,
        status='SUBMITTED',
        metadata_payload={
            'form_key': template.key,
            'values': await _serialize_submission_values(
                session, form_inst.id, fields
            ),
            'attachments': attachments_manifest,
            'title': process.title,
        },
    )
    artifact.set_creation_audit(user_id)
    session.add(artifact)

    assignment_stmt = select(EvaluationAssignment.id).where(
        EvaluationAssignment.form_template_id == template.id,
        EvaluationAssignment.enabled.is_(True),
        EvaluationAssignment.deleted_at.is_(None),
    )
    has_assignments = (
        await session.execute(assignment_stmt)
    ).first() is not None

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=current_run.id,
            user_id=user_id,
            event_type='SUBMISSION_SUBMITTED',
            context_data={'run_number': current_run.run_number},
        )
    )

    pending_run: EvaluationRun | None = None
    if has_assignments:
        pending_run = EvaluationRun(
            process_instance_id=process_id,
            activity_run_id=current_run.id,
            form_instance_id=form_inst.id,
        )
        pending_run.set_creation_audit(user_id)
        session.add(pending_run)

        # A submissão fica travada (formulário enviado) aguardando a
        # pré-avaliação assíncrona; o roteamento definitivo ocorre em
        # `submission.pre_evaluation._execute`.
        process.set_update_audit(user_id)

        triage_stmt = select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'triage_evaluation',
            ActivityInstance.deleted_at.is_(None),
        )
        triage_act = (await session.execute(triage_stmt)).scalar_one_or_none()
        if triage_act:
            triage_act.blocked_reason = (
                'Aguardando pré-avaliação automática por IA.'
            )
            triage_act.set_update_audit(user_id)

        session.add(
            AuditEvent(
                process_instance_id=process_id,
                activity_run_id=current_run.id,
                user_id=user_id,
                event_type='AI_PRE_EVALUATION_STARTED',
                context_data={'run_number': current_run.run_number},
            )
        )
    else:
        # Sem avaliações por IA associadas: segue direto para a triagem com
        # relatório de pré-avaliação vazio (Spec 013 FR-027).
        await advance_from(
            session,
            process,
            act,
            actor_id=user_id,
            task_titles={'triage_evaluation': TRIAGE_TASK_TITLE},
        )
        process.set_update_audit(user_id)

    await session.flush()
    return act, current_run, artifact, pending_run


async def _open_triage_run(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityInstance, ActivityRun]:
    """Execução aberta da triagem, com concessão de edição (Spec 030, R7).

    Substitui o antigo status de processo `TRIAGE`: a triagem só aceita
    avaliação e decisão enquanto a atividade tem execução em andamento.
    """
    act = await session.scalar(
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'triage_evaluation',
            ActivityInstance.deleted_at.is_(None),
        )
        .options(selectinload(ActivityInstance.runs))
        .execution_options(populate_existing=True)
    )
    if act is None:
        raise NotFoundError("Atividade 'triage_evaluation' não encontrada.")
    await require_activity_access(session, user_id, act, 'edit')
    runs = sorted(
        (r for r in act.runs if r.deleted_at is None),
        key=lambda r: r.run_number,
    )
    if (
        act.status != 'IN_PROGRESS'
        or not runs
        or runs[-1].status != 'IN_PROGRESS'
    ):
        raise ConflictError('A triagem não está aberta para decisão.')
    return act, runs[-1]


async def save_field_reviews(
    session: AsyncSession,
    process_id: UUID,
    reviews_list: list[dict[str, Any]],
    user_id: UUID,
) -> None:
    await _guard_against_current_conflict(session, process_id, user_id)
    await ensure_process_mutable(session, process_id)

    _, _, sub_form, _, sub_fields = await get_current_form_instance(
        session, process_id, 'proposal_submission'
    )
    _, triage_run = await _open_triage_run(session, process_id, user_id)

    field_map = {f.field_key: f for f in sub_fields}

    rev_stmt = select(FieldReview).where(
        FieldReview.form_instance_id == sub_form.id,
        FieldReview.activity_run_id == triage_run.id,
        FieldReview.deleted_at.is_(None),
    )
    existing_revs = {
        r.form_field_id: r for r in (await session.execute(rev_stmt)).scalars()
    }

    for item in reviews_list:
        f_key = item['field_key']
        if f_key not in field_map:
            continue
        field = field_map[f_key]
        fr = existing_revs.get(field.id)
        if fr is None:
            fr = FieldReview(
                form_instance_id=sub_form.id,
                form_field_id=field.id,
                activity_run_id=triage_run.id,
                status=item['status'],
                comments=item.get('comments'),
                reviewed_by=user_id,
            )
            fr.set_creation_audit(user_id)
            session.add(fr)
        else:
            fr.status = item['status']
            fr.comments = item.get('comments')
            fr.reviewed_by = user_id
            fr.reviewed_at = utc_now()
            fr.set_update_audit(user_id)

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=triage_run.id,
            user_id=user_id,
            event_type='FIELD_REVIEWED',
            context_data={'count': len(reviews_list)},
        )
    )


async def _open_new_submission_run(
    session: AsyncSession,
    process_id: UUID,
    *,
    reason: str,
    task_title: str,
    user_id: UUID,
) -> int:
    """Abre nova execução da submissão para o proponente ajustar.

    Reutilizado pela diligência de triagem e pelo retorno automático da
    pré-avaliação por IA. Copia os valores da execução anterior e cria a
    tarefa do proponente. Não altera o estado da triagem nem do processo.
    """
    await ensure_process_mutable(session, process_id)
    (
        sub_act,
        prev_sub_run,
        prev_sub_form,
        form_tmpl,
        _,
    ) = await get_current_form_instance(
        session, process_id, 'proposal_submission'
    )

    next_run_number = prev_sub_run.run_number + 1

    new_sub_run = ActivityRun(
        activity_instance_id=sub_act.id,
        run_number=next_run_number,
        status='IN_PROGRESS',
        execution_reason=reason,
    )
    new_sub_run.set_creation_audit(user_id)
    session.add(new_sub_run)
    await session.flush()

    new_form_inst = FormInstance(
        form_template_id=form_tmpl.id,
        activity_run_id=new_sub_run.id,
        is_submitted=False,
    )
    new_form_inst.set_creation_audit(user_id)
    session.add(new_form_inst)
    await session.flush()

    prev_vals_stmt = select(FormValue).where(
        FormValue.form_instance_id == prev_sub_form.id,
        FormValue.deleted_at.is_(None),
    )
    for pv in (await session.execute(prev_vals_stmt)).scalars().all():
        nv = FormValue(
            form_instance_id=new_form_inst.id,
            form_field_id=pv.form_field_id,
            text_value=pv.text_value,
            numeric_value=pv.numeric_value,
            boolean_value=pv.boolean_value,
            date_value=pv.date_value,
            json_value=pv.json_value,
            file_attachment_id=pv.file_attachment_id,
        )
        nv.set_creation_audit(user_id)
        session.add(nv)

    submission_a_data = await template_activity_data(
        session, process_id, 'proposal_submission'
    )
    prop_task = Task(
        activity_run_id=new_sub_run.id,
        title=task_title,
        assigned_role='proponent',
        status='READY',
        due_date=compute_activity_due_date(
            run_started_at=new_sub_run.started_at,
            sla_hours=submission_a_data.get('sla_hours'),
        ),
    )
    prop_task.set_creation_audit(user_id)
    session.add(prop_task)
    await alerts.alert_task_opened(session, prop_task, user_id)

    sub_act.status = 'IN_PROGRESS'
    sub_act.set_update_audit(user_id)

    return next_run_number


async def _latest_submission_run_number(
    session: AsyncSession, process_id: UUID
) -> int:
    return (
        await session.scalar(
            select(func.max(ActivityRun.run_number))
            .join(
                ActivityInstance,
                ActivityInstance.id == ActivityRun.activity_instance_id,
            )
            .where(
                ActivityInstance.process_instance_id == process_id,
                ActivityInstance.key == 'proposal_submission',
                ActivityRun.deleted_at.is_(None),
            )
        )
        or 0
    )


async def _return_email_recipients(
    session: AsyncSession, process_id: UUID
) -> EmailRecipients:
    return await email_recipients(
        session,
        TASKS,
        select(User.id, User.email)
        .join(Assignment, Assignment.user_id == User.id)
        .where(
            Assignment.process_instance_id == process_id,
            Assignment.role_key == PROPONENT_ROLE_KEY,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            User.deleted_at.is_(None),
        )
        .distinct()
        .order_by(User.email),
    )


async def _enqueue_return_emails(
    session: AsyncSession,
    run: ActivityRun,
    task: Task,
    process_id: UUID,
    emails: list[str],
) -> None:
    """Pede o aviso de devolução na transação do retorno (Spec 046)."""
    settings = Settings()
    # O e-mail não pode travar a devolução (FR-012).
    if not email_channel_available(settings):
        return
    process = await session.get(ProcessInstance, process_id)
    payload = {
        'process_code': process.code,
        'process_title': process.title,
        'source': run.execution_reason,
        'due_date': task.due_date.isoformat() if task.due_date else None,
    }
    for email in emails:
        await enqueue_notification(
            session,
            settings,
            kind=SUBMISSION_RETURNED_EMAIL,
            channel='email',
            recipient=email,
            payload=payload,
            actor_id=run.created_by,
            subject=(RETURN_REVIEW_KEY, run.id),
            process_instance_id=process_id,
        )


async def open_return_review(
    session: AsyncSession,
    process_id: UUID,
    *,
    source: str,
    user_id: UUID,
) -> int:
    """Abre uma execução da revisão do retorno para o proponente.

    Spec 030 (FR-036): chamada no retorno negativo ou com falha da IA e no
    pedido de revisão da triagem. A submissão continua travada até o
    proponente escolher revisar (FR-038). Devolve o número da execução.
    """
    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == RETURN_REVIEW_KEY,
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if act is None:
        raise NotFoundError('Atividade de revisão do retorno não encontrada.')
    last_run = await session.scalar(
        select(func.max(ActivityRun.run_number)).where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.deleted_at.is_(None),
        )
    )
    run = ActivityRun(
        activity_instance_id=act.id,
        run_number=(last_run or 0) + 1,
        status='IN_PROGRESS',
        execution_reason=source,
    )
    run.set_creation_audit(user_id)
    session.add(run)
    await session.flush()

    a_data = await template_activity_data(
        session, process_id, RETURN_REVIEW_KEY
    )
    task = Task(
        activity_run_id=run.id,
        title='Revisar o retorno da submissão',
        assigned_role='proponent',
        status='READY',
        due_date=compute_activity_due_date(
            run_started_at=run.started_at,
            sla_hours=a_data.get('sla_hours'),
        ),
    )
    task.set_creation_audit(user_id)
    session.add(task)
    # Sem autor: os destinatários são proponentes, e a IA grava o proponente
    # como autor de auditoria (Spec 047, research R5).
    emails, wants = await _return_email_recipients(session, process_id)
    await alerts.alert_task_opened(session, task, None, wants=wants)

    act.status = 'IN_PROGRESS'
    act.blocked_reason = None
    act.set_update_audit(user_id)
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='RETURN_REVIEW_OPENED',
            context_data={'source': source, 'run_number': run.run_number},
        )
    )
    await _enqueue_return_emails(session, run, task, process_id, emails)
    return run.run_number


async def cancel_open_return_review(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> bool:
    """Cancela o retorno da IA ainda não decidido (Spec 030, R9; Spec 046, R5).

    Usada pelo reprocessamento da IA: o retorno que o proponente ainda não
    decidiu deixa de valer, porque uma nova pré-avaliação vai rodar. Trava as
    execuções como a escolha do proponente, e o retorno da triagem fica de
    fora, porque é decisão humana. Devolve se cancelou algum retorno.
    """
    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == RETURN_REVIEW_KEY,
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if act is None:
        return False
    runs = (
        await session.scalars(
            select(ActivityRun)
            .where(
                ActivityRun.activity_instance_id == act.id,
                ActivityRun.status == 'IN_PROGRESS',
                ActivityRun.execution_reason == RETURN_SOURCE_AI,
                ActivityRun.deleted_at.is_(None),
            )
            .options(selectinload(ActivityRun.tasks))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    if not runs:
        return False
    for run in runs:
        run.status = STATUS_CANCELLED
        run.set_update_audit(user_id)
        for task in run.tasks:
            if task.status not in {'COMPLETED', STATUS_CANCELLED}:
                task.status = STATUS_CANCELLED
                task.set_update_audit(user_id)
        await cancel_pending_notifications(
            session,
            subject=(RETURN_REVIEW_KEY, run.id),
            reason=RETURN_EMAIL_CANCEL_REASON,
            actor_id=user_id,
        )
        session.add(
            AuditEvent(
                process_instance_id=process_id,
                activity_run_id=run.id,
                user_id=user_id,
                event_type='RETURN_REVIEW_CANCELLED',
                context_data={
                    'source': run.execution_reason,
                    'run_number': run.run_number,
                },
            )
        )
    act.status = 'BLOCKED'
    act.blocked_reason = 'Sem retorno pendente.'
    act.set_update_audit(user_id)
    return True


async def _handle_needs_revision(
    session: AsyncSession, ctx: TriageContext
) -> int:
    # `new_run_number` do evento é a execução da submissão que abrirá se o
    # proponente escolher revisar; é o que projeta as versões devolvidas.
    next_run_number = (
        await _latest_submission_run_number(session, ctx.process.id) + 1
    )
    review_run_number = await open_return_review(
        session,
        ctx.process.id,
        source=RETURN_SOURCE_TRIAGE,
        user_id=ctx.user_id,
    )

    ctx.triage_act.status = 'BLOCKED'
    ctx.triage_act.blocked_reason = 'Aguardando o retorno do proponente.'
    ctx.triage_act.set_update_audit(ctx.user_id)

    ctx.process.set_update_audit(ctx.user_id)

    session.add(
        AuditEvent(
            process_instance_id=ctx.process.id,
            activity_run_id=ctx.triage_run.id,
            user_id=ctx.user_id,
            event_type='REVISION_REQUESTED',
            context_data={
                'new_run_number': next_run_number,
                'justification': ctx.justification,
            },
        )
    )
    return review_run_number


async def _handle_approved_decision(
    session: AsyncSession, ctx: TriageContext
) -> None:
    phase_stmt = select(Phase).where(Phase.id == ctx.triage_act.phase_id)
    phase = (await session.execute(phase_stmt)).scalar_one_or_none()
    if phase:
        phase.status = 'COMPLETED'
        phase.set_update_audit(ctx.user_id)

    ctx.process.set_update_audit(ctx.user_id)

    session.add(
        AuditEvent(
            process_instance_id=ctx.process.id,
            activity_run_id=ctx.triage_run.id,
            user_id=ctx.user_id,
            event_type='TRIAGE_APPROVED',
            context_data={'justification': ctx.justification},
        )
    )
    await _alert_submission_status(session, ctx, 'approved')

    await advance_from(
        session, ctx.process, ctx.triage_act, actor_id=ctx.user_id
    )


async def _handle_rejected_decision(
    session: AsyncSession, ctx: TriageContext
) -> None:
    ctx.process.status = STATUS_CLOSED
    ctx.process.closed_at = utc_now()
    ctx.process.closure_reason = f'Rejeitado na triagem: {ctx.justification}'
    ctx.process.set_update_audit(ctx.user_id)

    session.add(
        AuditEvent(
            process_instance_id=ctx.process.id,
            activity_run_id=ctx.triage_run.id,
            user_id=ctx.user_id,
            event_type='TRIAGE_REJECTED',
            context_data={'justification': ctx.justification},
        )
    )
    await _alert_submission_status(session, ctx, 'rejected')


async def _alert_submission_status(
    session: AsyncSession, ctx: TriageContext, status: str
) -> None:
    """Decisão da triagem ao proponente, sem justificativa (Spec 047)."""
    await alerts.alert_process(
        session,
        kind=alerts.SUBMISSION_STATUS_CHANGED,
        process=ctx.process,
        user_ids=await alerts.participant_user_ids(
            session, ctx.process.id, role_keys=[PROPONENT_ROLE_KEY]
        ),
        actor_id=ctx.user_id,
        params={'status': status},
    )


async def execute_triage_decision(
    session: AsyncSession,
    process_id: UUID,
    outcome: str,
    justification: str,
    user_id: UUID,
) -> tuple[Decision, str, int | None]:
    await _guard_against_current_conflict(session, process_id, user_id)

    p_stmt = (
        select(ProcessInstance)
        .where(ProcessInstance.id == process_id)
        .execution_options(skip_soft_delete_filter=True)
    )
    process = (await session.execute(p_stmt)).scalar_one_or_none()
    if not process:
        raise NotFoundError('Processo não encontrado.')

    triage_act, triage_run = await _open_triage_run(
        session, process_id, user_id
    )
    if process.status != STATUS_OPEN:
        raise ConflictError(f'Processo em status {process.status!r}.')

    decision = Decision(
        process_instance_id=process_id,
        activity_run_id=triage_run.id,
        decision_type='TRIAGE_INITIAL_DECISION',
        outcome=outcome,
        justification=justification,
        decided_by=user_id,
    )
    decision.set_creation_audit(user_id)
    session.add(decision)

    await complete_run(session, triage_run, triage_act, actor_id=user_id)

    ctx = TriageContext(
        process=process,
        triage_act=triage_act,
        triage_run=triage_run,
        justification=justification,
        user_id=user_id,
    )

    return_review_run = None

    if outcome == 'APPROVED':
        await _handle_approved_decision(session, ctx)
    elif outcome == 'REJECTED':
        await _handle_rejected_decision(session, ctx)
    elif outcome == 'NEEDS_REVISION':
        return_review_run = await _handle_needs_revision(session, ctx)
    else:
        raise ValidationError(f'Resultado de triagem inválido: {outcome!r}.')

    await session.flush()
    return decision, process.status, return_review_run


async def _prune_evaluation_assignments(
    session: AsyncSession,
    form_template_id: UUID,
    removed_field_keys: set[str],
    user_id: UUID,
) -> None:
    """Remove chaves de campos apagados das associações de avaliação por IA.

    Uma associação que fique sem nenhum ``field_key`` é desativada (soft
    delete). Assim, remover/renomear um campo no editor não deixa associações
    órfãs que fariam ``replace_assignments`` rejeitar todo o lote depois.
    """
    stmt = select(EvaluationAssignment).where(
        EvaluationAssignment.form_template_id == form_template_id,
        EvaluationAssignment.deleted_at.is_(None),
    )
    for assignment in (await session.execute(stmt)).scalars():
        current = assignment.field_keys or []
        kept = [k for k in current if k not in removed_field_keys]
        if kept == current:
            continue
        assignment.field_keys = kept
        assignment.set_update_audit(user_id)
        if not kept and assignment.target_type in FIELD_TARGET_TYPES:
            assignment.set_deletion_audit(user_id)


async def update_form_template_definition(  # noqa: PLR0912, PLR0913, PLR0914, PLR0915, PLR0917
    session: AsyncSession,
    process_template_key: str,
    form_template_key: str,
    fields_data: list[dict[str, Any]],
    user_id: UUID,
    name: str | None = None,
    description: str | None = None,
) -> tuple[FormTemplate, list[FormField]]:
    """Atualiza a definição de um template de formulário e campos."""
    # 1. Validar chaves duplicadas
    keys = [f['field_key'] for f in fields_data if 'field_key' in f]
    if len(keys) != len(set(keys)):
        msg = 'Chaves de campos (field_key) duplicadas no formulário.'
        raise ValidationError(msg)

    # 2. Buscar ProcessTemplate
    p_stmt = select(ProcessTemplate).where(
        ProcessTemplate.key == process_template_key,
        ProcessTemplate.deleted_at.is_(None),
    )
    p_res = await session.execute(p_stmt)
    process_template = p_res.scalar_one_or_none()
    if not process_template:
        raise NotFoundError(
            f"Template de processo '{process_template_key}' não encontrado."
        )

    # 3. Buscar FormTemplate
    f_stmt = (
        select(FormTemplate)
        .where(
            FormTemplate.key == form_template_key,
            FormTemplate.deleted_at.is_(None),
        )
        .options(selectinload(FormTemplate.fields))
    )
    f_res = await session.execute(f_stmt)
    form_template = f_res.scalar_one_or_none()
    if not form_template:
        raise NotFoundError(
            f"Template de formulário '{form_template_key}' não encontrado."
        )

    if name:
        form_template.name = name
    if description is not None:
        form_template.description = description
    form_template.version += 1
    form_template.set_update_audit(user_id)

    # 4. Sincronizar FormField no banco
    existing_stmt = select(FormField).where(
        FormField.form_template_id == form_template.id,
        FormField.deleted_at.is_(None),
    )
    existing_fields = {
        f.field_key: f
        for f in (await session.execute(existing_stmt)).scalars().all()
    }

    processed_keys = set()
    result_fields: list[FormField] = []

    for f_data in fields_data:
        f_key = f_data['field_key']
        processed_keys.add(f_key)

        v_rules = dict(f_data.get('validation_rules') or {})
        if f_data.get('section'):
            v_rules['section'] = f_data['section']

        if f_key in existing_fields:
            field = existing_fields[f_key]
            field.label = f_data['label']
            field.field_type = f_data.get('field_type', 'text')
            field.help_text = f_data.get('help_text')
            field.is_required = f_data.get('is_required', False)
            field.order_index = f_data.get('order_index', 0)
            field.options = f_data.get('options')
            field.validation_rules = v_rules
            field.ai_evaluation_enabled = f_data.get(
                'ai_evaluation_enabled', False
            )
            field.ai_context_instructions = f_data.get(
                'ai_context_instructions'
            )
            field.ai_validation_rules = f_data.get('ai_validation_rules')
            field.set_update_audit(user_id)
            result_fields.append(field)
        else:
            field = FormField(
                form_template_id=form_template.id,
                field_key=f_key,
                label=f_data['label'],
                field_type=f_data.get('field_type', 'text'),
                help_text=f_data.get('help_text'),
                is_required=f_data.get('is_required', False),
                order_index=f_data.get('order_index', 0),
                options=f_data.get('options'),
                validation_rules=v_rules,
                ai_evaluation_enabled=f_data.get(
                    'ai_evaluation_enabled', False
                ),
                ai_context_instructions=f_data.get('ai_context_instructions'),
                ai_validation_rules=f_data.get('ai_validation_rules'),
            )
            field.set_creation_audit(user_id)
            session.add(field)
            result_fields.append(field)

    # Soft-delete nos campos removidos + limpeza em cascata das avaliações por
    # IA associadas a eles (senão a associação órfã trava o PUT de
    # evaluation-assignments, que valida a lista inteira).
    removed_keys = {
        f_key for f_key in existing_fields if f_key not in processed_keys
    }
    for f_key in removed_keys:
        existing_fields[f_key].set_deletion_audit(user_id)
    if removed_keys:
        await _prune_evaluation_assignments(
            session, form_template.id, removed_keys, user_id
        )

    # 5. Sincronizar ProcessTemplateVersion (definition_payload)
    v_stmt = (
        select(ProcessTemplateVersion)
        .where(
            ProcessTemplateVersion.template_id == process_template.id,
            ProcessTemplateVersion.deleted_at.is_(None),
            ProcessTemplateVersion.is_published.is_(True),
        )
        .order_by(ProcessTemplateVersion.version_number.desc())
    )
    latest_version = (await session.execute(v_stmt)).scalars().first()
    if latest_version and latest_version.definition_payload:
        payload = dict(latest_version.definition_payload)
        forms_list = list(payload.get('forms', []))
        updated_forms = []
        found_form = False

        for frm in forms_list:
            if frm.get('key') == form_template_key:
                found_form = True
                updated_form = dict(frm)
                if name:
                    updated_form['name'] = name
                if description is not None:
                    updated_form['description'] = description
                updated_form['version'] = form_template.version
                updated_form['fields'] = fields_data
                updated_forms.append(updated_form)
            else:
                updated_forms.append(frm)

        if not found_form:
            updated_forms.append({
                'key': form_template_key,
                'name': name or form_template.name,
                'version': form_template.version,
                'description': description or form_template.description,
                'fields': fields_data,
            })

        payload['forms'] = updated_forms
        latest_version.definition_payload = payload
        latest_version.set_update_audit(user_id)

    await session.flush()
    return form_template, result_fields
