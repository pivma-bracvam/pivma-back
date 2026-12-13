"""Consolidação técnica do Grupo Gestor (Spec 057; issue #33).

Depois que a avaliação do Comitê ad hoc encerra, o Grupo Gestor compara os
pareceres num painel, salva o rascunho da síntese e a envia. O envio conclui
a atividade `technical_consolidation`. Enquanto ela está aberta, o Grupo
Gestor pede esclarecimentos a participantes.

Acesso pela matriz: quem não vê a atividade recebe `404`; quem vê e não
edita, `403`. As escritas travam o processo antes de gravar qualquer linha e
conferem de novo o acesso e a execução sob a trava (research R9). Nenhuma
função comita: o router comita.
"""

from collections import Counter
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.access.authorization import process_cargos_scope, user_cargos
from pivma.core.errors import AuthorizationError, ConflictError, NotFoundError
from pivma.core.listing import paginate_query
from pivma.core.process_engine import (  # noqa: PLC2701
    _advance_dependent_activities,
    _complete_activity_run,
    _lock_process,
    ensure_process_mutable,
    require_activity_access,
    utc_now,
)
from pivma.core.references import laboratory_refs, user_refs
from pivma.core.services.conclusion.adhoc_evaluation import (
    ACTIVITY_KEY as EVALUATION_KEY,
)
from pivma.core.services.conclusion.adhoc_evaluation import (
    DRAFT,
    EVALUATOR_ROLE,
    LABORATORY,
    SUBMITTED,
    _activity,  # noqa: PLC2701
    _current_run,  # noqa: PLC2701
    _effective_evaluators,  # noqa: PLC2701
    _event,  # noqa: PLC2701
    _labels,  # noqa: PLC2701
    _state_of,  # noqa: PLC2701
    _submitted,  # noqa: PLC2701
    laboratory_label,
    list_opinions,
)
from pivma.core.services.notifications import alerts
from pivma.core.services.samples.definition import SampleValidationError
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    ClarificationRequest,
    ProcessInstance,
    TechnicalConsolidation,
    User,
)
from pivma.infra.notifications.channels import email_channel_available
from pivma.infra.notifications.outbox import enqueue_notification
from pivma.infra.notifications.renderers import CLARIFICATION_REQUESTED_EMAIL
from pivma.infra.settings import Settings

ACTIVITY_KEY = 'technical_consolidation'
ACTIVITY_NOT_FOUND = f'Atividade {ACTIVITY_KEY!r} não encontrada.'
TEXT_FIELDS = ('divergences', 'limitations', 'complementary_requests')
REQUIRED_FIELDS = ('divergences', 'limitations')
GROUP_MANAGER_ROLE = 'group_manager'
CLARIFICATION_SUBJECT = 'clarification_request'
CLASSIFICATIONS = ('favorable', 'unfavorable', 'needs_adjustments')


# ---------------------------------------------------------------------------
# Acesso e execução
# ---------------------------------------------------------------------------


async def _viewer(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityInstance, set[str]]:
    """Atividade e cargos de quem a vê pela matriz; senão, 404.

    O parecerista ad hoc com perfil que dá a leitura recebe 403: o painel
    liga o rótulo cego ao laboratório (research R6).
    """
    act = await _activity(session, process_id, ACTIVITY_KEY)
    cargos = await user_cargos(session, user_id, process_id)
    if act is None or not current_access_matrix().allows(
        cargos, ACTIVITY_KEY, 'view'
    ):
        raise NotFoundError(ACTIVITY_NOT_FOUND)
    if EVALUATOR_ROLE in cargos:
        raise AuthorizationError('O Comitê ad hoc não acessa a consolidação.')
    return act, cargos


