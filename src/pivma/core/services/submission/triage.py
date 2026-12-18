"""Triagem da submissão: pareceres por campo e decisão (Spec 059)."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from pivma.core.access.authorization import (
    PROPONENT_ROLE_KEY,
    has_current_conflict,
    require_activity_access,
)
from pivma.core.errors import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from pivma.core.services.notifications import alerts
from pivma.core.services.processes.forms import get_current_form_instance
from pivma.core.services.submission.return_review import (
    RETURN_SOURCE_TRIAGE,
    open_return_review,
)
from pivma.core.services.submission.submission import (
    latest_submission_run_number,
)
from pivma.core.workflow import engine
from pivma.core.workflow.engine import (
    advance_from,
    complete_run,
    ensure_process_mutable,
    utc_now,
)
from pivma.core.workflow.states import STATUS_OPEN
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    AuditEvent,
    Decision,
    FieldReview,
    ProcessInstance,
)


async def _guard_against_current_conflict(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> None:
    if await has_current_conflict(session, user_id, process_id):
        raise AuthorizationError(
            'Usuário com conflito de interesse vigente neste processo.'
        )


@dataclass
class TriageContext:
    process: ProcessInstance
    triage_act: ActivityInstance
    triage_run: ActivityRun
    justification: str
    user_id: UUID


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


async def _handle_needs_revision(
    session: AsyncSession, ctx: TriageContext
) -> int:
    # `new_run_number` do evento é a execução da submissão que abrirá se o
    # proponente escolher revisar; é o que projeta as versões devolvidas.
    next_run_number = (
        await latest_submission_run_number(session, ctx.process.id) + 1
    )
    review_run_number = await open_return_review(
        session,
        ctx.process.id,
        source=RETURN_SOURCE_TRIAGE,
        user_id=ctx.user_id,
    )

    engine.block_activity(
        ctx.triage_act,
        reason='Aguardando o retorno do proponente.',
        actor_id=ctx.user_id,
    )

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
    await engine.complete_phase(session, ctx.triage_act, actor_id=ctx.user_id)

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
    await engine.close_process(
        session,
        ctx.process,
        closure=engine.Closure.TRIAGE_REJECTED,
        reason=f'Rejeitado na triagem: {ctx.justification}',
        actor_id=ctx.user_id,
    )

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

    # O pedido de revisão bloqueia a triagem em vez de concluí-la (R5).
    await complete_run(
        session,
        triage_run,
        triage_act,
        actor_id=user_id,
        complete_activity=outcome != 'NEEDS_REVISION',
    )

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
