"""Criação de designação compartilhada entre designação direta (Spec 006),
aceite de convite (Spec 028) e convite convertido (Spec 052).

Os três caminhos passam por ``create_assignment``, que confere a regra de um
cargo ativo por pessoa em cada processo (Spec 052, research R1): uma
conferência cobre todos, e o índice ``uq_assignments_active`` a garante na
corrida (R2).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import (
    LABORATORY_ROLE_KEYS,
    _active_laboratory_affiliation,
    can_manage_participants,
    can_manage_role_assignment,
    compute_effectiveness_map,
    declarations_by_assignment,
    effective_assignment_ids,
    has_active_laboratory_affiliation,
    has_current_conflict,
    latest_declarations_map,
    participant_read_scope,
)
from pivma.core.errors import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from pivma.core.listing import paginate_query
from pivma.core.references import laboratory_refs, user_refs
from pivma.core.schemas.common import ProcessRef, UserRef
from pivma.core.schemas.governance import (
    ConflictDeclarationPublic,
    ParticipantAssignmentPublic,
    ParticipantHistoryItem,
)
from pivma.core.services.conclusion import adhoc_evaluation
from pivma.core.services.governance.role_assignment import (
    find_role_assignment_activity,
    maybe_close_role_assignment_activity,
    role_closing_blocker,
)
from pivma.core.services.notifications import alerts
from pivma.core.workflow.engine import (
    advance_from,
    complete_run,
    lock_process,
    utc_now,
)
from pivma.core.workflow.states import IMMUTABLE_PROCESS_STATUSES
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    AuditEvent,
    ConflictInterestDeclaration,
    Laboratory,
    ProcessInstance,
    User,
)
from pivma.infra.notifications import (
    cancel_pending_notifications,
    enqueue_notification,
)
from pivma.infra.notifications.channels import email_channel_available
from pivma.infra.notifications.renderers import ASSIGNMENT_EMAIL
from pivma.infra.settings import Settings

ASSIGNMENT_SUBJECT = 'participant_assignment'


async def _active_role_key(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> str | None:
    """Cargo da designação ativa da pessoa no processo, se houver.

    Usa o filtro do índice ``uq_assignments_active``, sem olhar a
    efetividade (Spec 052, FR-001).
    """
    return await session.scalar(
        select(Assignment.role_key).where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user_id,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
        )
    )


def _role_already_held(role_key: str | None) -> ConflictError:
    message = (
        f'O usuário já tem o cargo {role_key} neste processo.'
        if role_key is not None
        else 'O usuário já tem um cargo neste processo.'
    )
    return ConflictError(message, code='role_already_held')


async def lock_open_process(
    session: AsyncSession, process_id: UUID, message: str
) -> None:
    """Recusa processo encerrado ou excluído, com a trava em `KEY SHARE`.

    É a trava que as chaves estrangeiras da designação e do evento já pedem
    no `INSERT`, tomada antes da checagem: sem ela, a equipe mudaria num
    processo que a deliberação final acabou de encerrar (Spec 057, research
    R9). Uma trava mais forte daria deadlock com o catálogo
    institucional, que trava a designação e depois grava no processo.
    """
    status = await session.scalar(
        select(ProcessInstance.status)
        .where(
            ProcessInstance.id == process_id,
            ProcessInstance.deleted_at.is_(None),
        )
        .with_for_update(read=True, key_share=True)
    )
    if status is None or status in IMMUTABLE_PROCESS_STATUSES:
        raise ConflictError(message, code='process_closed')


def _assignment_event_context(
    assignment: Assignment, *, result: str, source: str
) -> dict:
    return {
        'assignment_id': str(assignment.id),
        'participant_user_id': str(assignment.user_id),
        'role_key': assignment.role_key,
        'laboratory_id': (
            str(assignment.laboratory_id)
            if assignment.laboratory_id is not None
            else None
        ),
        'result': result,
        'source': source,
    }


async def create_assignment(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    *,
    user_id: UUID,
    role_key: str,
    laboratory_id: UUID | None,
    actor_id: UUID,
    source: str,
) -> Assignment:
    """Cria a designação, o evento de auditoria e fecha a etapa se aplicável.

    Não comita — quem chama decide o limite da transação, igual ao padrão
    já usado pelo restante do motor de processos. Levanta ``NotFoundError``/
    ``ConflictError`` (as mesmas do resto dos serviços)
    em vez de ``HTTPException`` porque este módulo é chamado por dois
    routers diferentes (``process_participants`` e ``invites``).
    """
    target_user = await session.get(User, user_id)
    if target_user is None:
        raise NotFoundError('Usuário não encontrado.')
    if target_user.deleted_at is not None:
        raise ConflictError('Usuário inativo.', code='inactive_entity')
    # Guardados antes do flush: o rollback expira os objetos da sessão.
    process_id = process.id
    await lock_open_process(
        session,
        process_id,
        'Processo encerrado não aceita novos participantes.',
    )
    held = await _active_role_key(session, process_id, user_id)
    if held is not None:
        raise _role_already_held(held)

    if role_key in LABORATORY_ROLE_KEYS:
        laboratory = await session.get(Laboratory, laboratory_id)
        if laboratory is None:
            raise NotFoundError('Laboratório não encontrado.')
        if laboratory.deleted_at is not None:
            raise ConflictError('Laboratório inativo.', code='inactive_entity')
        if not await has_active_laboratory_affiliation(
            session, user_id, laboratory_id
        ):
            raise ConflictError(
                'Usuário sem vínculo laboratorial vigente com o laboratório.',
                code='conflict',
            )

    assignment = Assignment(
        process_instance_id=process.id,
        user_id=user_id,
        role_key=role_key,
        assigned_by=actor_id,
        laboratory_id=laboratory_id,
    )
    assignment.set_creation_audit(actor_id)
    session.add(assignment)
    try:
        await session.flush()
    except IntegrityError:
        # Outra criação venceu a corrida (research R2).
        await session.rollback()
        raise _role_already_held(
            await _active_role_key(session, process_id, user_id)
        ) from None
    if role_key == adhoc_evaluation.EVALUATOR_ROLE:
        try:
            await adhoc_evaluation.lock_held_profiles(session, user_id)
            await adhoc_evaluation.ensure_without_permissions(session, user_id)
        except ConflictError:
            await session.rollback()
            raise

    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=actor_id,
            event_type='PARTICIPANT_ASSIGNED',
            context_data=_assignment_event_context(
                assignment, result='success', source=source
            ),
        )
    )
    await alerts.alert_assignment(
        session, alerts.ASSIGNMENT_CREATED, assignment, actor_id
    )
    await maybe_close_role_assignment_activity(
        session, process, role_key, actor_id
    )
    return assignment


async def queue_assignment_email(
    session: AsyncSession,
    settings: Settings,
    assignment: Assignment,
    process: ProcessInstance,
    actor_id: UUID,
) -> None:
    """Registra o e-mail da designação para a pessoa designada. Não comita.

    Chamado pela designação direta e pelo convite convertido, nunca pelo
    aceite nem pela criação do processo (Spec 052, FR-015). Quem designa a
    si mesmo não recebe, como no alert, e sem e-mail configurado a
    designação segue sem envio (FR-016). O e-mail não traz quem designou
    nem link (FR-014).
    """
    self_designated = actor_id == assignment.user_id
    if self_designated or not email_channel_available(settings):
        return
    user = await session.get(User, assignment.user_id)
    laboratory = (
        await session.get(Laboratory, assignment.laboratory_id)
        if assignment.laboratory_id is not None
        else None
    )
    await enqueue_notification(
        session,
        settings,
        kind=ASSIGNMENT_EMAIL,
        channel='email',
        recipient=user.email,
        payload={
            'role_key': assignment.role_key,
            'process_code': process.code,
            'process_title': process.title,
            'laboratory_name': laboratory.name if laboratory else None,
        },
        actor_id=actor_id,
        subject=(ASSIGNMENT_SUBJECT, assignment.id),
        process_instance_id=process.id,
    )


ROLE_CLOSING_MESSAGES = {
    'pending_invites': 'O cargo tem convite pendente.',
    'role_without_designation': 'O cargo não tem designação ativa.',
}


async def complete_role_assignment(
    session: AsyncSession,
    process: ProcessInstance,
    role_key: str,
    actor_id: UUID,
) -> tuple[ActivityInstance, ActivityRun]:
    """Conclui a atribuição de cargo em andamento (Spec 042, research R14).

    É como a atribuição reaberta pela homologação conclui: designar e
    revogar não a fecham, então a gestora pode trocar a pessoa em qualquer
    ordem e declara aqui que terminou. A atividade é travada e relida, e a
    segunda declaração simultânea encontra a execução já concluída. Não
    comita.
    """
    act = await find_role_assignment_activity(session, process, role_key)
    if act is None:
        raise NotFoundError('Cargo sem atribuição neste processo.')
    act = await session.scalar(
        select(ActivityInstance)
        .where(ActivityInstance.id == act.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    run = await session.scalar(
        select(ActivityRun)
        .where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.status == 'IN_PROGRESS',
            ActivityRun.deleted_at.is_(None),
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
    )
    if act.status != 'IN_PROGRESS' or run is None:
        raise ConflictError(
            'A atribuição do cargo não está em andamento.',
            code='invalid_transition',
        )
    if await has_current_conflict(session, actor_id, process.id):
        raise AuthorizationError('Sem permissão para esta ação.')
    blocker = await role_closing_blocker(session, process.id, role_key)
    if blocker is not None:
        raise ConflictError(ROLE_CLOSING_MESSAGES[blocker], code=blocker)

    await complete_run(session, run, act, actor_id=actor_id)
    session.add(
        AuditEvent(
            process_instance_id=process.id,
            activity_run_id=run.id,
            user_id=actor_id,
            event_type='ROLE_ASSIGNMENT_COMPLETED',
            context_data={
                'activity_key': act.key,
                'role_key': role_key,
                'run_number': run.run_number,
            },
        )
    )
    await advance_from(session, process, act, actor_id=actor_id)
    return act, run


EFFECTIVENESS_LOST = 'PARTICIPANT_EFFECTIVENESS_LOST'
EFFECTIVENESS_RESTORED = 'PARTICIPANT_EFFECTIVENESS_RESTORED'


@dataclass(frozen=True)
class LaboratoryDesignationSnapshot:
    """Designações laboratoriais candidatas e quais valiam antes da ação."""

    assignment_ids: list[UUID]
    effective_before: set[UUID]


async def snapshot_laboratory_designations(
    session: AsyncSession,
    *,
    laboratory_ids: Iterable[UUID],
    user_id: UUID | None = None,
) -> LaboratoryDesignationSnapshot:
    """Trava e registra a efetividade antes de uma ação institucional.

    Candidatas: designações ativas de cargo laboratorial dos laboratórios
    informados (e do usuário, se informado) em processos em andamento, não
    excluídos e fora dos status terminais (Spec 035, FR-008a). A trava
    serializa ações simultâneas sobre as mesmas designações, para que a
    segunda leia o estado já confirmado pela primeira (research R4).
    """
    laboratory_ids = list(laboratory_ids)
    if not laboratory_ids:
        return LaboratoryDesignationSnapshot([], set())
    stmt = (
        select(Assignment.id)
        .join(
            ProcessInstance,
            ProcessInstance.id == Assignment.process_instance_id,
        )
        .where(
            Assignment.role_key.in_(sorted(LABORATORY_ROLE_KEYS)),
            Assignment.laboratory_id.in_(laboratory_ids),
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            ProcessInstance.deleted_at.is_(None),
            ProcessInstance.status.not_in(sorted(IMMUTABLE_PROCESS_STATUSES)),
        )
        .order_by(Assignment.id)
        .with_for_update(of=Assignment)
    )
    if user_id is not None:
        stmt = stmt.where(Assignment.user_id == user_id)
    assignment_ids = list(await session.scalars(stmt))
    return LaboratoryDesignationSnapshot(
        assignment_ids,
        await effective_assignment_ids(session, assignment_ids),
    )


async def record_laboratory_validity_changes(
    session: AsyncSession,
    snapshot: LaboratoryDesignationSnapshot,
    *,
    actor_id: UUID,
    reason: str,
) -> None:
    """Grava um evento por designação cuja efetividade mudou na ação.

    Compara com o `snapshot` depois do `flush` da ação: quem deixou de valer
    recebe `PARTICIPANT_EFFECTIVENESS_LOST`, quem voltou a valer
    `PARTICIPANT_EFFECTIVENESS_RESTORED` (Spec 035, FR-008 a FR-012a). Não
    comita: o evento vai na mesma transação da ação (FR-011).
    """
    if not snapshot.assignment_ids:
        return
    await session.flush()
    effective_after = await effective_assignment_ids(
        session, snapshot.assignment_ids
    )
    changes = {
        **dict.fromkeys(
            snapshot.effective_before - effective_after, EFFECTIVENESS_LOST
        ),
        **dict.fromkeys(
            effective_after - snapshot.effective_before,
            EFFECTIVENESS_RESTORED,
        ),
    }
    if not changes:
        return
    assignments = await session.scalars(
        select(Assignment)
        .where(Assignment.id.in_(changes))
        .order_by(Assignment.id)
    )
    for assignment in assignments:
        session.add(
            AuditEvent(
                process_instance_id=assignment.process_instance_id,
                user_id=actor_id,
                event_type=changes[assignment.id],
                context_data={
                    **_assignment_event_context(
                        assignment, result='success', source='institutional'
                    ),
                    'reason': reason,
                },
            )
        )
        await alerts.alert_assignment(
            session,
            alerts.ASSIGNMENT_EFFECTIVENESS_CHANGED,
            assignment,
            actor_id,
            params={
                'effective': changes[assignment.id] == EFFECTIVENESS_RESTORED
            },
        )


# ---------------------------------------------------------------------------
# Casos de uso das rotas de participantes (Spec 006, Spec 042)
# ---------------------------------------------------------------------------


def forbidden() -> AuthorizationError:
    return AuthorizationError(
        'Sem permissão para esta ação.', code='forbidden'
    )


def process_not_found() -> NotFoundError:
    return NotFoundError('Processo não encontrado.')


async def process_open_for_new_members(
    session: AsyncSession, process_id: UUID, message: str
) -> ProcessInstance:
    """Processo que aceita nova designação ou convite; 404 ou 409 senão."""
    process = await session.get(ProcessInstance, process_id)
    if process is None:
        raise process_not_found()
    if process.deleted_at is not None:
        raise ConflictError('Processo inativo.', code='process_closed')
    if process.status in IMMUTABLE_PROCESS_STATUSES:
        raise ConflictError(message, code='process_closed')
    return process


async def participant_publics(
    session: AsyncSession, process_id: UUID, assignments: list[Assignment]
) -> list[ParticipantAssignmentPublic]:
    effectiveness = await compute_effectiveness_map(session, assignments)
    declarations = await latest_declarations_map(
        session, [assignment.id for assignment in assignments]
    )
    # Referências da página em lote (Spec 033, R6): uma consulta por tipo.
    process = await session.get(ProcessInstance, process_id)
    process_ref = ProcessRef(
        id=process.id, code=process.code, title=process.title
    )
    users = await user_refs(
        session,
        [a.user_id for a in assignments]
        + [a.assigned_by for a in assignments],
    )
    laboratories = await laboratory_refs(
        session, [a.laboratory_id for a in assignments]
    )
    publics = []
    for assignment in assignments:
        declaration = declarations.get(assignment.id)
        publics.append(
            ParticipantAssignmentPublic(
                id=assignment.id,
                process=process_ref,
                user=users[assignment.user_id],
                role_key=assignment.role_key,
                laboratory=laboratories.get(assignment.laboratory_id),
                assigned_by=assignment.assigned_by,
                assigned_by_user=users.get(assignment.assigned_by),
                assigned_at=assignment.assigned_at,
                revoked_at=assignment.revoked_at,
                active=(
                    assignment.revoked_at is None
                    and assignment.deleted_at is None
                ),
                effective=effectiveness.get(assignment.id, False),
                has_conflict=(
                    declaration.has_conflict if declaration else None
                ),
                latest_declared_at=(
                    declaration.declared_at if declaration else None
                ),
            )
        )
    return publics


async def _readable_assignments(  # noqa: PLR0913
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    *,
    active_only: bool,
    page: int,
    per_page: int,
) -> tuple[list[Assignment], int]:
    scope = await participant_read_scope(session, user_id, process_id)
    if scope is None:
        raise forbidden()
    if await session.get(ProcessInstance, process_id) is None:
        raise process_not_found()
    stmt = select(Assignment).where(
        Assignment.process_instance_id == process_id,
        Assignment.deleted_at.is_(None),
    )
    if active_only:
        stmt = stmt.where(Assignment.revoked_at.is_(None))
    if scope == 'self':
        stmt = stmt.where(Assignment.user_id == user_id)
    return await paginate_query(
        session,
        stmt,
        order_by=(Assignment.assigned_at.desc(), Assignment.id.desc()),
        page=page,
        per_page=per_page,
    )


async def list_participants(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    page: int,
    per_page: int,
) -> tuple[list[ParticipantAssignmentPublic], int]:
    """Designações ativas que o usuário pode ler (todas ou só as dele)."""
    assignments, total = await _readable_assignments(
        session,
        user_id,
        process_id,
        active_only=True,
        page=page,
        per_page=per_page,
    )
    return await participant_publics(session, process_id, assignments), total


async def list_role_candidates(  # noqa: PLR0913
    session: AsyncSession,
    actor_id: UUID,
    process_id: UUID,
    role_key: str,
    *,
    laboratory_id: UUID | None = None,
    search: str | None = None,
    page: int = 1,
    per_page: int = 20,
) -> tuple[list[UserRef], int]:
    """Pessoas elegíveis para assumir o cargo no processo."""
    process = await session.scalar(
        select(ProcessInstance).where(
            ProcessInstance.id == process_id,
            ProcessInstance.deleted_at.is_(None),
        )
    )
    if process is None:
        raise NotFoundError('Processo não encontrado.')
    if not await can_manage_role_assignment(
        session, actor_id, process_id, role_key
    ):
        raise AuthorizationError('Sem permissão para gerir este cargo.')

    if role_key in LABORATORY_ROLE_KEYS and laboratory_id is None:
        raise ValidationError(
            'Informe o laboratório para cargos de laboratório.'
        )
    if role_key not in LABORATORY_ROLE_KEYS and laboratory_id is not None:
        raise ValidationError('Este cargo não aceita laboratório.')

    if laboratory_id is not None:
        laboratory = await session.get(Laboratory, laboratory_id)
        if laboratory is None:
            raise NotFoundError('Laboratório não encontrado.')
        if laboratory.deleted_at is not None:
            raise ConflictError('Laboratório inativo.', code='inactive_entity')

    active_in_process = exists(
        select(Assignment.id).where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == User.id,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
        )
    )
    predicates = [User.deleted_at.is_(None), ~active_in_process]
    if role_key in LABORATORY_ROLE_KEYS:
        predicates.append(
            _active_laboratory_affiliation(User.id, laboratory_id)
        )

    search_term = search.strip() if search is not None else ''
    if search_term:
        predicates.append(
            or_(
                User.full_name.icontains(search_term, autoescape=True),
                User.username.icontains(search_term, autoescape=True),
                User.email.icontains(search_term, autoescape=True),
            )
        )

    users, total = await paginate_query(
        session,
        select(User).where(*predicates),
        order_by=(User.full_name.asc(), User.username.asc(), User.id.asc()),
        page=page,
        per_page=per_page,
    )
    return [
        UserRef(id=user.id, username=user.username, full_name=user.full_name)
        for user in users
    ], total


async def participant_history(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    page: int,
    per_page: int,
) -> tuple[list[ParticipantHistoryItem], int]:
    """Designações, revogadas inclusive, com as declarações de conflito."""
    assignments, total = await _readable_assignments(
        session,
        user_id,
        process_id,
        active_only=False,
        page=page,
        per_page=per_page,
    )
    publics = await participant_publics(session, process_id, assignments)
    declarations_map = await declarations_by_assignment(
        session, [assignment.id for assignment in assignments]
    )
    items = [
        ParticipantHistoryItem(
            assignment=public,
            declarations=[
                declaration_public(declaration)
                for declaration in declarations_map.get(public.id, [])
            ],
        )
        for public in publics
    ]
    return items, total


async def add_participant(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    process_id: UUID,
    participant_user_id: UUID,
    role_key: str,
    laboratory_id: UUID | None,
) -> Assignment:
    """Designação direta pela API, com o e-mail ao designado."""
    if not await can_manage_role_assignment(
        session, user_id, process_id, role_key
    ):
        raise forbidden()
    process = await process_open_for_new_members(
        session,
        process_id,
        'Processo encerrado não aceita novos participantes.',
    )
    assignment = await create_assignment(
        session,
        process,
        user_id=participant_user_id,
        role_key=role_key,
        laboratory_id=laboratory_id,
        actor_id=user_id,
        source='api',
    )
    await queue_assignment_email(
        session, settings, assignment, process, user_id
    )
    return assignment


async def revoke_assignment(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    assignment_id: UUID,
) -> None:
    """Revoga a designação e fecha o que dependia dela (Spec 042, 056)."""
    # A autorização depende do papel da designação (FR-001/FR-003), que só
    # é conhecido depois de buscá-la; para quem não tem a autorização
    # genérica (Spec 006), a busca acontece de qualquer forma (mesmo custo
    # de uma consulta indexada por PK) sem expor a existência da designação
    # antes de decidir 403 — quando não encontrada, cai de volta na regra
    # genérica, preservando o comportamento anterior a esta feature.
    assignment = await session.scalar(
        select(Assignment).where(
            Assignment.id == assignment_id,
            Assignment.process_instance_id == process_id,
        )
    )
    if assignment is not None:
        authorized = await can_manage_role_assignment(
            session, user_id, process_id, assignment.role_key
        )
    else:
        authorized = await can_manage_participants(
            session, user_id, process_id
        )
    if not authorized:
        raise forbidden()
    if assignment is None:
        raise NotFoundError('Designação não encontrada.')
    evaluator = assignment.role_key == adhoc_evaluation.EVALUATOR_ROLE
    if evaluator:
        # Trava o processo antes de gravar: o evento aponta para ele, e duas
        # revogações que gravassem antes de travar esperariam uma pela outra
        # (Spec 056, research R9).
        await lock_process(session, process_id)
    process = await session.get(ProcessInstance, process_id)
    if process is None:
        raise process_not_found()
    await lock_open_process(
        session, process_id, 'Processo encerrado não aceita alterações.'
    )
    if assignment.revoked_at is not None:
        raise ConflictError('Designação já revogada.', code='conflict')

    assignment.revoked_at = utc_now()
    assignment.set_update_audit(user_id)

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            user_id=user_id,
            event_type='PARTICIPANT_REVOKED',
            context_data=_assignment_event_context(
                assignment, result='success', source='api'
            ),
        )
    )
    await alerts.alert_assignment(
        session, alerts.ASSIGNMENT_REVOKED, assignment, user_id
    )
    await cancel_pending_notifications(
        session,
        subject=(ASSIGNMENT_SUBJECT, assignment.id),
        reason='cancelled_revoked',
        actor_id=user_id,
    )
    # Na primeira execução, a atribuição fecha na revogação se o cargo
    # continua com alguém designado (Spec 042, research R8 e R14).
    await maybe_close_role_assignment_activity(
        session, process, assignment.role_key, user_id
    )
    if evaluator:
        # A saída do único pendente pode encerrar a avaliação (Spec 056).
        await session.flush()
        await adhoc_evaluation.maybe_close(session, process, user_id)


async def complete_role(
    session: AsyncSession, user_id: UUID, process_id: UUID, role_key: str
) -> tuple[ActivityInstance, ActivityRun]:
    """Declara concluída a atribuição do cargo (Spec 042, research R14)."""
    if not await can_manage_role_assignment(
        session, user_id, process_id, role_key
    ):
        raise forbidden()
    process = await session.get(ProcessInstance, process_id)
    if process is None:
        raise process_not_found()
    await lock_open_process(
        session, process_id, 'Processo encerrado não aceita alterações.'
    )
    return await complete_role_assignment(session, process, role_key, user_id)


def declaration_public(
    declaration: ConflictInterestDeclaration,
) -> ConflictDeclarationPublic:
    return ConflictDeclarationPublic(
        id=declaration.id,
        assignment_id=declaration.assignment_id,
        has_conflict=declaration.has_conflict,
        justification=declaration.justification,
        declared_at=declaration.declared_at,
    )


async def declare_conflict(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    assignment_id: UUID,
    has_conflict: bool,
    justification: str | None,
) -> ConflictInterestDeclaration:
    """O próprio designado declara (ou nega) conflito de interesse."""
    assignment = await session.scalar(
        select(Assignment).where(
            Assignment.id == assignment_id,
            Assignment.process_instance_id == process_id,
        )
    )
    if assignment is None or assignment.user_id != user_id:
        raise forbidden()
    if await session.get(ProcessInstance, process_id) is None:
        raise process_not_found()
    await lock_open_process(
        session, process_id, 'Processo encerrado não aceita conflitos.'
    )
    if assignment.revoked_at is not None:
        raise ConflictError('Designação revogada.', code='conflict')

    declaration = ConflictInterestDeclaration(
        assignment_id=assignment.id,
        has_conflict=has_conflict,
        justification=justification,
    )
    declaration.set_creation_audit(user_id)
    session.add(declaration)
    await session.flush()

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            user_id=user_id,
            event_type='CONFLICT_DECLARED',
            context_data={
                **_assignment_event_context(
                    assignment, result='success', source='api'
                ),
                'has_conflict': has_conflict,
                'justification': justification,
            },
        )
    )
    return declaration
