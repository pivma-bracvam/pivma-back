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

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core import adhoc_evaluation_service, alert_service
from pivma.core.authorization import (
    LABORATORY_ROLE_KEYS,
    effective_assignment_ids,
    has_active_laboratory_affiliation,
    has_current_conflict,
)
from pivma.core.process_engine import (
    IMMUTABLE_PROCESS_STATUSES,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    _advance_dependent_activities,  # noqa: PLC2701
    _complete_activity_run,  # noqa: PLC2701
    _find_role_assignment_activity,  # noqa: PLC2701
    _maybe_close_role_assignment_activity,  # noqa: PLC2701
    _role_closing_blocker,  # noqa: PLC2701
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    AuditEvent,
    Laboratory,
    ProcessInstance,
    User,
)
from pivma.infra.notifications import enqueue_notification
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
    ``ConflictError`` (já usadas pelo resto do projeto, ``process_engine``)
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
                'Usuário sem vínculo laboratorial vigente com o laboratório.'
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
    if role_key == adhoc_evaluation_service.EVALUATOR_ROLE:
        try:
            await adhoc_evaluation_service.lock_held_profiles(session, user_id)
            await adhoc_evaluation_service.ensure_without_permissions(
                session, user_id
            )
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
    await alert_service.alert_assignment(
        session, alert_service.ASSIGNMENT_CREATED, assignment, actor_id
    )
    await _maybe_close_role_assignment_activity(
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
    act = await _find_role_assignment_activity(session, process, role_key)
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
        raise AuthorizationError(
            'Usuário com conflito de interesse vigente neste processo.'
        )
    blocker = await _role_closing_blocker(session, process.id, role_key)
    if blocker is not None:
        raise ConflictError(ROLE_CLOSING_MESSAGES[blocker], code=blocker)

    await _complete_activity_run(session, run, act, actor_id)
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
    await _advance_dependent_activities(session, process, act, actor_id)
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
        await alert_service.alert_assignment(
            session,
            alert_service.ASSIGNMENT_EFFECTIVENESS_CHANGED,
            assignment,
            actor_id,
            params={
                'effective': changes[assignment.id] == EFFECTIVENESS_RESTORED
            },
        )
