"""Revisão do retorno ao proponente (Spec 030, US4).

Quando a pré-avaliação por IA ou a triagem devolvem a submissão, o
proponente lê o retorno e escolhe: revisar a submissão, contestar a IA ou
desistir do processo. As três escolhas reaproveitam efeitos que já existiam
(reabrir a submissão, revisão direta e encerramento de pendências).
"""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from pivma.core.access.authorization import (
    PROPONENT_ROLE_KEY,
    AccessLevel,
    global_cargo_holder_ids,
    require_activity_access,
)
from pivma.core.errors import ConflictError, NotFoundError, ValidationError
from pivma.core.services.notifications import alerts
from pivma.core.services.notifications.preferences import (
    TASKS,
    EmailRecipients,
    email_recipients,
)
from pivma.core.services.submission import pre_evaluation
from pivma.core.workflow import engine
from pivma.core.workflow.engine import ensure_process_mutable
from pivma.core.workflow.states import STATUS_CLOSED, STATUS_OPEN
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    AuditEvent,
    Decision,
    ProcessInstance,
    Task,
    User,
)
from pivma.infra.notifications.channels import email_channel_available
from pivma.infra.notifications.outbox import (
    cancel_pending_notifications,
    enqueue_notification,
)
from pivma.infra.notifications.renderers import SUBMISSION_RETURNED_EMAIL
from pivma.infra.settings import Settings

CHOICE_REVISE = 'REVISE'
CHOICE_CONTEST_AI = 'CONTEST_AI'
CHOICE_WITHDRAW = 'WITHDRAW'


def available_choices(source: str) -> list[str]:
    if source == RETURN_SOURCE_AI:
        return [CHOICE_REVISE, CHOICE_CONTEST_AI, CHOICE_WITHDRAW]
    return [CHOICE_REVISE, CHOICE_WITHDRAW]


async def _review_activity(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    access: AccessLevel,
) -> ActivityInstance:
    act = await session.scalar(
        select(ActivityInstance)
        .join(
            ProcessInstance,
            ProcessInstance.id == ActivityInstance.process_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == RETURN_REVIEW_KEY,
            ActivityInstance.deleted_at.is_(None),
            ProcessInstance.deleted_at.is_(None),
        )
    )
    if act is None:
        raise NotFoundError('Revisão do retorno não encontrada.')
    await require_activity_access(session, user_id, act, access)
    return act


