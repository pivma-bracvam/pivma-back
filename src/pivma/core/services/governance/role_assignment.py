"""Atividade de designação de cargos: quando ela fecha."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.workflow.engine import advance_from, complete_run
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    ProcessInstance,
    ProcessTemplateVersion,
    RoleAssignmentInvite,
)


async def find_role_assignment_activity(
    session: AsyncSession, process: ProcessInstance, role_key: str
) -> ActivityInstance | None:
    """Resolve a `ActivityInstance` de `role_assignment` do papel, se houver.

    Extraído de `maybe_close_role_assignment_activity` para ser reaproveitado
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


async def role_closing_blocker(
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
            RoleAssignmentInvite.status == 'PENDING',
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


async def maybe_close_role_assignment_activity(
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
    act = await find_role_assignment_activity(session, process, role_key)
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

    if await role_closing_blocker(session, process.id, role_key):
        return

    await complete_run(session, run, act, actor_id=user_id)
    await advance_from(session, process, act, actor_id=user_id)
