from collections.abc import Collection, Iterable, Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from pivma.core.access.access_matrix import Level, current_access_matrix
from pivma.core.errors import AuthorizationError, ConflictError, NotFoundError
from pivma.infra.db.models import (
    AccessProfile,
    AccessProfilePermission,
    ActivityInstance,
    ActivityRun,
    Assignment,
    ConflictInterestDeclaration,
    Institution,
    Laboratory,
    Permission,
    ProcessInstance,
    ProcessTemplateVersion,
    User,
    UserAccessProfile,
    UserInstitutionalAffiliation,
)

RBAC_READ = 'rbac.read'
RBAC_PROFILES_MANAGE = 'rbac.profiles.manage'
RBAC_ASSIGNMENTS_MANAGE = 'rbac.assignments.manage'
USERS_READ = 'users.read'
USERS_MANAGE = 'users.manage'
INSTITUTIONAL_READ = 'institutional.read'
INSTITUTIONAL_CATALOGS_MANAGE = 'institutional.catalogs.manage'
INSTITUTIONAL_AFFILIATIONS_MANAGE = 'institutional.affiliations.manage'
PROCESS_PARTICIPANTS_MANAGE = 'process.participants.manage'
AI_EVALUATIONS_READ = 'ai_evaluations.read'
AI_EVALUATIONS_MANAGE = 'ai_evaluations.manage'
TRIAGE_REVIEW = 'triage.review'
FORM_TEMPLATES_MANAGE = 'form_templates.manage'
COLLECTION_TEMPLATES_MANAGE = 'collection_templates.manage'
ADMINISTRATIVE_PERMISSIONS = frozenset({
    RBAC_READ,
    RBAC_PROFILES_MANAGE,
    RBAC_ASSIGNMENTS_MANAGE,
})
ADMINISTRATOR_SYSTEM_KEY = 'administrator'
BRACVAM_SYSTEM_KEY = 'bracvam'
PLATFORM_WIDE_SYSTEM_KEYS = frozenset({
    ADMINISTRATOR_SYSTEM_KEY,
    BRACVAM_SYSTEM_KEY,
})
LABORATORY_ROLE_KEYS = frozenset({
    'lead_laboratory',
    'participating_laboratory',
})
GROUP_MANAGER_ROLE_KEY = 'group_manager'
PROPONENT_ROLE_KEY = 'proponent'


async def _all_active_permission_codes(session: AsyncSession) -> list[str]:
    result = await session.scalars(
        select(Permission.code)
        .where(Permission.deleted_at.is_(None))
        .order_by(Permission.code)
    )
    return list(result)


async def effective_permission_codes(
    session: AsyncSession, user_id: UUID
) -> list[str]:
    """Permissões efetivas do usuário.

    Administrador e BraCVAM (Spec 023) cobrem toda `Permission` ativa do
    sistema, presente e futura, calculada aqui em vez de depender de
    composição (`AccessProfilePermission`) — uma permissão nova nunca
    precisa de uma migration adicional para alcançá-los.
    """
    if await has_platform_wide_access(session, user_id):
        return await _all_active_permission_codes(session)
    result = await session.scalars(
        select(Permission.code)
        .join(
            AccessProfilePermission,
            AccessProfilePermission.permission_id == Permission.id,
        )
        .join(
            AccessProfile,
            AccessProfile.id == AccessProfilePermission.profile_id,
        )
        .join(
            UserAccessProfile, UserAccessProfile.profile_id == AccessProfile.id
        )
        .join(User, User.id == UserAccessProfile.user_id)
        .where(
            User.id == user_id,
            User.deleted_at.is_(None),
            UserAccessProfile.deleted_at.is_(None),
            AccessProfile.deleted_at.is_(None),
            AccessProfilePermission.deleted_at.is_(None),
            Permission.deleted_at.is_(None),
        )
        .distinct()
        .order_by(Permission.code)
    )
    return list(result)


async def has_permission(
    session: AsyncSession, user_id: UUID, code: str
) -> bool:
    return code in await effective_permission_codes(session, user_id)


async def has_process_review_access(
    session: AsyncSession, user_id: UUID
) -> bool:
    """Indica se o usuário pode revisar e encerrar processos.

    A autorização é baseada na permissão de revisão, não no nome do perfil
    global. Hoje a única etapa decisória implementada é a triagem; fases
    posteriores poderão trocar o resolvedor por uma permissão da etapa ativa
    sem alterar os contratos de encerramento.
    """
    return await has_permission(session, user_id, TRIAGE_REVIEW)