async def _open_run(
    session: AsyncSession, act: ActivityInstance, *, lock: bool = False
) -> ActivityRun | None:
    stmt = (
        select(ActivityRun)
        .where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.status == 'IN_PROGRESS',
            ActivityRun.deleted_at.is_(None),
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
        .options(selectinload(ActivityRun.tasks))
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(stmt)


async def get_open_return_review(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Conteúdo do retorno pendente (FR-037). Exige ver a atividade."""
    act = await _review_activity(session, process_id, user_id, 'view')
    run = await _open_run(session, act)
    if run is None:
        raise NotFoundError('Nenhum retorno pendente neste processo.')

    source = run.execution_reason
    ai_pre_evaluation = None
    triage_decision = None
    if source == RETURN_SOURCE_AI:
        ai_pre_evaluation = await pre_evaluation.get_pre_evaluation(
            session, process_id, None
        )
    else:
        decision = await session.scalar(
            select(Decision)
            .where(
                Decision.process_instance_id == process_id,
                Decision.outcome == 'NEEDS_REVISION',
                Decision.deleted_at.is_(None),
            )
            .order_by(Decision.decided_at.desc())
            .limit(1)
        )
        if decision is not None:
            triage_decision = {
                'outcome': decision.outcome,
                'justification': decision.justification,
                'decided_at': decision.decided_at,
            }

    due_dates = [t.due_date for t in run.tasks if t.due_date is not None]
    return {
        'run_number': run.run_number,
        'source': source,
        'opened_at': run.started_at,
        'due_date': min(due_dates) if due_dates else None,
        'available_choices': available_choices(source),
        'ai_pre_evaluation': ai_pre_evaluation,
        'triage_decision': triage_decision,
    }


async def decide_return_review(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    choice: str,
    justification: str | None,
) -> dict[str, Any]:
    """Registra a escolha do proponente e aplica o efeito (FR-039/FR-040)."""
    act = await _review_activity(session, process_id, user_id, 'edit')
    process = await ensure_process_mutable(session, process_id)

    run = await _open_run(session, act, lock=True)
    if run is None:
        raise ConflictError('Nenhum retorno pendente para decidir.')
    source = run.execution_reason
    if choice not in available_choices(source):
        raise ValidationError(
            f'Escolha {choice!r} não se aplica a um retorno de {source}.'
        )

    await engine.complete_run(
        session, run, act, actor_id=user_id, complete_activity=False
    )
    engine.block_activity(
        act, reason='Sem retorno pendente.', actor_id=user_id
    )
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='RETURN_REVIEW_DECIDED',
            context_data={
                'choice': choice,
                'source': source,
                'justification': justification,
                'run_number': run.run_number,
            },
        )
    )

    submission_run = None
    if choice == CHOICE_REVISE:
        submission_run = await _open_new_submission_run(
            session,
            process_id,
            reason=f'Revisão após retorno ({source})',
            task_title='Revisar e Ajustar Submissão da Proposta',
            user_id=user_id,
        )
    elif choice == CHOICE_CONTEST_AI:
        try:
            await pre_evaluation.request_direct_review(
                session, process_id, user_id, justification
            )
        except ConflictError:
            await session.rollback()
            raise
    else:
        counts = await engine.close_process(
            session,
            process,
            closure=engine.Closure.WITHDRAWN,
            reason=(
                'Desistência do proponente na revisão do retorno'
                + (f': {justification}' if justification else '.')
            ),
            actor_id=user_id,
        )
        session.add(
            AuditEvent(
                process_instance_id=process_id,
                user_id=user_id,
                event_type='PROCESS_WITHDRAWN',
                context_data={
                    'previous_status': STATUS_OPEN,
                    'result_status': STATUS_CLOSED,
                    'cancelled_counts': counts,
                },
            )
        )
        await alerts.alert_process(
            session,
            kind=alerts.PROCESS_WITHDRAWN,
            process=process,
            user_ids=await global_cargo_holder_ids(session, {'bracvam'})
            | await alerts.participant_user_ids(
                session,
                process_id,
                exclude_role_keys=['proponent'],
                effective=False,
            ),
            actor_id=user_id,
        )

    return {
        'choice': choice,
        'process_status': process.status,
        'submission_run': submission_run,
    }


# Revisão do retorno (Spec 030, US4): atividade do proponente aberta quando a
# pré-avaliação por IA ou a triagem devolvem a submissão.
RETURN_REVIEW_KEY = 'submission_return_review'
RETURN_REVIEW_ACTIVITY_TYPE = 'return_review'
RETURN_SOURCE_AI = 'AI_PRE_EVALUATION'
RETURN_SOURCE_TRIAGE = 'TRIAGE'
RETURN_EMAIL_CANCEL_REASON = 'return_review_cancelled'


async def cancel_return_emails(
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
    pré-avaliação por IA. O handler da submissão copia os valores da
    execução anterior. Não altera o estado da triagem nem do processo.
    """
    await ensure_process_mutable(session, process_id)
    sub_act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if sub_act is None:
        raise NotFoundError('Atividade de submissão não encontrada.')
    run = await engine.reopen_activity(
        session,
        sub_act,
        reason=reason,
        actor_id=user_id,
        task_title=task_title,
    )
    return run.run_number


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
    # Sem autor no alerta: os destinatários são proponentes, e a IA grava o
    # proponente como autor de auditoria (Spec 047, research R5).
    emails, wants = await _return_email_recipients(session, process_id)
    run = await engine.open_activity(
        session,
        act,
        reason=source,
        actor_id=user_id,
        task_title='Revisar o retorno da submissão',
        automatic=True,
        recipients_filter=wants,
    )
    task = await session.scalar(
        select(Task).where(Task.activity_run_id == run.id)
    )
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
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    if not runs:
        return False
    for run in runs:
        await engine.cancel_run(session, run, act, actor_id=user_id)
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
    return True
