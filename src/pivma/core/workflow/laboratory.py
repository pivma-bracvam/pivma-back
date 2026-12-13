"""Execuções por laboratório (Spec 036): uma por laboratório congelado.

Só a mecânica: abrir, desbloquear, dispensar, concluir, reabrir e
rebloquear. Permissão e alertas ficam em
`core/services/execution/laboratory_runs.py`.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.errors import ConflictError
from pivma.core.workflow import engine
from pivma.core.workflow.definition import (
    PER_LABORATORY,
    compute_activity_due_date,
    resolve_activity_cargo,
    template_activity_data,
)
from pivma.core.workflow.dependencies import (
    activity_dependencies,
    all_dependents,
)
from pivma.core.workflow.handlers import handler_for, notifier
from pivma.core.workflow.states import (
    RESOLVED_RUN_STATUSES,
    ActivityStatus,
    RunStatus,
    TaskStatus,
    transition,
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    AuditEvent,
    BlindSampleCode,
    Laboratory,
    LaboratoryWaiver,
    ProcessInstance,
    Task,
)

REBLOCKED_REASON = 'Aguardando a nova execução de um laboratório.'


async def frozen_laboratory_ids(
    session: AsyncSession, process_id: UUID
) -> list[UUID]:
    """Laboratórios congelados: os dos códigos cegos ativos (R3).

    Inclui laboratório inativado depois do congelamento: a execução dele
    continua (Edge Cases).
    """
    return list(
        await session.scalars(
            select(Laboratory.id)
            .where(
                Laboratory.id.in_(
                    select(BlindSampleCode.laboratory_id).where(
                        BlindSampleCode.process_instance_id == process_id,
                        BlindSampleCode.deleted_at.is_(None),
                    )
                )
            )
            .order_by(Laboratory.name, Laboratory.id)
            .execution_options(skip_soft_delete_filter=True)
        )
    )


async def current_run(
    session: AsyncSession, act_id: UUID, laboratory_id: UUID
) -> ActivityRun | None:
    """Execução vigente do laboratório: a de maior número (R4)."""
    return await session.scalar(
        select(ActivityRun)
        .where(
            ActivityRun.activity_instance_id == act_id,
            ActivityRun.laboratory_id == laboratory_id,
            ActivityRun.deleted_at.is_(None),
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def laboratory_waived(
    session: AsyncSession, phase_id: UUID, laboratory_id: UUID
) -> bool:
    return (
        await session.scalar(
            select(LaboratoryWaiver.id).where(
                LaboratoryWaiver.phase_id == phase_id,
                LaboratoryWaiver.laboratory_id == laboratory_id,
                LaboratoryWaiver.deleted_at.is_(None),
            )
        )
        is not None
    )


async def _activity_activatable(
    session: AsyncSession, act: ActivityInstance
) -> bool:
    """FR-004a: dependências únicas satisfeitas e por laboratório ativadas."""
    for dep, required in await activity_dependencies(session, act):
        if required.execution_scope == PER_LABORATORY:
            if required.status == ActivityStatus.BLOCKED:
                return False
        elif required.status != dep.required_status:
            return False
    return True


async def _dependencies_resolved(
    session: AsyncSession, act: ActivityInstance, laboratory_id: UUID
) -> bool:
    """Dependências resolvidas para o laboratório (R6, FR-011)."""
    for dep, required in await activity_dependencies(session, act):
        if required.execution_scope == PER_LABORATORY:
            run = await current_run(session, required.id, laboratory_id)
            if run is None or run.status not in RESOLVED_RUN_STATUSES:
                return False
        elif required.status != dep.required_status:
            return False
    return True


async def start_run(
    session: AsyncSession,
    act: ActivityInstance,
    a_data: dict[str, Any],
    run: ActivityRun,
    actor_id: UUID,
) -> None:
    """Põe a execução em andamento, com tarefa e formulário (FR-004).

    O início conta do momento em que o laboratório pode agir, não da
    criação da execução bloqueada: o prazo da tarefa deriva dele (FR-011).
    """
    transition(run, RunStatus.IN_PROGRESS)
    run.started_at = datetime.utcnow()
    run.set_update_audit(actor_id)
    task = Task(
        activity_run_id=run.id,
        title=act.name,
        assigned_role=resolve_activity_cargo(a_data),
        status=TaskStatus.READY.value,
        due_date=compute_activity_due_date(
            run_started_at=run.started_at,
            sla_hours=a_data.get('sla_hours'),
        ),
    )
    task.set_creation_audit(actor_id)
    session.add(task)
    await notifier().task_opened(session, task, actor_id)
    await handler_for(act.activity_type).on_open(
        session, act, run, a_data, actor_id
    )


async def new_run(
    session: AsyncSession,
    act: ActivityInstance,
    laboratory_id: UUID,
    actor_id: UUID,
    reason: str,
) -> ActivityRun:
    """Execução nova e bloqueada, com o número seguinte do laboratório."""
    previous = await current_run(session, act.id, laboratory_id)
    run = ActivityRun(
        activity_instance_id=act.id,
        run_number=(previous.run_number if previous else 0) + 1,
        status=RunStatus.BLOCKED.value,
        execution_reason=reason,
        laboratory_id=laboratory_id,
    )
    run.set_creation_audit(actor_id)
    session.add(run)
    await session.flush()
    return run


async def waive_run(
    session: AsyncSession,
    act: ActivityInstance,
    a_data: dict[str, Any],
    run: ActivityRun,
    actor_id: UUID,
) -> None:
    """Marca a execução como dispensada (FR-007, FR-018).

    Toda execução dispensada tem uma tarefa cancelada: as abertas são
    canceladas e a execução bloqueada, que não tinha tarefa, ganha uma.
    """
    now = engine.utc_now()
    transition(run, RunStatus.WAIVED)
    run.completed_at = now
    run.set_update_audit(actor_id)
    tasks = (
        await session.scalars(
            select(Task).where(
                Task.activity_run_id == run.id, Task.deleted_at.is_(None)
            )
        )
    ).all()
    for task in tasks:
        if task.status == TaskStatus.READY:
            transition(task, TaskStatus.CANCELLED)
            task.completed_at = now
            task.set_update_audit(actor_id)
    if not tasks:
        task = Task(
            activity_run_id=run.id,
            title=act.name,
            assigned_role=resolve_activity_cargo(a_data),
            status=TaskStatus.CANCELLED.value,
            completed_at=now,
        )
        task.set_creation_audit(actor_id)
        session.add(task)


async def _try_start_run(
    session: AsyncSession,
    act: ActivityInstance,
    a_data: dict[str, Any],
    laboratory_id: UUID,
    actor_id: UUID,
) -> bool:
    """Desbloqueia a execução vigente do laboratório se a cadeia permitir.

    Laboratório dispensado na fase, fora da custódia, tem a execução
    dispensada (FR-007). Devolve `True` quando a execução passou a
    resolvida, o que pode destravar os dependentes por laboratório.
    """
    run = await current_run(session, act.id, laboratory_id)
    if run is None or run.status != RunStatus.BLOCKED:
        return False
    if not act.is_custody and await laboratory_waived(
        session, act.phase_id, laboratory_id
    ):
        await waive_run(session, act, a_data, run, actor_id)
        return True
    if not await _dependencies_resolved(session, act, laboratory_id):
        return False
    await start_run(session, act, a_data, run, actor_id)
    return False


async def refresh_activity(
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    actor_id: UUID,
) -> None:
    """Status agregado contra a lista congelada (R5, FR-013).

    `COMPLETED` se e somente se todo laboratório congelado tem execução
    vigente concluída ou dispensada. Ao concluir, destrava os dependentes.
    """
    if act.status == ActivityStatus.BLOCKED:
        return
    resolved = True
    for laboratory_id in await frozen_laboratory_ids(session, process.id):
        run = await current_run(session, act.id, laboratory_id)
        if run is None or run.status not in RESOLVED_RUN_STATUSES:
            resolved = False
            break
    status = (
        ActivityStatus.COMPLETED if resolved else ActivityStatus.IN_PROGRESS
    )
    if status == act.status:
        return
    transition(act, status)
    act.set_update_audit(actor_id)
    if status == ActivityStatus.COMPLETED:
        await engine.advance_from(session, process, act, actor_id=actor_id)


async def _laboratory_dependents(
    session: AsyncSession, act: ActivityInstance
) -> list[ActivityInstance]:
    return [
        dependent
        for dependent in await all_dependents(session, act)
        if dependent.execution_scope == PER_LABORATORY
    ]


async def _activate(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    a_data: dict[str, Any],
    actor_id: UUID,
    unblocked_by: str,
) -> None:
    """Ativa a atividade com uma execução por laboratório congelado (R6).

    A execução nasce em andamento quando as dependências do laboratório
    estão resolvidas, senão bloqueada e sem tarefa (FR-004). Ativa em
    cascata os dependentes por laboratório (FR-004a).
    """
    lab_ids = await frozen_laboratory_ids(session, process.id)
    if not lab_ids:
        raise ConflictError(
            'O processo não tem laboratório no conjunto congelado.',
            code='no_frozen_laboratories',
        )
    transition(act, ActivityStatus.IN_PROGRESS)
    act.blocked_reason = None
    act.set_update_audit(actor_id)
    await engine.start_phase(session, act, actor_id)
    reason = f'Ativação após a dependência {unblocked_by!r}.'
    for laboratory_id in lab_ids:
        await new_run(session, act, laboratory_id, actor_id, reason)
        await _try_start_run(session, act, a_data, laboratory_id, actor_id)
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=actor_id,
            event_type='ACTIVITY_UNBLOCKED',
            context_data={
                'activity_key': act.key,
                'activity_type': act.activity_type,
                'unblocked_by': unblocked_by,
            },
        )
    )
    for dependent in await _laboratory_dependents(session, act):
        await advance_activity(
            session,
            process,
            dependent,
            await template_activity_data(session, process.id, dependent.key),
            actor_id,
            unblocked_by=act.key,
        )
    await refresh_activity(session, process, act, actor_id)


async def advance_activity(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    a_data: dict[str, Any],
    actor_id: UUID,
    unblocked_by: str,
) -> None:
    """Ativa a atividade por laboratório, ou desbloqueia as execuções dela.

    Já ativada, roda o desbloqueio para cada laboratório: uma dependência
    de atividade única pode ter voltado a ser satisfeita depois de uma
    reabertura (R6).
    """
    if act.status == ActivityStatus.BLOCKED:
        if await _activity_activatable(session, act):
            await _activate(
                session, process, act, a_data, actor_id, unblocked_by
            )
        return
    for laboratory_id in await frozen_laboratory_ids(session, process.id):
        resolved = await _try_start_run(
            session, act, a_data, laboratory_id, actor_id
        )
        if resolved:
            await unblock_laboratory(
                session, process, act, laboratory_id, actor_id
            )
    await refresh_activity(session, process, act, actor_id)


async def unblock_laboratory(
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    laboratory_id: UUID,
    actor_id: UUID,
) -> None:
    """Desbloqueia a cadeia do laboratório nos dependentes de `act` (R6)."""
    for dependent in await _laboratory_dependents(session, act):
        if dependent.status == ActivityStatus.BLOCKED:
            continue
        a_data = await template_activity_data(
            session, process.id, dependent.key
        )
        resolved = await _try_start_run(
            session, dependent, a_data, laboratory_id, actor_id
        )
        if resolved:
            await unblock_laboratory(
                session, process, dependent, laboratory_id, actor_id
            )
        await refresh_activity(session, process, dependent, actor_id)


async def close_open_run(
    session: AsyncSession, run: ActivityRun, status: str, actor_id: UUID
) -> None:
    """Encerra a execução e cancela as tarefas abertas, sem tocar dados."""
    now = engine.utc_now()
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


async def reblock_dependents(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    laboratory_id: UUID | None,
    actor_id: UUID,
    reblocked: list[str],
) -> None:
    """Volta a bloquear, em cadeia, o que dependia de `act` (R10, FR-025).

    Por laboratório: só a cadeia do laboratório (ou de todos, quando vem de
    uma atividade única); a execução vigente aberta é cancelada, a
    concluída é substituída, e uma nova bloqueada toma o lugar. Atividade
    única: volta a `BLOCKED` e a execução aberta é cancelada.
    """
    for dependent in await all_dependents(session, act):
        if dependent.execution_scope == PER_LABORATORY:
            if dependent.status == ActivityStatus.BLOCKED:
                continue
            lab_ids = (
                [laboratory_id]
                if laboratory_id is not None
                else await frozen_laboratory_ids(session, process.id)
            )
            changed = False
            for lab_id in lab_ids:
                run = await current_run(session, dependent.id, lab_id)
                if run is None or run.status not in {
                    RunStatus.IN_PROGRESS,
                    RunStatus.COMPLETED,
                }:
                    continue
                await close_open_run(
                    session,
                    run,
                    RunStatus.SUPERSEDED
                    if run.status == RunStatus.COMPLETED
                    else RunStatus.CANCELLED,
                    actor_id,
                )
                await new_run(
                    session, dependent, lab_id, actor_id, REBLOCKED_REASON
                )
                changed = True
                await reblock_dependents(
                    session, process, dependent, lab_id, actor_id, reblocked
                )
            if changed:
                if dependent.key not in reblocked:
                    reblocked.append(dependent.key)
                await refresh_activity(session, process, dependent, actor_id)
        elif dependent.status in {
            ActivityStatus.IN_PROGRESS,
            ActivityStatus.COMPLETED,
        }:
            transition(dependent, ActivityStatus.BLOCKED)
            dependent.blocked_reason = REBLOCKED_REASON
            dependent.set_update_audit(actor_id)
            for run in await session.scalars(
                select(ActivityRun).where(
                    ActivityRun.activity_instance_id == dependent.id,
                    ActivityRun.deleted_at.is_(None),
                    ActivityRun.status == RunStatus.IN_PROGRESS,
                )
            ):
                await close_open_run(
                    session, run, RunStatus.CANCELLED, actor_id
                )
            if dependent.key not in reblocked:
                reblocked.append(dependent.key)
            await reblock_dependents(
                session, process, dependent, None, actor_id, reblocked
            )


async def reopen_run(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    previous: ActivityRun,
    reason: str,
    actor_id: UUID,
) -> tuple[ActivityRun, list[str]]:
    """Substitui a execução concluída por uma nova e rebloqueia a cadeia.

    A execução anterior vira `SUPERSEDED` com os dados intactos (FR-024) e
    a nova abre com o número seguinte (FR-023). Devolve a nova execução e
    as atividades que voltaram a ficar bloqueadas.
    """
    laboratory_id = previous.laboratory_id
    transition(previous, RunStatus.SUPERSEDED)
    previous.set_update_audit(actor_id)
    run = await new_run(session, act, laboratory_id, actor_id, reason)
    a_data = await template_activity_data(session, process.id, act.key)
    await start_run(session, act, a_data, run, actor_id)
    transition(act, ActivityStatus.IN_PROGRESS)
    act.set_update_audit(actor_id)
    reblocked: list[str] = []
    await reblock_dependents(
        session, process, act, laboratory_id, actor_id, reblocked
    )
    return run, reblocked


async def finish_run(
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    run: ActivityRun,
    actor_id: UUID,
) -> None:
    """Conclui a execução em andamento e destrava a cadeia do laboratório.

    Sem checagem de acesso nem alerta: quem chama já decidiu que pode
    (Spec 040, R3: o aceite com ressalva do Grupo de Seleção fecha o lote
    do laboratório).
    """
    laboratory_id = run.laboratory_id
    now = engine.utc_now()
    transition(run, RunStatus.COMPLETED)
    run.completed_at = now
    run.set_update_audit(actor_id)
    for task in await session.scalars(
        select(Task).where(
            Task.activity_run_id == run.id, Task.deleted_at.is_(None)
        )
    ):
        transition(task, TaskStatus.COMPLETED)
        task.completed_at = now
        task.set_update_audit(actor_id)
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            activity_run_id=run.id,
            user_id=actor_id,
            event_type='LABORATORY_RUN_COMPLETED',
            context_data={
                'activity_key': act.key,
                'laboratory_id': str(laboratory_id),
                'run_number': run.run_number,
            },
        )
    )
    await unblock_laboratory(session, process, act, laboratory_id, actor_id)
    await refresh_activity(session, process, act, actor_id)