async def active_profile_permissions(
    session: AsyncSession, profile_id: UUID, *, system_key: str | None = None
) -> list[str]:
    """Permissões compostas de um perfil (Spec 023: Admin/BraCVAM = todas)."""
    if system_key in PLATFORM_WIDE_SYSTEM_KEYS:
        return await _all_active_permission_codes(session)
    result = await session.scalars(
        select(Permission.code)
        .join(
            AccessProfilePermission,
            AccessProfilePermission.permission_id == Permission.id,
        )
        .where(
            AccessProfilePermission.profile_id == profile_id,
            AccessProfilePermission.deleted_at.is_(None),
            Permission.deleted_at.is_(None),
        )
        .order_by(Permission.code)
    )
    return list(result)


async def active_profiles_for_user(
    session: AsyncSession, user_id: UUID
) -> list[AccessProfile]:
    profiles_by_user = await active_profiles_for_users(session, [user_id])
    return profiles_by_user.get(user_id, [])


async def active_profiles_for_users(
    session: AsyncSession, user_ids: Sequence[UUID]
) -> dict[UUID, list[AccessProfile]]:
    if not user_ids:
        return {}

    result = await session.execute(
        select(UserAccessProfile.user_id, AccessProfile)
        .select_from(UserAccessProfile)
        .join(
            AccessProfile,
            AccessProfile.id == UserAccessProfile.profile_id,
        )
        .where(
            UserAccessProfile.user_id.in_(user_ids),
            UserAccessProfile.deleted_at.is_(None),
            AccessProfile.deleted_at.is_(None),
        )
        .order_by(
            UserAccessProfile.user_id,
            AccessProfile.name,
            AccessProfile.id,
        )
    )
    profiles_by_user = {user_id: [] for user_id in user_ids}
    for user_id, profile in result:
        profiles_by_user[user_id].append(profile)
    return profiles_by_user


async def active_institutional_affiliations(
    session: AsyncSession, user_id: UUID
) -> list[UserInstitutionalAffiliation]:
    # Ignora o filtro global de soft-delete (Spec 022): o `outerjoin` com
    # Laboratory já trata a ausência de laboratório (`laboratory_id IS
    # NULL`) manualmente via `or_`; a injeção automática do filtro global
    # nessa mesma junção conflita com essa lógica e produz resultado
    # errado (linhas com laboratório desativado voltam a aparecer e
    # afiliações somente-institucionais somem). O filtro manual abaixo já
    # cobre as quatro entidades corretamente.
    result = await session.scalars(
        select(UserInstitutionalAffiliation)
        .join(User, User.id == UserInstitutionalAffiliation.user_id)
        .join(
            Institution,
            Institution.id == UserInstitutionalAffiliation.institution_id,
        )
        .outerjoin(
            Laboratory,
            Laboratory.id == UserInstitutionalAffiliation.laboratory_id,
        )
        .where(
            UserInstitutionalAffiliation.user_id == user_id,
            UserInstitutionalAffiliation.deleted_at.is_(None),
            User.deleted_at.is_(None),
            Institution.deleted_at.is_(None),
            or_(
                UserInstitutionalAffiliation.laboratory_id.is_(None),
                Laboratory.deleted_at.is_(None),
            ),
        )
        .order_by(
            UserInstitutionalAffiliation.created_at.desc(),
            UserInstitutionalAffiliation.id.desc(),
        )
        .execution_options(skip_soft_delete_filter=True)
    )
    return list(result)


async def replace_profile_permissions(
    session: AsyncSession,
    profile: AccessProfile,
    permission_codes: Iterable[str],
    actor_id: UUID,
) -> None:
    requested = set(permission_codes)
    permissions = list(
        await session.scalars(
            select(Permission).where(
                Permission.code.in_(requested), Permission.deleted_at.is_(None)
            )
        )
    )
    if len(permissions) != len(requested):
        await session.rollback()
        raise ConflictError('Permissão não encontrada.', code='conflict')
    current = list(
        await session.scalars(
            select(AccessProfilePermission).where(
                AccessProfilePermission.profile_id == profile.id,
                AccessProfilePermission.deleted_at.is_(None),
            )
        )
    )
    wanted_ids = {permission.id for permission in permissions}
    current_ids = {item.permission_id for item in current}
    for item in current:
        if item.permission_id not in wanted_ids:
            item.set_deletion_audit(actor_id)
    for permission in permissions:
        if permission.id not in current_ids:
            item = AccessProfilePermission(
                profile_id=profile.id, permission_id=permission.id
            )
            item.set_creation_audit(actor_id)
            session.add(item)
    await session.flush()


