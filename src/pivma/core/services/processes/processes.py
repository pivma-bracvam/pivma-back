"""Criação, listagem, detalhe e linha do tempo de processos.

A linha do tempo filtra os eventos pela visibilidade do usuário: matriz de
acesso, cegamento e regras de participantes e convites (Spec 049, 051,
053, 056). Sem commit.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.access.authorization import (
    COLLECTION_TEMPLATES_MANAGE,
    can_manage_participants,
    effective_laboratory_ids,
    global_cargos,
    has_permission,
    has_process_review_access,
    is_process_manager,
    user_cargos,
)
from pivma.core.errors import AuthorizationError, NotFoundError
from pivma.core.listing import paginate_items, paginate_query
from pivma.core.process_engine import (
    STATUS_ARCHIVED,
    available_lifecycle_actions,
    process_visibility_clause,
    proponent_process_clause,
    role_process_clause,
    submission_state_clause,
    visible_process,
)
from pivma.core.references import laboratory_refs, template_refs, user_refs
from pivma.core.schemas.common import (
    ParticipantRole,
    ProcessLifecycle,
    TemplateRef,
    Verdict,
)
from pivma.core.schemas.processes import (
    ProcessInstanceDetail,
    ProcessListItem,
    ProcessProgress,
    SubmissionState,
    TimelineEvent,
)
from pivma.core.services.conclusion.adhoc_evaluation import (
    EVALUATOR_ROLE as ADHOC_EVALUATOR_ROLE,
)
from pivma.core.services.conclusion.consolidation import CLARIFICATION_SUBJECT
from pivma.core.services.conclusion.deliberation import (
    verdict_clause,
    verdicts,
)
from pivma.core.services.governance.invites import INVITE_SUBJECT
from pivma.core.services.governance.participants import ASSIGNMENT_SUBJECT
from pivma.core.services.processes.progress import (
    build_progress,
    current_phase,
    open_runs,
    progress_view,
    viewer_assignments,
    viewer_roles,
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    AuditEvent,
    CollectionTemplate,
    ProcessInstance,
    ProcessTemplate,
    ProcessTemplateVersion,
)

PARTICIPANT_EVENT_TYPES = frozenset({
    'PARTICIPANT_ASSIGNED',
    'PARTICIPANT_REVOKED',
    'CONFLICT_DECLARED',
    # Spec 035: perda e volta da validade de designação laboratorial.
    'PARTICIPANT_EFFECTIVENESS_LOST',
    'PARTICIPANT_EFFECTIVENESS_RESTORED',
})
# Spec 049: quem não tem `triage.review` não vê quem decidiu a triagem
# nem os pareceres por campo.
TRIAGE_AUTHOR_EVENTS = frozenset({
    'TRIAGE_APPROVED',
    'TRIAGE_REJECTED',
    'REVISION_REQUESTED',
    'RETURN_REVIEW_OPENED',
    # Vai na execução da submissão, que o proponente vê.
    'AI_CRITERION_FEEDBACK_RECORDED',
})
FIELD_REVIEWED_EVENT = 'FIELD_REVIEWED'
# Spec 049 (#84): só quem gerencia participantes lê os convites; o convidado
# vê o próprio aceite.
INVITE_EVENT_TYPES = frozenset({
    'INVITE_CREATED',
    'INVITE_RESENT',
    'INVITE_REVOKED',
    'INVITE_ACCEPTED',
})
INVITE_ACCEPTED_EVENT = 'INVITE_ACCEPTED'
# Os envios do convite e da designação (Spec 052) seguem a regra do
# convite, só para quem gere participantes: o cancelamento no aceite traz
# quem aceitou.
NOTIFICATION_EVENT_TYPES = frozenset({
    'NOTIFICATION_SENT',
    'NOTIFICATION_FAILED',
    'NOTIFICATION_CANCELLED',
})
PARTICIPANT_NOTIFICATION_SUBJECTS = frozenset({
    INVITE_SUBJECT,
    ASSIGNMENT_SUBJECT,
    CLARIFICATION_SUBJECT,
})


# Dispensa de um laboratório: só para a gestão do processo, que dispensa.
LABORATORY_WAIVED_EVENT = 'LABORATORY_WAIVED'
# Rascunho, anexo e envio de parecer ad hoc: dentro do comitê, só o autor os
# vê; o resto segue a matriz (Spec 056, research R10).
ADHOC_OPINION_EVENT_TYPES = frozenset({
    'ADHOC_OPINION_DRAFT_SAVED',
    'ADHOC_OPINION_PDF_ATTACHED',
    'ADHOC_OPINION_SUBMITTED',
})


# ---------------------------------------------------------------------------
# Criação, listagem e detalhe
# ---------------------------------------------------------------------------


async def version_for_creation(
    session: AsyncSession,
    user_id: UUID,
    template_key: str,
    collection_template_id: UUID | None,
) -> ProcessTemplateVersion:
    """Versão publicada mais recente do template, para criar o processo."""
    # A permissão vem antes de qualquer consulta, para não revelar quais
    # templates de coleta existem (Spec 041, research R10).
    if collection_template_id is not None and not await has_permission(
        session, user_id, COLLECTION_TEMPLATES_MANAGE
    ):
        raise AuthorizationError(
            'Sem permissão para vincular um template de coleta.'
        )
    latest_version = await session.scalar(
        select(ProcessTemplateVersion)
        .join(ProcessTemplate)
        .where(
            ProcessTemplate.key == template_key,
            ProcessTemplate.deleted_at.is_(None),
            ProcessTemplate.is_active.is_(True),
            ProcessTemplateVersion.deleted_at.is_(None),
            ProcessTemplateVersion.is_published.is_(True),
        )
        .order_by(ProcessTemplateVersion.version_number.desc())
        .limit(1)
    )
    if not latest_version:
        raise NotFoundError('Template não encontrado ou inativo.')
    if (
        collection_template_id is not None
        and await session.get(CollectionTemplate, collection_template_id)
        is None
    ):
        raise NotFoundError('Template de coleta não encontrado.')
    return latest_version


async def created_detail(
    session: AsyncSession,
    process: ProcessInstance,
    version: ProcessTemplateVersion,
    user_id: UUID,
) -> ProcessInstanceDetail:
    template = await session.get(ProcessTemplate, version.template_id)
    return ProcessInstanceDetail(
        id=process.id,
        code=process.code,
        title=process.title,
        status=process.status,
        template=TemplateRef(
            key=template.key,
            name=template.name,
            version=version.version_number,
        ),
        started_at=process.started_at,
        closed_at=process.closed_at,
        closure_reason=process.closure_reason,
        collection_template_id=process.collection_template_id,
        available_actions=await available_lifecycle_actions(
            session, process, user_id
        ),
    )


async def list_processes(  # noqa: PLR0913, PLR0914, PLR0917
    session: AsyncSession,
    user_id: UUID,
    status: ProcessLifecycle | None,
    mine: bool,
    role: ParticipantRole | None,
    submission_state: SubmissionState | None,
    verdict: Verdict | None,
    page: int,
    per_page: int,
) -> tuple[list[ProcessListItem], int]:
    """Processos visíveis, com os filtros e o andamento da página."""
    stmt = select(ProcessInstance).where(ProcessInstance.deleted_at.is_(None))
    if status == STATUS_ARCHIVED and not await has_process_review_access(
        session, user_id
    ):
        raise AuthorizationError(
            'Acesso restrito à plataforma.', code='forbidden'
        )
    visibility = await process_visibility_clause(session, user_id)
    if visibility is not None:
        stmt = stmt.where(visibility)
    if status:
        stmt = stmt.where(ProcessInstance.status == status)
    else:
        stmt = stmt.where(ProcessInstance.status != STATUS_ARCHIVED)
    if mine:
        stmt = stmt.where(proponent_process_clause(user_id))
    if role:
        stmt = stmt.where(role_process_clause(user_id, role))
    if submission_state:
        stmt = stmt.where(submission_state_clause(submission_state))
    if verdict:
        stmt = stmt.where(verdict_clause(verdict))

    items, total = await paginate_query(
        session,
        stmt,
        order_by=(
            ProcessInstance.created_at.desc(),
            ProcessInstance.id.desc(),
        ),
        page=page,
        per_page=per_page,
    )

    templates = await template_refs(
        session, (process.template_version_id for process in items)
    )
    verdict_by_process = await verdicts(session, [p.id for p in items])
    # Andamento da página em lote: três consultas, sem uma por item.
    cargos = await global_cargos(session, user_id)
    mine_by_process = await viewer_assignments(
        session, user_id, [p.id for p in items]
    )
    runs_by_process = await open_runs(session, items)
    laboratories = await laboratory_refs(
        session,
        (a.laboratory_id for rows in mine_by_process.values() for a in rows),
    )
    detail_items = []
    for process in items:
        mine_rows = mine_by_process.get(process.id, [])
        runs = runs_by_process.get(process.id, [])
        view = progress_view(user_id, cargos, mine_rows)
        detail_items.append(
            ProcessListItem(
                id=process.id,
                code=process.code,
                title=process.title,
                status=process.status,
                template=templates[process.template_version_id],
                started_at=process.started_at,
                closed_at=process.closed_at,
                closure_reason=process.closure_reason,
                verdict=verdict_by_process.get(process.id),
                collection_template_id=process.collection_template_id,
                available_actions=await available_lifecycle_actions(
                    session, process, user_id
                ),
                current_phase=current_phase(runs),
                open_activity_count=sum(
                    view.sees_run(r.activity_key, r.laboratory_id)
                    for r in runs
                ),
                my_roles=viewer_roles(mine_rows, laboratories),
            )
        )
    return detail_items, total


async def process_detail(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> ProcessInstanceDetail:
    p = await visible_process(session, process_id, user_id)
    templates = await template_refs(session, [p.template_version_id])
    return ProcessInstanceDetail(
        id=p.id,
        code=p.code,
        title=p.title,
        status=p.status,
        template=templates[p.template_version_id],
        started_at=p.started_at,
        closed_at=p.closed_at,
        closure_reason=p.closure_reason,
        verdict=(await verdicts(session, [p.id])).get(p.id),
        collection_template_id=p.collection_template_id,
        available_actions=await available_lifecycle_actions(
            session, p, user_id
        ),
    )


async def process_progress(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> ProcessProgress:
    """Andamento do processo, filtrado pelos cargos do usuário (Spec 048)."""
    process = await visible_process(session, process_id, user_id)
    return await build_progress(
        session,
        process,
        user_id,
        await global_cargos(session, user_id),
    )


# ---------------------------------------------------------------------------
# Linha do tempo
# ---------------------------------------------------------------------------


async def _events_of_visible_runs(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    events: list[AuditEvent],
) -> list[AuditEvent]:
    """Eventos de execução pela matriz de acesso, no nível ver (Spec 051).

    A atividade e o laboratório da execução seguem `AccessMatrix.allows`
    (FR-011, Spec 036 R13). A dispensa de laboratório vai só para a gestão
    do processo (`is_process_manager`), que é quem dispensa (Spec 036,
    FR-038). Eventos sem execução (processo, participantes) seguem as
    regras de `_visible_events`.
    """
    if not await is_process_manager(session, user_id, process_id):
        events = [e for e in events if e.event_type != LABORATORY_WAIVED_EVENT]
    run_ids = {e.activity_run_id for e in events if e.activity_run_id}
    if not run_ids:
        return events
    matrix = current_access_matrix()
    cargos = await user_cargos(session, user_id, process_id)
    laboratories = await effective_laboratory_ids(session, user_id, process_id)
    rows = await session.execute(
        select(ActivityRun.id, ActivityInstance.key, ActivityRun.laboratory_id)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .where(ActivityRun.id.in_(run_ids))
    )
    visible = {
        run_id
        for run_id, key, laboratory_id in rows
        if matrix.allows(cargos, key, 'view', laboratory_id, laboratories)
    }
    return [
        e
        for e in events
        if e.activity_run_id is None or e.activity_run_id in visible
    ]


async def _visible_events(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    events: list[AuditEvent],
    *,
    reviews_triage: bool,
) -> list[AuditEvent]:
    if not reviews_triage:
        events = [e for e in events if e.event_type != FIELD_REVIEWED_EVENT]
    events = await _events_of_visible_runs(
        session, user_id, process_id, events
    )
    if ADHOC_EVALUATOR_ROLE in await user_cargos(session, user_id, process_id):
        events = [
            e
            for e in events
            if e.event_type not in ADHOC_OPINION_EVENT_TYPES
            or e.user_id == user_id
        ]
    if await can_manage_participants(session, user_id, process_id):
        return events

    visible = []
    for event in events:
        if event.event_type in PARTICIPANT_EVENT_TYPES:
            context = event.context_data or {}
            if context.get('participant_user_id') != str(user_id):
                continue
        if event.event_type in INVITE_EVENT_TYPES and (
            event.event_type != INVITE_ACCEPTED_EVENT
            or event.user_id != user_id
        ):
            continue
        if (
            event.event_type in NOTIFICATION_EVENT_TYPES
            and (event.context_data or {}).get('subject_type')
            in PARTICIPANT_NOTIFICATION_SUBJECTS
        ):
            continue
        visible.append(event)
    return visible


async def hidden_authors(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> set[UUID]:
    """Autores de eventos que o usuário não identifica (Spec 049, RF050).

    É a regra do andamento (`ProgressView.sees_person`), aplicada a cada
    designação do processo, ativa ou revogada: some o ocupante de cargo
    cego, o de cargo isolado em outro laboratório e o de cargo que o usuário
    não identifica pela matriz de acesso. Quem tem mais de uma designação
    some se alguma delas o esconde. Sem cargo nenhum, nenhum designado
    aparece: a designação pode ter sido revogada depois da autorização
    desta leitura.
    """
    assignments = await viewer_assignments(session, user_id, [process_id])
    view = progress_view(
        user_id,
        await global_cargos(session, user_id),
        assignments.get(process_id, []),
    )
    rows = await session.execute(
        select(
            Assignment.user_id, Assignment.role_key, Assignment.laboratory_id
        ).where(Assignment.process_instance_id == process_id)
    )
    return {
        row.user_id
        for row in rows
        if not view.sees_person(row.role_key, row.user_id, row.laboratory_id)
    }


async def timeline(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    page: int,
    per_page: int,
) -> tuple[list[TimelineEvent], int]:
    """Eventos do processo que o usuário vê, com autores ocultos (RF050)."""
    await visible_process(session, process_id, user_id)

    events = list(
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.deleted_at.is_(None),
            )
            .order_by(AuditEvent.occurred_at.asc(), AuditEvent.id.asc())
        )
    )
    # O filtro de visibilidade roda em Python: a página vem depois dele,
    # para o total refletir só o que o usuário vê (Spec 033, R2).
    # Sem `triage.review`, a triagem chega sem autor e sem os pareceres
    # (Spec 046, FR-006; Spec 049).
    reviews_triage = await has_process_review_access(session, user_id)
    events, total = paginate_items(
        await _visible_events(
            session, user_id, process_id, events, reviews_triage=reviews_triage
        ),
        page,
        per_page,
    )
    hidden = await hidden_authors(session, user_id, process_id)
    # Uma regra só para `user_id` e `user`: a referência nunca mostra o
    # autor que o identificador esconde (Spec 053, R5).
    authors = {
        e.id: (
            None
            if e.user_id in hidden
            or (not reviews_triage and e.event_type in TRIAGE_AUTHOR_EVENTS)
            else e.user_id
        )
        for e in events
    }
    people = await user_refs(session, authors.values())
    return [
        TimelineEvent(
            id=e.id,
            event_type=e.event_type,
            user_id=authors[e.id],
            user=people.get(authors[e.id]),
            activity_run_id=e.activity_run_id,
            occurred_at=e.occurred_at,
            context_data=e.context_data,
        )
        for e in events
    ], total
