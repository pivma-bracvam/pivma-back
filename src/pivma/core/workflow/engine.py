"""API pública do workflow: instancia, abre, conclui, libera e cancela.

Toda função recebe a sessão e o autor (`actor_id`) e grava os mesmos
`AuditEvent` de antes da Spec 059. Os status mudam só por
`states.transition`.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.errors import ConflictError, NotFoundError
from pivma.core.workflow import laboratory
from pivma.core.workflow.definition import (
    DEFAULT_ACTIVITY_TYPE,
    PER_LABORATORY,
    activities_by_key,
    compute_activity_due_date,
    resolve_activity_cargo,
    template_activity_data,
    template_payload,
)
from pivma.core.workflow.dependencies import dependency_satisfied
from pivma.core.workflow.handlers import handler_for, notifier
from pivma.core.workflow.states import (
    IMMUTABLE_PROCESS_STATUSES,
    IMMUTABLE_RUN_STATUSES,
    ActivityStatus,
    PhaseStatus,
    ProcessStatus,
    RunStatus,
    TaskStatus,
    transition,
)
from pivma.infra.db.models import (
    ActivityDependency,
    ActivityInstance,
    ActivityRun,
    AuditEvent,
    EvaluationRun,
    Phase,
    ProcessInstance,
    Task,
)

WAITING_PREDECESSORS = 'Aguardando atividades predecessoras.'
PROCESS_CANCELLED = 'Processo cancelado.'


def utc_now() -> datetime:
    return datetime.now(UTC)


async def lock_process(
    session: AsyncSession, process_id: UUID
) -> ProcessInstance:
    """Trava o processo: serializa as transições por laboratório (R12)."""
    process = await session.scalar(
        select(ProcessInstance)
        .where(ProcessInstance.id == process_id)
        .with_for_update()
        .execution_options(
            skip_soft_delete_filter=True, populate_existing=True
        )
    )
    if process is None:
        raise NotFoundError('Processo não encontrado.')
    return process


async def _create_phases_and_activities(
    session: AsyncSession,
    process_id: UUID,
    payload: dict[str, Any],
    actor_id: UUID,
) -> tuple[dict[str, ActivityInstance], dict[str, dict[str, Any]]]:
    activity_map: dict[str, ActivityInstance] = {}
    activity_meta: dict[str, dict[str, Any]] = {}

    for p_data in payload.get('phases', []):
        is_first = p_data.get('order_index') == 1
        phase = Phase(
            process_instance_id=process_id,
            key=p_data['key'],
            name=p_data['name'],
            order_index=p_data.get('order_index', 1),
            status=(
                PhaseStatus.IN_PROGRESS.value
                if is_first
                else PhaseStatus.NOT_STARTED.value
            ),
        )
        phase.set_creation_audit(actor_id)
        session.add(phase)
        await session.flush()

        for a_data in p_data.get('activities', []):
            act_key = a_data['key']
            act = ActivityInstance(
                process_instance_id=process_id,
                phase_id=phase.id,
                key=act_key,
                name=a_data['name'],
                order_index=a_data.get('order_index', 1),
                status=ActivityStatus.BLOCKED.value,
                blocked_reason=None,
                activity_type=a_data.get(
                    'activity_type', DEFAULT_ACTIVITY_TYPE
                ),
                execution_scope=a_data.get('execution_scope', 'process'),
                is_custody=bool(a_data.get('custody', False)),
            )
            act.set_creation_audit(actor_id)
            session.add(act)
            await session.flush()
            activity_map[act_key] = act
            activity_meta[act_key] = a_data

    return activity_map, activity_meta


async def _open_task(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    act: ActivityInstance,
    run: ActivityRun,
    a_data: dict[str, Any],
    title: str,
    actor_id: UUID | None,
    alert_actor_id: UUID | None,
    recipients_filter: Any = None,
) -> Task:
    """Tarefa da execução, sempre por cargo, e o alerta de tarefa aberta.

    Nunca vinculada à pessoa que disparou a abertura (Spec 018,
    FR-016/FR-017): `created_by` (AuditMixin) já registra quem criou.
    """
    task = Task(
        activity_run_id=run.id,
        title=title,
        assigned_role=resolve_activity_cargo(a_data),
        status=TaskStatus.READY.value,
        due_date=compute_activity_due_date(
            run_started_at=run.started_at,
            sla_hours=a_data.get('sla_hours'),
        ),
    )
    task.set_creation_audit(actor_id)
    session.add(task)
    await notifier().task_opened(
        session, task, alert_actor_id, recipients_filter=recipients_filter
    )
    await handler_for(act.activity_type).on_open(
        session, act, run, a_data, actor_id
    )
    return task


async def _open_first_activity(
    session: AsyncSession,
    act: ActivityInstance,
    a_data: dict[str, Any],
    actor_id: UUID,
) -> None:
    """Abre uma atividade sem pré-requisito na criação do processo.

    Diferente de `open_activity`, não mexe na fase: só a primeira fase nasce
    em andamento.
    """
    transition(act, ActivityStatus.IN_PROGRESS)
    act.blocked_reason = None

    run = ActivityRun(
        activity_instance_id=act.id,
        run_number=1,
        status=RunStatus.IN_PROGRESS.value,
        execution_reason='Submissão inicial',
    )
    run.set_creation_audit(actor_id)
    session.add(run)
    await session.flush()
    await _open_task(
        session, act, run, a_data, f'Preencher {act.name}', actor_id, actor_id
    )


async def instantiate(
    session: AsyncSession,
    process: ProcessInstance,
    payload: dict[str, Any],
    actor_id: UUID,
) -> None:
    """Cria fases, atividades e dependências; abre as sem dependência.

    A atividade que só abre por evento nasce bloqueada com o motivo do
    handler (revisão do retorno, Spec 030 R9; resolução de recebimento,
    Spec 040).
    """
    act_map, act_meta = await _create_phases_and_activities(
        session, process.id, payload, actor_id
    )
    for act_key, a_data in act_meta.items():
        act = act_map[act_key]
        deps = a_data.get('dependencies', [])
        event_reason = handler_for(act.activity_type).initial_blocked_reason
        if event_reason is not None:
            act.blocked_reason = event_reason
        elif not deps:
            await _open_first_activity(session, act, a_data, actor_id)
        else:
            act.blocked_reason = WAITING_PREDECESSORS
            for dep in deps:
                req_key = dep.get('required_activity_key')
                req_act = act_map.get(req_key) if req_key else None
                dep_row = ActivityDependency(
                    dependent_activity_id=act.id,
                    required_activity_id=req_act.id if req_act else None,
                    required_status=dep.get('required_status', 'COMPLETED'),
                    condition_type=dep.get(
                        'condition_type', 'ACTIVITY_COMPLETED'
                    ),
                )
                dep_row.set_creation_audit(actor_id)
                session.add(dep_row)
    await session.flush()


async def start_phase(
    session: AsyncSession, act: ActivityInstance, actor_id: UUID | None
) -> None:
    """Põe em andamento a fase de `act`, se ela ainda não começou."""
    phase = await session.get(Phase, act.phase_id)
    if phase is not None and phase.status == PhaseStatus.NOT_STARTED:
        transition(phase, PhaseStatus.IN_PROGRESS)
        phase.set_update_audit(actor_id)


async def open_activity(  # noqa: PLR0913
    session: AsyncSession,
    act: ActivityInstance,
    *,
    reason: str,
    actor_id: UUID | None,
    task_title: str | None = None,
    automatic: bool = False,
    a_data: dict[str, Any] | None = None,
    recipients_filter: Any = None,
) -> ActivityRun:
    """Abre uma atividade: execução nova, tarefa e alerta.

    `run_number` é o seguinte ao maior da atividade: uma atividade pode ser
    bloqueada e aberta mais de uma vez (ex. diligência de triagem, Issue
    #22), e cada ciclo tem a sua execução. `task_title` preserva um título
    de tarefa já em uso em vez de `act.name`. `automatic` marca a liberação
    feita pela pré-avaliação por IA: o alerta sai sem autor (Spec 047,
    research R5). `recipients_filter` vai sem leitura para a porta de
    alertas, que restringe os destinatários do aviso de tarefa aberta.
    """
    if a_data is None:
        a_data = await template_activity_data(
            session, act.process_instance_id, act.key
        )
    transition(act, ActivityStatus.IN_PROGRESS)
    act.blocked_reason = None
    act.set_update_audit(actor_id)
    await start_phase(session, act, actor_id)

    prev_run_numbers = (
        await session.scalars(
            select(ActivityRun.run_number).where(
                ActivityRun.activity_instance_id == act.id,
                ActivityRun.deleted_at.is_(None),
            )
        )
    ).all()
    run = ActivityRun(
        activity_instance_id=act.id,
        run_number=max(prev_run_numbers, default=0) + 1,
        status=RunStatus.IN_PROGRESS.value,
        execution_reason=reason,
    )
    run.set_creation_audit(actor_id)
    session.add(run)
    await session.flush()
    await _open_task(
        session,
        act,
        run,
        a_data,
        task_title or act.name,
        actor_id,
        None if automatic else actor_id,
        recipients_filter,
    )
    return run


async def complete_run(
    session: AsyncSession,
    run: ActivityRun,
    act: ActivityInstance,
    *,
    actor_id: UUID,
    complete_activity: bool = True,
) -> None:
    """Conclui a execução, as tarefas abertas dela e, por padrão, a
    atividade.

    Não libera os dependentes: nem toda conclusão avança no mesmo instante
    (ex. triagem rejeitada). Quem avança chama `advance_from`. Com
    `complete_activity=False`, a atividade fica como está, para quem a
    bloqueia em seguida com `block_activity` (research R5).
    """
    transition(run, RunStatus.COMPLETED)
    run.completed_at = utc_now()
    run.set_update_audit(actor_id)

    if complete_activity:
        transition(act, ActivityStatus.COMPLETED)
        act.set_update_audit(actor_id)

    for task in await session.scalars(
        select(Task).where(
            Task.activity_run_id == run.id,
            Task.deleted_at.is_(None),
            Task.status == TaskStatus.READY,
        )
    ):
        transition(task, TaskStatus.COMPLETED)
        task.completed_at = utc_now()
        task.set_update_audit(actor_id)


def block_activity(
    act: ActivityInstance, *, reason: str, actor_id: UUID | None
) -> None:
    """Bloqueia uma atividade em andamento até um evento a reabrir."""
    transition(act, ActivityStatus.BLOCKED)
    act.blocked_reason = reason
    act.set_update_audit(actor_id)


async def reopen_activity(  # noqa: PLR0913
    session: AsyncSession,
    act: ActivityInstance,
    *,
    reason: str,
    actor_id: UUID,
    a_data: dict[str, Any] | None = None,
    task_title: str | None = None,
) -> ActivityRun:
    """Reabre uma atividade concluída com uma execução nova."""
    if act.status != ActivityStatus.COMPLETED:
        raise ConflictError(
            f'Atividade {act.key!r} em {act.status!r} não pode ser reaberta.',
            code='invalid_transition',
        )
    return await open_activity(
        session,
        act,
        reason=reason,
        actor_id=actor_id,
        a_data=a_data,
        task_title=task_title,
    )


async def complete_phase(
    session: AsyncSession, act: ActivityInstance, *, actor_id: UUID
) -> None:
    """Conclui a fase de `act` (ex. triagem e homologação aprovadas)."""
    phase = await session.get(Phase, act.phase_id)
    if phase is not None:
        transition(phase, PhaseStatus.COMPLETED)
        phase.set_update_audit(actor_id)


async def close_run(
    session: AsyncSession,
    run: ActivityRun,
    status: RunStatus,
    actor_id: UUID | None,
) -> None:
    """Encerra a execução e cancela as tarefas abertas, sem tocar dados."""
    now = utc_now()
    transition(run, status)
    run.completed_at = run.completed_at or now
    run.set_update_audit(actor_id)
    for task in await session.scalars(
        select(Task).where(
            Task.activity_run_id == run.id,
            Task.deleted_at.is_(None),
            Task.status == TaskStatus.READY,
        )
    ):
        transition(task, TaskStatus.CANCELLED)
        task.completed_at = now
        task.set_update_audit(actor_id)


async def cancel_run(
    session: AsyncSession,
    run: ActivityRun,
    act: ActivityInstance,
    *,
    actor_id: UUID,
) -> None:
    """Cancela a execução aberta e as tarefas dela (research R4).

    Sem outra execução aberta, a atividade volta ao repouso: a que só abre
    por evento fica bloqueada com o motivo inicial; as demais ficam
    concluídas se já tiveram uma execução concluída.
    """
    await close_run(session, run, RunStatus.CANCELLED, actor_id)
    still_open = await session.scalar(
        select(ActivityRun.id).where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.id != run.id,
            ActivityRun.status == RunStatus.IN_PROGRESS,
            ActivityRun.deleted_at.is_(None),
        )
    )
    if still_open is not None:
        return
    rest = handler_for(act.activity_type).initial_blocked_reason
    if rest is not None:
        block_activity(act, reason=rest, actor_id=actor_id)
        return
    completed = await session.scalar(
        select(ActivityRun.id).where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.status == RunStatus.COMPLETED,
            ActivityRun.deleted_at.is_(None),
        )
    )
    if completed is not None:
        transition(act, ActivityStatus.COMPLETED)
        act.set_update_audit(actor_id)


async def advance_from(  # noqa: PLR0913
    session: AsyncSession,
    process: ProcessInstance,
    completed_act: ActivityInstance,
    *,
    actor_id: UUID | None,
    task_titles: Mapping[str, str] | None = None,
    automatic: bool = False,
) -> None:
    """Abre as atividades cuja dependência acabou de ser satisfeita.

    Lê as linhas de `ActivityDependency` gravadas na instanciação (Spec
    004). `task_titles` (chave = `activity_key`) preserva o título de
    tarefa de uma atividade que tinha caminho de abertura próprio antes da
    Issue #22 (ex. `triage_evaluation`).

    O dependente de escopo `process` é travado e relido antes de conferir
    as dependências (Spec 042, research R12).
    """
    dependencies = (
        await session.scalars(
            select(ActivityDependency).where(
                ActivityDependency.required_activity_id == completed_act.id,
                ActivityDependency.deleted_at.is_(None),
            )
        )
    ).all()
    if not dependencies:
        return

    a_by_key = activities_by_key(await template_payload(session, process))

    seen_dependent_ids: set[UUID] = set()
    for dependency in dependencies:
        if dependency.dependent_activity_id in seen_dependent_ids:
            continue
        seen_dependent_ids.add(dependency.dependent_activity_id)

        dependent_act = await session.get(
            ActivityInstance, dependency.dependent_activity_id
        )
        if (
            dependent_act is not None
            and dependent_act.execution_scope == PER_LABORATORY
        ):
            await laboratory.advance_activity(
                session,
                process,
                dependent_act,
                a_by_key.get(dependent_act.key, {}),
                actor_id,
                unblocked_by=completed_act.key,
            )
            continue
        if (
            dependent_act is None
            or dependent_act.status != ActivityStatus.BLOCKED
        ):
            continue
        # Trava e relê o dependente antes de conferir as dependências: se
        # os dois últimos pré-requisitos concluem ao mesmo tempo, a segunda
        # transação espera a primeira e enxerga a conclusão dela, em vez de
        # as duas deixarem o dependente bloqueado (Spec 042, research R12).
        dependent_act = await session.scalar(
            select(ActivityInstance)
            .where(ActivityInstance.id == dependent_act.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if dependent_act.status != ActivityStatus.BLOCKED:
            continue

        all_deps = (
            await session.scalars(
                select(ActivityDependency).where(
                    ActivityDependency.dependent_activity_id
                    == dependent_act.id,
                    ActivityDependency.deleted_at.is_(None),
                )
            )
        ).all()
        satisfied = all([
            await dependency_satisfied(session, d) for d in all_deps
        ])
        if not satisfied:
            continue

        run = await open_activity(
            session,
            dependent_act,
            reason=(
                'Fase liberada automaticamente após conclusão da '
                f'dependência {completed_act.key!r}.'
            ),
            actor_id=actor_id,
            task_title=(task_titles or {}).get(dependent_act.key),
            automatic=automatic,
            a_data=a_by_key.get(dependent_act.key, {}),
        )

        session.add(
            AuditEvent(
                process_instance_id=process.id,
                activity_run_id=run.id,
                user_id=actor_id,
                event_type='ACTIVITY_UNBLOCKED',
                context_data={
                    'activity_key': dependent_act.key,
                    'activity_type': dependent_act.activity_type,
                    'unblocked_by': completed_act.key,
                },
            )
        )


async def cancel_open_work(
    session: AsyncSession, process: ProcessInstance, *, actor_id: UUID
) -> dict[str, int]:
    """Cancela fases, atividades, execuções e tarefas não finais.

    Devolve a contagem do que mudou por tipo. Execuções em status imutável
    ficam como estão (Spec 036, R14).
    """
    counts = {
        'phases': 0,
        'activities': 0,
        'activity_runs': 0,
        'tasks': 0,
        'evaluation_runs': 0,
    }
    phases = list(
        await session.scalars(
            select(Phase).where(Phase.process_instance_id == process.id)
        )
    )
    for phase in phases:
        if phase.status not in {PhaseStatus.COMPLETED, PhaseStatus.CANCELLED}:
            transition(phase, PhaseStatus.CANCELLED)
            phase.set_update_audit(actor_id)
            counts['phases'] += 1

    activities = list(
        await session.scalars(
            select(ActivityInstance).where(
                ActivityInstance.process_instance_id == process.id
            )
        )
    )
    for activity in activities:
        if activity.status not in {
            ActivityStatus.COMPLETED,
            ActivityStatus.CANCELLED,
        }:
            transition(activity, ActivityStatus.CANCELLED)
            activity.blocked_reason = PROCESS_CANCELLED
            activity.set_update_audit(actor_id)
            counts['activities'] += 1

    activity_ids = [activity.id for activity in activities]
    runs = list(
        await session.scalars(
            select(ActivityRun).where(
                ActivityRun.activity_instance_id.in_(activity_ids)
            )
        )
    )
    for run in runs:
        if run.status not in IMMUTABLE_RUN_STATUSES:
            transition(run, RunStatus.CANCELLED)
            run.completed_at = run.completed_at or utc_now()
            run.set_update_audit(actor_id)
            counts['activity_runs'] += 1

    run_ids = [run.id for run in runs]
    tasks = list(
        await session.scalars(
            select(Task).where(Task.activity_run_id.in_(run_ids))
        )
    )
    for task in tasks:
        if task.status not in {TaskStatus.COMPLETED, TaskStatus.CANCELLED}:
            transition(task, TaskStatus.CANCELLED)
            task.completed_at = task.completed_at or utc_now()
            task.set_update_audit(actor_id)
            counts['tasks'] += 1

    evaluation_runs = list(
        await session.scalars(
            select(EvaluationRun).where(
                EvaluationRun.process_instance_id == process.id
            )
        )
    )
    for evaluation_run in evaluation_runs:
        if evaluation_run.status not in {
            'COMPLETED',
            'FAILED',
            'CANCELLED',
        }:
            evaluation_run.status = 'CANCELLED'
            evaluation_run.finished_at = (
                evaluation_run.finished_at or utc_now()
            )
            evaluation_run.set_update_audit(actor_id)
            counts['evaluation_runs'] += 1
    return counts


class Closure(StrEnum):
    """Como o processo se encerra; cada forma preserva o efeito de antes da
    Spec 059 nas fases e atividades (data-model, `close_process`)."""

    TRIAGE_REJECTED = 'TRIAGE_REJECTED'
    WITHDRAWN = 'WITHDRAWN'
    DELIBERATED = 'DELIBERATED'


async def _close_for_deliberation(
    session: AsyncSession, process: ProcessInstance, actor_id: UUID
) -> None:
    """Conclui as fases e cancela o que ainda estiver aberto.

    Pode sobrar aberta a resolução de um problema de recebimento de
    laboratório dispensado: ela é cancelada. As atividades bloqueadas
    ficam como estão.
    """
    open_runs = await session.execute(
        select(ActivityRun, ActivityInstance)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process.id,
            ActivityRun.status == RunStatus.IN_PROGRESS,
            ActivityRun.deleted_at.is_(None),
        )
    )
    for run, act in open_runs.all():
        await close_run(session, run, RunStatus.CANCELLED, actor_id)
        transition(act, ActivityStatus.CANCELLED)
        act.set_update_audit(actor_id)
    for phase in await session.scalars(
        select(Phase).where(
            Phase.process_instance_id == process.id,
            Phase.deleted_at.is_(None),
        )
    ):
        transition(phase, PhaseStatus.COMPLETED)
        phase.set_update_audit(actor_id)


async def close_process(
    session: AsyncSession,
    process: ProcessInstance,
    *,
    closure: Closure,
    reason: str,
    actor_id: UUID,
) -> dict[str, int] | None:
    """Encerra o processo (`CLOSED`) com o efeito de cada encerramento.

    - Rejeição na triagem e desistência: todo trabalho não concluído
      (fases, atividades, execuções e tarefas) é cancelado; devolve as
      contagens.
    - Deliberação final: as fases concluem e o que estiver aberto é
      cancelado.
    """
    counts = None
    if closure in {Closure.TRIAGE_REJECTED, Closure.WITHDRAWN}:
        counts = await cancel_open_work(session, process, actor_id=actor_id)
    elif closure == Closure.DELIBERATED:
        await _close_for_deliberation(session, process, actor_id)
    transition(process, ProcessStatus.CLOSED)
    process.closed_at = utc_now()
    process.closure_reason = reason
    process.set_update_audit(actor_id)
    return counts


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