async def lock_administrator_profile(
    session: AsyncSession, profile_id: UUID | None = None
) -> None:
    """Trava em `FOR UPDATE` o perfil Administrador e `profile_id`.

    Toda escrita que termina em `ensure_administrator_remains` chama logo
    depois de travar as contas, antes de tocar em outro perfil ou vínculo.
    Os perfis travam na ordem dos ids, como na designação, e a concessão
    que espera o vínculo revogado não segura um perfil que a revogação
    ainda vai pedir (Spec 056, FR-028).
    """
    await session.execute(
        select(AccessProfile.id)
        .where(
            or_(
                AccessProfile.system_key == ADMINISTRATOR_SYSTEM_KEY,
                AccessProfile.id == profile_id,
            )
        )
        .order_by(AccessProfile.id)
        .with_for_update()
        .execution_options(skip_soft_delete_filter=True)
    )


async def ensure_administrator_remains(session: AsyncSession) -> None:
    """Reject a state without an active account holding all RBAC powers."""
    await session.scalar(
        select(AccessProfile.id)
        .where(AccessProfile.system_key == ADMINISTRATOR_SYSTEM_KEY)
        .with_for_update()
    )
    result = await session.scalars(
        select(UserAccessProfile.user_id)
        .join(User, User.id == UserAccessProfile.user_id)
        .join(AccessProfile, AccessProfile.id == UserAccessProfile.profile_id)
        .join(
            AccessProfilePermission,
            AccessProfilePermission.profile_id == AccessProfile.id,
        )
        .join(
            Permission, Permission.id == AccessProfilePermission.permission_id
        )
        .where(
            User.deleted_at.is_(None),
            UserAccessProfile.deleted_at.is_(None),
            AccessProfile.deleted_at.is_(None),
            AccessProfilePermission.deleted_at.is_(None),
            Permission.deleted_at.is_(None),
            Permission.code.in_(ADMINISTRATIVE_PERMISSIONS),
        )
        .group_by(UserAccessProfile.user_id)
        .having(
            func.count(func.distinct(Permission.code))
            == len(ADMINISTRATIVE_PERMISSIONS)
        )
        .limit(1)
    )
    if result.first() is None:
        await session.rollback()
        raise ConflictError(
            'É preciso manter ao menos um administrador ativo.',
            code='last_administrator',
        )


# ==========================================
# PROCESS PARTICIPANT AUTHORIZATION
# ==========================================


async def has_active_laboratory_affiliation(
    session: AsyncSession, user_id: UUID, laboratory_id: UUID
) -> bool:
    """Usuário ativo com vínculo ativo no laboratório (Spec 035, FR-003).

    Mesma regra de vínculo de `effective_assignment_clause`.
    """
    user_active = exists(
        select(User.id).where(User.id == user_id, User.deleted_at.is_(None))
    )
    return bool(
        await session.scalar(
            select(
                and_(
                    user_active,
                    _active_laboratory_affiliation(user_id, laboratory_id),
                )
            )
        )
    )


def _active_laboratory_affiliation(user_id, laboratory_id):
    """`EXISTS` de vínculo ativo com o laboratório (Spec 035, FR-001).

    Vínculo, laboratório e instituição do laboratório ativos. Aceita
    colunas, para correlacionar com `Assignment`, ou valores.
    """
    return exists(
        select(UserInstitutionalAffiliation.id)
        .join(
            Laboratory,
            Laboratory.id == UserInstitutionalAffiliation.laboratory_id,
        )
        .join(Institution, Institution.id == Laboratory.institution_id)
        .where(
            UserInstitutionalAffiliation.user_id == user_id,
            UserInstitutionalAffiliation.laboratory_id == laboratory_id,
            UserInstitutionalAffiliation.deleted_at.is_(None),
            Laboratory.deleted_at.is_(None),
            Institution.deleted_at.is_(None),
        )
    )


