"""Casos de uso das execuções por laboratório (Spec 036, Spec 037).

Dispensa, reabertura e conclusão, com as checagens e os alertas. A
mecânica das execuções fica em `core/workflow/laboratory.py`. Sem commit.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import is_process_manager
from pivma.core.errors import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from pivma.core.process_engine import (
    LABORATORY_RUN_NOT_FOUND,
    ensure_process_mutable,
    process_visibility_clause,
    require_activity_access,
    require_laboratory_run_access,
)
from pivma.core.references import laboratory_refs, user_refs
from pivma.core.schemas.common import PhaseRef
from pivma.core.schemas.execution import (
    LaboratoryRunReopened,
    LaboratoryWaiverPublic,
)
from pivma.core.services.notifications import alerts
from pivma.core.workflow import laboratory
from pivma.core.workflow.definition import (
    PER_LABORATORY,
    SAMPLE_DEFINITION_ACTIVITY_TYPE,
    template_activity_data,
)
from pivma.core.workflow.engine import lock_process
from pivma.core.workflow.states import ActivityStatus, RunStatus
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    AuditEvent,
    Laboratory,
    LaboratoryWaiver,
    Phase,
    ProcessInstance,
)


async def waive_laboratory(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process_id: UUID,
    phase_key: str,
    laboratory_id: UUID,
    reason: str,
    user_id: UUID,
) -> tuple[LaboratoryWaiver, list[str]]:
    """Dispensa o laboratório na fase (R9). Sem autorização e sem commit.

    Exige as amostras congeladas (FR-017a). Marca como dispensadas as
    execuções abertas ou bloqueadas do laboratório nas atividades por
    laboratório da fase, fora da custódia (FR-018), e devolve as chaves
    dessas atividades na ordem da fase.
    """
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    phase = await session.scalar(
        select(Phase).where(
            Phase.process_instance_id == process_id,
            Phase.key == phase_key,
            Phase.deleted_at.is_(None),
        )
    )
    if phase is None:
        raise NotFoundError(f'Fase {phase_key!r} não encontrada.')
    sample_status = await session.scalar(
        select(ActivityInstance.status).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.activity_type == SAMPLE_DEFINITION_ACTIVITY_TYPE,
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if sample_status != ActivityStatus.COMPLETED:
        raise ConflictError(
            'Não é permitido registrar dispensa de ensaio antes do '
            'congelamento e expedição das amostras.',
            code='sample_definition_not_frozen',
        )
    if laboratory_id not in await laboratory.frozen_laboratory_ids(
        session, process_id
    ):
        raise ValidationError(
            'O laboratório não está no conjunto congelado do processo.',
            code='laboratory_not_frozen',
        )
    if await laboratory.laboratory_waived(session, phase.id, laboratory_id):
        raise ConflictError(
            'O laboratório já foi dispensado nesta fase.',
            code='already_waived',
        )
    waiver = LaboratoryWaiver(
        process_instance_id=process_id,
        phase_id=phase.id,
        laboratory_id=laboratory_id,
        reason=reason,
    )
    waiver.set_creation_audit(user_id)
    session.add(waiver)
    await session.flush()

    acts = (
        await session.scalars(
            select(ActivityInstance)
            .where(
                ActivityInstance.phase_id == phase.id,
                ActivityInstance.execution_scope == PER_LABORATORY,
                ActivityInstance.is_custody.is_(False),
                ActivityInstance.deleted_at.is_(None),
            )
            .order_by(ActivityInstance.order_index, ActivityInstance.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    context = {
        'phase_key': phase.key,
        'laboratory_id': str(laboratory_id),
        'reason': reason,
    }
    waived_keys = []
    for act in acts:
        run = await laboratory.current_run(session, act.id, laboratory_id)
        if run is None or run.status not in {
            RunStatus.IN_PROGRESS,
            RunStatus.BLOCKED,
        }:
            continue
        a_data = await template_activity_data(session, process_id, act.key)
        await laboratory.waive_run(session, act, a_data, run, user_id)
        waived_keys.append(act.key)
        session.add(
            AuditEvent(
                process_instance_id=process_id,
                activity_run_id=run.id,
                user_id=user_id,
                event_type='LABORATORY_WAIVED',
                context_data={**context, 'activity_key': act.key},
            )
        )
    if not waived_keys:
        session.add(
            AuditEvent(
                process_instance_id=process_id,
                user_id=user_id,
                event_type='LABORATORY_WAIVED',
                context_data=context,
            )
        )
    # Um alert por dispensa, para os designados do laboratório (Spec 047).
    lab = await session.get(Laboratory, laboratory_id)
    await alerts.alert_process(
        session,
        kind=alerts.LABORATORY_RUN_WAIVED,
        process=process,
        user_ids=await alerts.participant_user_ids(
            session,
            process_id,
            role_keys=['participating_laboratory'],
            laboratory_id=laboratory_id,
        ),
        actor_id=user_id,
        params={'phase_name': phase.name, 'laboratory_name': lab.name},
    )
    for act in acts:
        await laboratory.unblock_laboratory(
            session, process, act, laboratory_id, user_id
        )
        await laboratory.refresh_activity(session, process, act, user_id)
    return waiver, waived_keys


async def _activity_by_key(
    session: AsyncSession, process_id: UUID, activity_key: str
) -> ActivityInstance:
    act = await session.scalar(
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == activity_key,
            ActivityInstance.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if act is None:
        raise NotFoundError(f'Atividade {activity_key!r} não encontrada.')
    return act


async def reopen_laboratory_run(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    laboratory_id: UUID,
    reason: str,
    user_id: UUID,
) -> tuple[ActivityRun, list[str]]:
    """Reabre a execução de um laboratório (R10). Sem autorização e commit.

    A execução vigente concluída vira `SUPERSEDED`, com os dados intactos
    (FR-024), e uma nova abre com o número seguinte (FR-023). Devolve a
    nova execução e as atividades que voltaram a ficar bloqueadas.
    """
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    act = await _activity_by_key(session, process_id, activity_key)
    if act.execution_scope != PER_LABORATORY:
        raise ConflictError(
            f'Atividade {activity_key!r} não é executada por laboratório.'
        )
    if not act.is_custody and await laboratory.laboratory_waived(
        session, act.phase_id, laboratory_id
    ):
        raise ConflictError(
            'O laboratório foi dispensado nesta fase.',
            code='laboratory_waived',
        )
    previous = await laboratory.current_run(session, act.id, laboratory_id)
    if previous is None or previous.status != RunStatus.COMPLETED:
        raise ConflictError(
            'Só a execução concluída do laboratório pode ser reaberta.'
        )
    run, reblocked = await laboratory.reopen_run(
        session, process, act, previous, reason, user_id
    )
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='LABORATORY_RUN_REOPENED',
            context_data={
                'activity_key': act.key,
                'laboratory_id': str(laboratory_id),
                'previous_run_number': previous.run_number,
                'run_number': run.run_number,
                'reason': reason,
                'reblocked_activity_keys': reblocked,
            },
        )
    )
    return run, reblocked


async def finish_laboratory_run(
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    run: ActivityRun,
    user_id: UUID,
) -> None:
    """Avisa a gestão e conclui a execução em andamento do laboratório.

    Sem checagem de acesso: quem chama já decidiu que pode.
    """
    lab = await session.get(Laboratory, run.laboratory_id)
    await alerts.alert_process(
        session,
        kind=alerts.LABORATORY_RUN_COMPLETED,
        process=process,
        user_ids=await alerts.participant_user_ids(
            session, process.id, role_keys=['group_manager', 'study_manager']
        ),
        actor_id=user_id,
        params={'activity_name': act.name, 'laboratory_name': lab.name},
    )
    await laboratory.finish_run(session, process, act, run, user_id)


async def complete_laboratory_run(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    laboratory_id: UUID,
    user_id: UUID,
) -> ActivityRun:
    """Conclui a execução vigente de um laboratório (R7). Sem commit.

    Os serviços de cada atividade chamam esta função depois de gravar os
    dados dela.
    """
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    act = await _activity_by_key(session, process_id, activity_key)
    await require_activity_access(session, user_id, act, 'edit')
    if act.execution_scope != PER_LABORATORY:
        raise ConflictError(
            f'Atividade {activity_key!r} não é executada por laboratório.'
        )
    run = await laboratory.current_run(session, act.id, laboratory_id)
    if run is None:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    await require_laboratory_run_access(session, user_id, act, run)
    if run.status != RunStatus.IN_PROGRESS:
        raise ConflictError(
            f'Execução do laboratório em status {run.status!r} não pode ser '
            'concluída.'
        )
    await finish_laboratory_run(session, process, act, run, user_id)
    return run


async def require_process_manager(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> None:
    """404 sem visão do processo; 403 sem ser gestor dele (FR-017, FR-022)."""
    stmt = select(ProcessInstance.id).where(ProcessInstance.id == process_id)
    visibility = await process_visibility_clause(session, user_id)
    if visibility is not None:
        stmt = stmt.where(visibility)
    if await session.scalar(stmt) is None:
        raise NotFoundError('Processo não encontrado.')
    if not await is_process_manager(session, user_id, process_id):
        raise AuthorizationError('Só o gestor do processo pode fazer isso.')


async def waiver_public(
    session: AsyncSession,
    process_id: UUID,
    waiver: LaboratoryWaiver,
    waived_keys: list[str],
    actor_id: UUID,
) -> LaboratoryWaiverPublic:
    phase = await session.get(Phase, waiver.phase_id)
    lab = (await laboratory_refs(session, [waiver.laboratory_id]))[
        waiver.laboratory_id
    ]
    author = (await user_refs(session, [actor_id]))[actor_id]
    return LaboratoryWaiverPublic(
        id=waiver.id,
        process_id=process_id,
        phase=PhaseRef(key=phase.key, order=phase.order_index),
        laboratory=lab,
        reason=waiver.reason,
        waived_by=author,
        created_at=waiver.created_at,
        waived_activity_keys=waived_keys,
    )


async def reopened_public(
    session: AsyncSession,
    activity_key: str,
    laboratory_id: UUID,
    run: ActivityRun,
    reblocked: list[str],
) -> LaboratoryRunReopened:
    act_status = await session.scalar(
        select(ActivityInstance.status).where(
            ActivityInstance.id == run.activity_instance_id
        )
    )
    lab = (await laboratory_refs(session, [laboratory_id]))[laboratory_id]
    return LaboratoryRunReopened(
        activity_key=activity_key,
        laboratory=lab,
        previous_run_number=run.run_number - 1,
        run_number=run.run_number,
        activity_status=act_status,
        reblocked_activity_keys=reblocked,
    )