async def _editor(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ActivityInstance:
    """Atividade de quem a edita, sem conflito de interesse vigente."""
    act, _ = await _viewer(session, process_id, user_id)
    await require_activity_access(session, user_id, act, 'edit')
    return act


async def _open_run(
    session: AsyncSession, act: ActivityInstance
) -> ActivityRun:
    run = await _current_run(session, act)
    if run is None:
        raise ConflictError(
            'A avaliação do Comitê ad hoc ainda não encerrou.',
            code='quorum_not_reached',
        )
    if run.status != 'IN_PROGRESS':
        raise ConflictError(
            'A consolidação já foi enviada.', code='consolidation_submitted'
        )
    return run


async def _locked_run(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ProcessInstance, ActivityInstance, ActivityRun]:
    """Escrita: acesso, trava do processo e, sob ela, tudo de novo."""
    await _editor(session, process_id, user_id)
    process = await _lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    act = await _editor(session, process_id, user_id)
    return process, act, await _open_run(session, act)


async def _consolidation_of(
    session: AsyncSession, run_id: UUID
) -> TechnicalConsolidation | None:
    return await session.scalar(
        select(TechnicalConsolidation)
        .where(
            TechnicalConsolidation.activity_run_id == run_id,
            TechnicalConsolidation.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


async def _consolidation_public(
    session: AsyncSession, item: TechnicalConsolidation
) -> dict[str, Any]:
    await session.flush()
    await session.refresh(item)
    users = await user_refs(session, [item.created_by, item.updated_by])
    return {
        'status': item.status.lower(),
        **{field: getattr(item, field) for field in TEXT_FIELDS},
        'submitted_at': item.submitted_at,
        'created_at': item.created_at,
        'updated_at': item.updated_at,
        'created_by': users.get(item.created_by),
        'updated_by': users.get(item.updated_by),
    }


# ---------------------------------------------------------------------------
# Painel
# ---------------------------------------------------------------------------


async def panel(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Pareceres, votos, laboratórios e a síntese, para quem vê a
    atividade."""
    act, cargos = await _viewer(session, process_id, user_id)
    evaluation = await _activity(session, process_id, EVALUATION_KEY)
    evaluation_run = (
        await _current_run(session, evaluation) if evaluation else None
    )
    submitted = (
        await _submitted(session, evaluation_run.id) if evaluation_run else []
    )
    senders = {opinion.evaluator_user_id for opinion in submitted}
    evaluators = await _effective_evaluators(session, process_id) | senders
    reached = (
        evaluation_run is not None and evaluation_run.status == 'COMPLETED'
    )
    opinions = (
        (await list_opinions(session, process_id, user_id))[0]
        if reached
        else []
    )
    votes = Counter(opinion['classification'] for opinion in opinions)
    return {
        **await _state_of(session, act),
        'quorum': {
            'reached': reached,
            'submitted_count': len(submitted),
            'evaluator_count': len(evaluators),
        },
        'opinions': opinions,
        'votes': {key: votes[key] for key in CLASSIFICATIONS},
        'divergent': len(votes) > 1,
        'blind_laboratories': (
            await _blind_laboratories(session, process_id) if reached else []
        ),
        'consolidation': await _visible_consolidation(session, act, cargos),
    }


async def _blind_laboratories(
    session: AsyncSession, process_id: UUID
) -> list[dict[str, Any]]:
    """Laboratório real de cada rótulo cego, na ordem dos números."""
    numbers = {
        subject_id: number
        for (kind, subject_id), number in (
            await _labels(session, process_id)
        ).items()
        if kind == LABORATORY
    }
    laboratories = await laboratory_refs(session, numbers)
    return [
        {
            'label': laboratory_label(numbers[laboratory_id]),
            'laboratory': laboratories[laboratory_id],
        }
        for laboratory_id in sorted(numbers, key=numbers.__getitem__)
    ]


async def _visible_consolidation(
    session: AsyncSession, act: ActivityInstance, cargos: set[str]
) -> dict[str, Any] | None:
    """Síntese da execução vigente; o rascunho, só para quem edita."""
    run = await _current_run(session, act)
    item = await _consolidation_of(session, run.id) if run else None
    if item is None or (
        item.status == DRAFT
        and not current_access_matrix().allows(cargos, ACTIVITY_KEY, 'edit')
    ):
        return None
    return await _consolidation_public(session, item)


# ---------------------------------------------------------------------------
# Rascunho e envio
# ---------------------------------------------------------------------------


async def save_draft(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    texts: dict[str, str | None],
) -> dict[str, Any]:
    """Cria ou substitui o rascunho inteiro: campo omitido fica vazio."""
    _process, _act, run = await _locked_run(session, process_id, user_id)
    item = await _consolidation_of(session, run.id)
    if item is None:
        item = TechnicalConsolidation(
            process_instance_id=process_id, activity_run_id=run.id
        )
        item.set_creation_audit(user_id)
        session.add(item)
    for field in TEXT_FIELDS:
        setattr(item, field, texts[field])
    item.set_update_audit(user_id)
    session.add(
        _event(process_id, run, user_id, 'CONSOLIDATION_DRAFT_SAVED', {})
    )
    return await _consolidation_public(session, item)


def _missing_fields(
    item: TechnicalConsolidation | None,
) -> list[dict[str, str]]:
    return [
        {
            'location': 'body',
            'field': field,
            'code': 'missing',
            'message': 'Campo obrigatório para enviar a consolidação.',
        }
        for field in REQUIRED_FIELDS
        if not (getattr(item, field, None) or '').strip()
    ]


async def submit(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Envia o rascunho e conclui a atividade; a síntese não muda mais."""
    process, act, run = await _locked_run(session, process_id, user_id)
    item = await _consolidation_of(session, run.id)
    fields = _missing_fields(item)
    if item is None or fields:
        raise SampleValidationError(
            'validation_error',
            'Divergências e limitações são obrigatórias no envio.',
            fields=fields,
        )
    item.status = SUBMITTED
    item.submitted_at = utc_now()
    item.set_update_audit(user_id)
    await _complete_activity_run(session, run, act, user_id)
    await _advance_dependent_activities(session, process, act, user_id)
    session.add(
        _event(process_id, run, user_id, 'CONSOLIDATION_SUBMITTED', {})
    )
    return await _consolidation_public(session, item)


# ---------------------------------------------------------------------------
# Pedidos de esclarecimento
# ---------------------------------------------------------------------------


async def _participant_cargos(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> set[str]:
    """Cargos efetivos por designação no processo, sem os do perfil."""
    return set(
        await session.scalars(
            process_cargos_scope(user_id).where(
                Assignment.process_instance_id == process_id
            )
        )
    )


async def _clarifications_public(
    session: AsyncSession, items: list[ClarificationRequest], *, sees_all: bool
) -> list[dict[str, Any]]:
    """Os pedidos da resposta; quem pediu, só a quem vê a consolidação."""
    run_status = {
        run_id: status
        for run_id, status in await session.execute(
            select(ActivityRun.id, ActivityRun.status).where(
                ActivityRun.id.in_([item.activity_run_id for item in items])
            )
        )
    }
    users = await user_refs(
        session,
        [i.recipient_user_id for i in items] + [i.created_by for i in items],
    )

    def status(item: ClarificationRequest) -> str:
        if item.answered_at is not None:
            return 'answered'
        in_progress = run_status[item.activity_run_id] == 'IN_PROGRESS'
        return 'open' if in_progress else 'closed'

    return [
        {
            'id': item.id,
            'status': status(item),
            'recipient': users[item.recipient_user_id],
            'requested_by': users.get(item.created_by) if sees_all else None,
            'message': item.message,
            'answer': item.answer,
            'requested_at': item.created_at,
            'answered_at': item.answered_at,
        }
        for item in items
    ]


async def list_clarifications(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    *,
    page: int,
    per_page: int,
) -> tuple[list[dict[str, Any]], int]:
    """Todos os pedidos a quem vê a consolidação; ao participante, os dele."""
    filters: list[ColumnElement[bool]] = [
        ClarificationRequest.process_instance_id == process_id,
        ClarificationRequest.deleted_at.is_(None),
    ]
    sees_all = True
    try:
        await _viewer(session, process_id, user_id)
    except NotFoundError, AuthorizationError:
        if await _activity(
            session, process_id, ACTIVITY_KEY
        ) is None or not await _participant_cargos(
            session, process_id, user_id
        ):
            raise NotFoundError('Processo não encontrado.') from None
        sees_all = False
        filters.append(ClarificationRequest.recipient_user_id == user_id)
    items, total = await paginate_query(
        session,
        select(ClarificationRequest).where(*filters),
        order_by=(
            ClarificationRequest.created_at.desc(),
            ClarificationRequest.id.desc(),
        ),
        page=page,
        per_page=per_page,
    )
    return (
        await _clarifications_public(session, list(items), sees_all=sees_all),
        total,
    )


async def request_clarification(  # noqa: PLR0913
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    *,
    recipient_id: UUID,
    message: str,
) -> dict[str, Any]:
    """Pede a um participante efetivo fora dos cargos cegos e o avisa."""
    process, _act, run = await _locked_run(session, process_id, user_id)
    # Espera uma desativação em curso antes de conferir o destinatário.
    await session.execute(
        select(User.id)
        .where(User.id == recipient_id)
        .with_for_update(read=True, key_share=True)
    )
    cargos = await _participant_cargos(session, process_id, recipient_id)
    if (
        recipient_id == user_id
        or not cargos
        or not cargos.isdisjoint(current_access_matrix().blind_roles)
    ):
        raise SampleValidationError(
            'invalid_recipient',
            'O destinatário não pode receber pedido de esclarecimento.',
        )
    item = ClarificationRequest(
        process_instance_id=process_id,
        activity_run_id=run.id,
        recipient_user_id=recipient_id,
        message=message,
    )
    item.set_creation_audit(user_id)
    session.add(item)
    await session.flush()
    session.add(
        _event(
            process_id,
            run,
            user_id,
            'CLARIFICATION_REQUESTED',
            {'clarification_id': str(item.id)},
        )
    )
    await alerts.alert_process(
        session,
        kind=alerts.CLARIFICATION_REQUESTED,
        process=process,
        user_ids=[recipient_id],
        actor_id=user_id,
    )
    if email_channel_available(settings):
        recipient = await session.get_one(User, recipient_id)
        await enqueue_notification(
            session,
            settings,
            kind=CLARIFICATION_REQUESTED_EMAIL,
            channel='email',
            recipient=recipient.email,
            payload={
                'process_code': process.code,
                'process_title': process.title,
            },
            actor_id=user_id,
            subject=(CLARIFICATION_SUBJECT, item.id),
            process_instance_id=process_id,
        )
    [public] = await _clarifications_public(session, [item], sees_all=True)
    return public


async def _own_clarification(
    session: AsyncSession,
    process_id: UUID,
    clarification_id: UUID,
    user_id: UUID,
) -> ClarificationRequest:
    """Pedido feito a quem ainda participa do processo; senão, 404."""
    item = await session.scalar(
        select(ClarificationRequest)
        .where(
            ClarificationRequest.id == clarification_id,
            ClarificationRequest.process_instance_id == process_id,
            ClarificationRequest.recipient_user_id == user_id,
            ClarificationRequest.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if item is None or not await _participant_cargos(
        session, process_id, user_id
    ):
        raise NotFoundError('Pedido de esclarecimento não encontrado.')
    return item


async def answer_clarification(
    session: AsyncSession,
    process_id: UUID,
    clarification_id: UUID,
    user_id: UUID,
    answer: str,
) -> dict[str, Any]:
    """Resposta única do destinatário, com a consolidação aberta."""
    await _own_clarification(session, process_id, clarification_id, user_id)
    process = await _lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    item = await _own_clarification(
        session, process_id, clarification_id, user_id
    )
    if item.answered_at is not None:
        raise ConflictError(
            'O pedido já foi respondido.', code='clarification_answered'
        )
    run = await session.get_one(
        ActivityRun, item.activity_run_id, populate_existing=True
    )
    if run.status != 'IN_PROGRESS':
        raise ConflictError(
            'O pedido foi fechado sem resposta.', code='invalid_transition'
        )
    item.answer = answer
    item.answered_at = utc_now()
    item.set_update_audit(user_id)
    session.add(
        _event(
            process_id,
            run,
            user_id,
            'CLARIFICATION_ANSWERED',
            {'clarification_id': str(item.id)},
        )
    )
    await alerts.alert_process(
        session,
        kind=alerts.CLARIFICATION_ANSWERED,
        process=process,
        user_ids=await alerts.participant_user_ids(
            session, process_id, role_keys=[GROUP_MANAGER_ROLE]
        ),
        actor_id=user_id,
    )
    await session.flush()
    await session.refresh(item)
    [public] = await _clarifications_public(session, [item], sees_all=False)
    return public