def effective_assignment_clause() -> ColumnElement[bool]:
    """Designação efetiva além de ativa (Spec 035, FR-001; Spec 006, FR-008).

    Cargo laboratorial só vale com vínculo ativo do usuário com o laboratório
    da designação. Revogação, exclusão e usuário ativo ficam com quem chama.
    Única regra usada pela autorização e pela exibição de `effective`.
    """
    return or_(
        Assignment.role_key.not_in(sorted(LABORATORY_ROLE_KEYS)),
        _active_laboratory_affiliation(
            Assignment.user_id, Assignment.laboratory_id
        ),
    )


async def is_effective_group_manager(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> bool:
    result = await session.scalar(
        select(Assignment.id)
        .join(User, User.id == Assignment.user_id)
        .where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user_id,
            Assignment.role_key == GROUP_MANAGER_ROLE_KEY,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            User.deleted_at.is_(None),
        )
    )
    return result is not None


def active_proponent_process_scope(user_id: UUID):
    """Return a SQL subquery for processes owned by an active proponent."""
    return (
        select(Assignment.process_instance_id)
        .join(User, User.id == Assignment.user_id)
        .where(
            Assignment.user_id == user_id,
            Assignment.role_key == PROPONENT_ROLE_KEY,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            User.deleted_at.is_(None),
        )
    )


async def is_active_effective_proponent(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> bool:
    result = await session.scalar(
        active_proponent_process_scope(user_id)
        .with_only_columns(Assignment.id)
        .where(Assignment.process_instance_id == process_id)
        .limit(1)
    )
    return result is not None


async def has_platform_wide_access(
    session: AsyncSession, user_id: UUID
) -> bool:
    """`Admin`/`BraCVAM` (Spec 018): vê e gerencia todo processo da plataforma,

    independente de atribuição por processo.
    """
    profiles = await active_profiles_for_user(session, user_id)
    return any(p.system_key in PLATFORM_WIDE_SYSTEM_KEYS for p in profiles)


def active_participant_process_scope(user_id: UUID):
    """Subquery dos processos onde o usuário tem `Assignment` ativa,

    em qualquer `role_key` (irmã de `active_proponent_process_scope`, que
    filtra só `proponent`) — usada pelos cargos `Padrão` (Spec 018, FR-004).
    Designação laboratorial sem vínculo ativo não conta (Spec 035).
    """
    return (
        select(Assignment.process_instance_id)
        .join(User, User.id == Assignment.user_id)
        .where(
            Assignment.user_id == user_id,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            User.deleted_at.is_(None),
            effective_assignment_clause(),
        )
    )


def process_cargos_scope(user_id: UUID):
    """Subquery dos `role_key` ativos do usuário, correlacionável por

    `Assignment.process_instance_id` (Spec 030, R4/R12). Só designações
    efetivas: cargo laboratorial exige vínculo ativo (Spec 035, FR-004).
    """
    return (
        select(Assignment.role_key)
        .join(User, User.id == Assignment.user_id)
        .where(
            Assignment.user_id == user_id,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            User.deleted_at.is_(None),
            effective_assignment_clause(),
        )
    )


PARTICIPATING_LABORATORY_ROLE_KEY = 'participating_laboratory'


def laboratory_member_clause(user_id: UUID) -> ColumnElement[bool]:
    """O usuário é, efetivamente, do laboratório da execução (Spec 036, R8).

    Correlaciona com `ActivityInstance` e `ActivityRun` da consulta externa.
    """
    return exists(
        process_cargos_scope(user_id).where(
            Assignment.process_instance_id
            == ActivityInstance.process_instance_id,
            Assignment.role_key == PARTICIPATING_LABORATORY_ROLE_KEY,
            Assignment.laboratory_id == ActivityRun.laboratory_id,
        )
    )


async def is_process_manager(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> bool:
    """Gestão do processo: Admin, BraCVAM ou `group_manager` efetivo.

    Dispensa um laboratório e reabre uma execução (Spec 037, R1). Quem vê
    cada execução sai da matriz de acesso, não desta regra (Spec 051, R11).
    """
    return await has_platform_wide_access(
        session, user_id
    ) or await is_effective_group_manager(session, user_id, process_id)


async def laboratory_run_visibility_clause(
    session: AsyncSession, user_id: UUID
) -> ColumnElement[bool]:
    """Escopo de laboratório da tarefa no nível ver (Spec 051, FR-008).

    Execução única passa. A de um laboratório passa para quem é do
    laboratório ou tem cargo que vê a atividade em todos os laboratórios
    (`all_laboratories.view` da matriz). Junto com `activity_view_clause`,
    é `AccessMatrix.allows(..., 'view', ...)` em SQL.
    """
    cargos = await global_cargos(session, user_id)
    return matrix_laboratory_clause(user_id, cargos, 'view')


def matrix_grant_clause(
    user_id: UUID,
    cargos: Collection[str],
    level: Level,
    *,
    all_laboratories: bool = False,
) -> ColumnElement[bool]:
    """Algum cargo do usuário tem o nível na atividade (Spec 051, R5).

    Correlaciona com `ActivityInstance`. `cargos` são os cargos globais do
    usuário (`global_cargos`); os de processo vêm das designações efetivas
    no processo da atividade. Com `all_laboratories`, só os cargos que têm
    o nível em todos os laboratórios.
    """
    pairs = current_access_matrix().grant_pairs(
        level, all_laboratories=all_laboratories
    )
    global_keys = sorted({key for cargo, key in pairs if cargo in cargos})
    by_assignment = exists(
        process_cargos_scope(user_id).where(
            Assignment.process_instance_id
            == ActivityInstance.process_instance_id,
            tuple_(Assignment.role_key, ActivityInstance.key).in_(pairs),
        )
    )
    return or_(ActivityInstance.key.in_(global_keys), by_assignment)


def matrix_laboratory_clause(
    user_id: UUID, cargos: Collection[str], level: Level
) -> ColumnElement[bool]:
    """Escopo de laboratório da execução no nível (Spec 051, R3).

    Correlaciona com `ActivityInstance` e `ActivityRun`. Execução única não
    tem escopo; a de um laboratório exige um cargo com o nível em todos os
    laboratórios ou que o usuário seja do laboratório da execução.
    """
    return or_(
        ActivityRun.laboratory_id.is_(None),
        matrix_grant_clause(user_id, cargos, level, all_laboratories=True),
        laboratory_member_clause(user_id),
    )


async def effective_laboratory_ids(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> set[UUID]:
    """Laboratórios pelos quais o usuário é participante efetivo."""
    return set(
        await session.scalars(
            select(Assignment.laboratory_id)
            .join(User, User.id == Assignment.user_id)
            .where(
                Assignment.process_instance_id == process_id,
                Assignment.user_id == user_id,
                Assignment.role_key == PARTICIPATING_LABORATORY_ROLE_KEY,
                Assignment.revoked_at.is_(None),
                Assignment.deleted_at.is_(None),
                User.deleted_at.is_(None),
                effective_assignment_clause(),
            )
        )
    )


# Perfil global → cargo de atividade que ele concede em todo processo.
_GLOBAL_CARGO_BY_SYSTEM_KEY = {
    ADMINISTRATOR_SYSTEM_KEY: 'admin',
    BRACVAM_SYSTEM_KEY: 'bracvam',
}


async def global_cargos(session: AsyncSession, user_id: UUID) -> set[str]:
    """Cargos globais (`admin`, `bracvam`) vindos do perfil (Spec 030, R3)."""
    profiles = await active_profiles_for_user(session, user_id)
    return {
        _GLOBAL_CARGO_BY_SYSTEM_KEY[p.system_key]
        for p in profiles
        if p.system_key in _GLOBAL_CARGO_BY_SYSTEM_KEY
    }


async def global_cargo_holder_ids(
    session: AsyncSession, cargos: Iterable[str]
) -> set[UUID]:
    """Quem tem perfil ativo que dá um destes cargos globais (Spec 047)."""
    system_keys = [
        key
        for key, cargo in _GLOBAL_CARGO_BY_SYSTEM_KEY.items()
        if cargo in cargos
    ]
    if not system_keys:
        return set()
    return set(
        await session.scalars(
            select(UserAccessProfile.user_id)
            .join(
                AccessProfile,
                AccessProfile.id == UserAccessProfile.profile_id,
            )
            .where(
                AccessProfile.system_key.in_(system_keys),
                UserAccessProfile.deleted_at.is_(None),
                AccessProfile.deleted_at.is_(None),
            )
        )
    )


async def user_cargos(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> set[str]:
    """Cargos efetivos do usuário no processo (Spec 030, R4).

    Atribuições ativas no processo mais os cargos globais do perfil. É o
    conjunto consultado na matriz de acesso (Spec 051).
    """
    process_roles = set(
        await session.scalars(
            process_cargos_scope(user_id).where(
                Assignment.process_instance_id == process_id
            )
        )
    )
    if not process_roles and not await _is_active_user(session, user_id):
        return set()
    return process_roles | await global_cargos(session, user_id)


async def _is_active_user(session: AsyncSession, user_id: UUID) -> bool:
    return (
        await session.scalar(
            select(User.id).where(
                User.id == user_id, User.deleted_at.is_(None)
            )
        )
        is not None
    )


async def _role_assignment_editors(
    session: AsyncSession, process_id: UUID
) -> dict[str, frozenset[str]]:
    """Cargo designado por atribuição do processo → cargos que a editam.

    A atribuição de cada cargo vem da versão do template do processo, como em
    `role_assignment.find_role_assignment_activity`; quem a edita vem da
    matriz de acesso (Spec 051, FR-012).
    """
    payload = await session.scalar(
        select(ProcessTemplateVersion.definition_payload)
        .join(
            ProcessInstance,
            ProcessInstance.template_version_id == ProcessTemplateVersion.id,
        )
        .where(ProcessInstance.id == process_id)
    )
    matrix = current_access_matrix()
    return {
        a['target_role_key']: matrix.roles(a['key'], 'edit')
        for p in (payload or {}).get('phases', [])
        for a in p.get('activities', [])
        if a.get('activity_type') == 'role_assignment'
    }


async def can_manage_participants(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> bool:
    """Quem vê todos os participantes e eventos de designação do processo.

    Quem tem `process.participants.manage` (Admin e BraCVAM) ou um cargo no
    processo que edita alguma atribuição de cargo, como o Grupo Gestor
    (Spec 050, research R2).
    """
    if await has_permission(session, user_id, PROCESS_PARTICIPANTS_MANAGE):
        return True
    editors = await _role_assignment_editors(session, process_id)
    if not editors:
        return False
    cargos = await user_cargos(session, user_id, process_id)
    return any(cargos & roles for roles in editors.values())


async def can_manage_role_assignment(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    role_key: str,
) -> bool:
    """Autorização para designar, convidar, reenviar, revogar e concluir.

    Quem tem `process.participants.manage` gere qualquer cargo. Os demais
    gerem o cargo cuja atribuição o cargo deles edita no processo, sem
    conflito de interesse vigente (Spec 050, research R1 e R3).
    """
    if await has_permission(session, user_id, PROCESS_PARTICIPANTS_MANAGE):
        return True
    editors = (await _role_assignment_editors(session, process_id)).get(
        role_key
    )
    if not editors:
        return False
    if not await user_cargos(session, user_id, process_id) & editors:
        return False
    return not await has_current_conflict(session, user_id, process_id)


async def participant_read_scope(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> str | None:
    if await can_manage_participants(session, user_id, process_id):
        return 'manager'
    result = await session.scalar(
        select(Assignment.id)
        .where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user_id,
        )
        .limit(1)
    )
    return 'self' if result is not None else None


async def compute_effectiveness_map(
    session: AsyncSession, assignments: Sequence[Assignment]
) -> dict[UUID, bool]:
    """Efetividade exibida em `/auth/me` e na listagem de participantes.

    Consulta a mesma regra aplicada pela autorização
    (`effective_assignment_clause`), para que as duas nunca divirjam
    (Spec 035, FR-002).
    """
    if not assignments:
        return {}
    effective_ids = await effective_assignment_ids(
        session, [a.id for a in assignments]
    )
    return {a.id: a.id in effective_ids for a in assignments}


async def effective_assignment_ids(
    session: AsyncSession, assignment_ids: Iterable[UUID]
) -> set[UUID]:
    """Ids efetivos entre `assignment_ids`: ativa, usuário ativo e
    `effective_assignment_clause` (Spec 035, FR-001).
    """
    ids = list(assignment_ids)
    if not ids:
        return set()
    return set(
        await session.scalars(
            select(Assignment.id)
            .join(User, User.id == Assignment.user_id)
            .where(
                Assignment.id.in_(ids),
                Assignment.revoked_at.is_(None),
                Assignment.deleted_at.is_(None),
                User.deleted_at.is_(None),
                effective_assignment_clause(),
            )
        )
    )


async def latest_declarations_map(
    session: AsyncSession, assignment_ids: Sequence[UUID]
) -> dict[UUID, ConflictInterestDeclaration]:
    if not assignment_ids:
        return {}
    result = await session.scalars(
        select(ConflictInterestDeclaration)
        .where(ConflictInterestDeclaration.assignment_id.in_(assignment_ids))
        .distinct(ConflictInterestDeclaration.assignment_id)
        .order_by(
            ConflictInterestDeclaration.assignment_id,
            ConflictInterestDeclaration.declared_at.desc(),
            ConflictInterestDeclaration.id.desc(),
        )
    )
    return {row.assignment_id: row for row in result}


async def declarations_by_assignment(
    session: AsyncSession, assignment_ids: Sequence[UUID]
) -> dict[UUID, list[ConflictInterestDeclaration]]:
    grouped: dict[UUID, list[ConflictInterestDeclaration]] = {
        assignment_id: [] for assignment_id in assignment_ids
    }
    if not assignment_ids:
        return grouped
    result = await session.scalars(
        select(ConflictInterestDeclaration)
        .where(ConflictInterestDeclaration.assignment_id.in_(assignment_ids))
        .order_by(
            ConflictInterestDeclaration.declared_at.asc(),
            ConflictInterestDeclaration.id.asc(),
        )
    )
    for row in result:
        grouped[row.assignment_id].append(row)
    return grouped


async def has_current_conflict(
    session: AsyncSession, user_id: UUID, process_id: UUID
) -> bool:
    latest = (
        select(
            ConflictInterestDeclaration.assignment_id,
            ConflictInterestDeclaration.has_conflict,
        )
        .join(
            Assignment,
            Assignment.id == ConflictInterestDeclaration.assignment_id,
        )
        .where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user_id,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
        )
        .distinct(ConflictInterestDeclaration.assignment_id)
        .order_by(
            ConflictInterestDeclaration.assignment_id,
            ConflictInterestDeclaration.declared_at.desc(),
            ConflictInterestDeclaration.id.desc(),
        )
        .subquery()
    )
    count = await session.scalar(
        select(func.count())
        .select_from(latest)
        .where(latest.c.has_conflict.is_(True))
    )
    return (count or 0) > 0


def current_conflict_clause(user_id: UUID) -> ColumnElement[bool]:
    """Conflito vigente do usuário no processo da atividade, em SQL.

    Mesma regra de `has_current_conflict`, correlacionada por
    `ActivityInstance.process_instance_id` para filtrar listas (Spec 032,
    R2): a última declaração de uma atribuição ativa do usuário no processo
    diz que há conflito.
    """
    newer = aliased(ConflictInterestDeclaration)
    return exists(
        select(ConflictInterestDeclaration.id)
        .join(
            Assignment,
            Assignment.id == ConflictInterestDeclaration.assignment_id,
        )
        .where(
            Assignment.process_instance_id
            == ActivityInstance.process_instance_id,
            Assignment.user_id == user_id,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            ConflictInterestDeclaration.has_conflict.is_(True),
            ~exists(
                select(newer.id).where(
                    newer.assignment_id
                    == ConflictInterestDeclaration.assignment_id,
                    or_(
                        newer.declared_at
                        > ConflictInterestDeclaration.declared_at,
                        and_(
                            newer.declared_at
                            == ConflictInterestDeclaration.declared_at,
                            newer.id > ConflictInterestDeclaration.id,
                        ),
                    ),
                )
            ),
        )
    )


async def can_manage_process_templates(
    session: AsyncSession, user_id: UUID
) -> bool:
    """Verifica se o usuário possui autorização para gerenciar

    e editar templates de processos e formulários.

    Administrador (`system_key`) sempre pode; do contrário, exige a
    permissão discreta `FORM_TEMPLATES_MANAGE` (Issue #39) — nunca
    `rbac.read` (permissão de leitura do RBAC) nem o nome de exibição do
    perfil, os dois critérios indevidos que esta função aceitava antes.
    """
    profiles = await active_profiles_for_user(session, user_id)
    if any(p.system_key == ADMINISTRATOR_SYSTEM_KEY for p in profiles):
        return True
    return await has_permission(session, user_id, FORM_TEMPLATES_MANAGE)


async def task_can_act_clause(
    session: AsyncSession, user_id: UUID
) -> ColumnElement[bool]:
    """O usuário pode agir na atividade da tarefa (Spec 032, R1).

    `AccessMatrix.allows(..., 'edit', ...)` em SQL, como
    `require_activity_access(..., 'edit')` e `require_laboratory_run_access`:
    algum cargo do usuário edita a atividade na matriz, no escopo de
    laboratório da execução (issue #86), e ele não tem conflito de interesse
    vigente no processo.
    """
    cargos = await global_cargos(session, user_id)
    return and_(
        matrix_grant_clause(user_id, cargos, 'edit'),
        matrix_laboratory_clause(user_id, cargos, 'edit'),
        ~current_conflict_clause(user_id),
    )


AccessLevel = Literal['view', 'edit']


async def require_activity_access(
    session: AsyncSession,
    user_id: UUID,
    activity: ActivityInstance,
    level: AccessLevel,
) -> None:
    """Exige a concessão da matriz de acesso na atividade (Spec 051).

    Sem ver → "não encontrado", sem revelar a atividade (FR-017). Vê mas não
    edita → proibido (FR-018). Conflito de interesse vigente bloqueia a
    edição acima de qualquer concessão (FR-022). O escopo de laboratório
    fica em `require_laboratory_run_access`.
    """
    cargos = await user_cargos(session, user_id, activity.process_instance_id)
    await _check_activity_access(session, user_id, activity, level, cargos)


async def can_view_activity(
    session: AsyncSession, user_id: UUID, activity: ActivityInstance
) -> bool:
    cargos = await user_cargos(session, user_id, activity.process_instance_id)
    return current_access_matrix().allows(cargos, activity.key, 'view')


async def _check_activity_access(
    session: AsyncSession,
    user_id: UUID,
    activity: ActivityInstance,
    level: AccessLevel,
    cargos: set[str],
) -> None:
    """`require_activity_access` com os cargos já lidos."""
    matrix = current_access_matrix()
    if not matrix.allows(cargos, activity.key, 'view'):
        raise NotFoundError(f'Atividade {activity.key!r} não encontrada.')
    if level == 'view':
        return
    if await has_current_conflict(
        session, user_id, activity.process_instance_id
    ):
        raise AuthorizationError(
            'Usuário com conflito de interesse vigente neste processo.'
        )
    if not matrix.allows(cargos, activity.key, 'edit'):
        raise AuthorizationError(
            f'Sem permissão para editar a atividade {activity.key!r}.'
        )


# Spec 037 (R2): mesma resposta para a execução de outro laboratório e para
# a execução que não existe.
LABORATORY_RUN_NOT_FOUND = 'Execução do laboratório não encontrada.'


async def require_laboratory_run_access(
    session: AsyncSession,
    user_id: UUID,
    act: ActivityInstance,
    run: ActivityRun,
    level: AccessLevel = 'edit',
) -> None:
    """Acesso à execução de um laboratório (Spec 036 R8; Spec 051 R3).

    Primeiro a concessão da atividade. Depois o escopo de laboratório da
    matriz: quem é do laboratório da execução, ou tem o nível em todos os
    laboratórios, passa. Quem não vê a execução recebe a mesma resposta de
    um laboratório sem execução (FR-001); quem vê e não age nela, proibido.
    """
    cargos = await user_cargos(session, user_id, act.process_instance_id)
    await _check_activity_access(session, user_id, act, level, cargos)
    if run.laboratory_id is None:
        return
    matrix = current_access_matrix()
    laboratories = await effective_laboratory_ids(
        session, user_id, act.process_instance_id
    )

    def reaches(scope: AccessLevel) -> bool:
        return matrix.allows(
            cargos, act.key, scope, run.laboratory_id, laboratories
        )

    if not reaches('view'):
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    if not reaches(level):
        raise AuthorizationError(
            'Só o próprio laboratório age na execução dele.'
        )
