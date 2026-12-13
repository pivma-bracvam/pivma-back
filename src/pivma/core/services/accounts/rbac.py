"""Perfis de acesso, permissões, concessões e o histórico do RBAC.

Quem chama trava as contas (`lock_accounts`) antes e faz o commit depois.
"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import (
    ADMINISTRATOR_SYSTEM_KEY,
    active_profile_permissions,
    active_profiles_for_user,
    effective_permission_codes,
    ensure_administrator_remains,
    lock_administrator_profile,
    replace_profile_permissions,
)
from pivma.core.errors import ConflictError, NotFoundError
from pivma.core.listing import build_pagination, paginate_query
from pivma.core.references import audit_detail, audit_user_refs, user_refs
from pivma.core.schemas.accounts import (
    PermissionListResponse,
    PermissionPublic,
    ProfileAssignmentPublic,
    ProfileCreate,
    ProfileDetail,
    ProfileListResponse,
    ProfilePublic,
    ProfileUpdate,
    RbacChangeListResponse,
    RbacChangePublic,
    UserAccess,
)
from pivma.core.schemas.common import NoFilters, ProfileRef, SortApplied
from pivma.core.services.conclusion import adhoc_evaluation
from pivma.infra.db.models import (
    AccessProfile,
    Permission,
    RbacChange,
    User,
    UserAccessProfile,
)

RBAC_CONFLICT = 'O estado atual do RBAC conflita com a operação.'


async def profile_public(
    session: AsyncSession, profile: AccessProfile
) -> ProfilePublic:
    return ProfilePublic(
        id=profile.id,
        name=profile.name,
        description=profile.description,
        active=profile.deleted_at is None,
        official=profile.system_key is not None,
        permission_codes=await active_profile_permissions(
            session, profile.id, system_key=profile.system_key
        ),
        created_by=profile.created_by,
        created_at=profile.created_at,
        updated_by=profile.updated_by,
        updated_at=profile.updated_at,
        deleted_by=profile.deleted_by,
        deleted_at=profile.deleted_at,
    )


async def profile_detail(
    session: AsyncSession, profile: AccessProfile
) -> ProfileDetail:
    return await audit_detail(
        session, await profile_public(session, profile), ProfileDetail, profile
    )


def change(
    action: str, target_type: str, target_id: UUID, actor_id: UUID | None
) -> RbacChange:
    item = RbacChange(
        action=action, target_type=target_type, target_id=target_id
    )
    if actor_id is not None:
        item.set_creation_audit(actor_id)
    return item


async def flush_or_conflict(session: AsyncSession) -> None:
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError(RBAC_CONFLICT, code='conflict') from exc


async def list_permissions(
    session: AsyncSession, *, page: int, per_page: int
) -> PermissionListResponse:
    items, total = await paginate_query(
        session,
        select(Permission),
        order_by=(Permission.code,),
        page=page,
        per_page=per_page,
    )
    return PermissionListResponse(
        data=[
            PermissionPublic.model_validate(i, from_attributes=True)
            for i in items
        ],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='code', order='asc'),
    )


async def list_profiles(
    session: AsyncSession, *, page: int, per_page: int
) -> ProfileListResponse:
    profiles, total = await paginate_query(
        session,
        select(AccessProfile),
        order_by=(AccessProfile.name, AccessProfile.id),
        page=page,
        per_page=per_page,
    )
    return ProfileListResponse(
        data=[await profile_public(session, profile) for profile in profiles],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='name', order='asc'),
    )


async def create_profile(
    session: AsyncSession, actor_id: UUID, payload: ProfileCreate
) -> AccessProfile:
    official = await session.scalar(
        select(AccessProfile).where(
            AccessProfile.system_key.is_not(None),
            AccessProfile.name.ilike(payload.name),
        )
    )
    if official is not None:
        raise ConflictError(
            'Nome reservado a um perfil oficial.', code='duplicate'
        )
    profile = AccessProfile(
        name=payload.name, description=payload.description, system_key=None
    )
    profile.set_creation_audit(actor_id)
    session.add(profile)
    await flush_or_conflict(session)
    await replace_profile_permissions(
        session, profile, payload.permission_codes, actor_id
    )
    session.add(change('profile.created', 'profile', profile.id, actor_id))
    if payload.permission_codes:
        session.add(
            change(
                'profile.permissions_replaced',
                'profile_permissions',
                profile.id,
                actor_id,
            )
        )
    return profile


async def update_profile(
    session: AsyncSession,
    actor_id: UUID,
    profile_id: UUID,
    payload: ProfileUpdate,
) -> AccessProfile:
    await lock_administrator_profile(session, profile_id)
    # `FOR UPDATE` espera a concessão e a designação em curso (FR-028).
    profile = await session.scalar(
        select(AccessProfile)
        .where(AccessProfile.id == profile_id)
        .with_for_update()
    )
    if profile is None:
        raise NotFoundError('Perfil não encontrado.')
    if profile.deleted_at is not None:
        raise ConflictError('Perfil inativo.', code='inactive_entity')
    if payload.permission_codes:
        await adhoc_evaluation.ensure_holders_not_evaluators(
            session, profile.id
        )
    if payload.name is not None:
        if profile.system_key is not None:
            raise ConflictError(
                'O nome de um perfil oficial não pode mudar.', code='conflict'
            )
        official = await session.scalar(
            select(AccessProfile.id).where(
                AccessProfile.system_key.is_not(None),
                AccessProfile.name.ilike(payload.name),
            )
        )
        if official is not None:
            raise ConflictError(
                'Nome reservado a um perfil oficial.', code='duplicate'
            )
        profile.name = payload.name
    if payload.description is not None:
        profile.description = payload.description
    if payload.name is not None or payload.description is not None:
        profile.set_update_audit(actor_id)
        session.add(change('profile.updated', 'profile', profile.id, actor_id))
    if payload.permission_codes is not None:
        await replace_profile_permissions(
            session, profile, payload.permission_codes, actor_id
        )
        await ensure_administrator_remains(session)
        session.add(
            change(
                'profile.permissions_replaced',
                'profile_permissions',
                profile.id,
                actor_id,
            )
        )
    return profile


async def deactivate_profile(
    session: AsyncSession, actor_id: UUID, profile_id: UUID
) -> None:
    await lock_administrator_profile(session, profile_id)
    profile = await session.scalar(
        select(AccessProfile).where(AccessProfile.id == profile_id)
    )
    if profile is None:
        raise NotFoundError('Perfil não encontrado.')
    if profile.deleted_at is not None:
        raise ConflictError('Perfil inativo.', code='inactive_entity')
    if profile.system_key == ADMINISTRATOR_SYSTEM_KEY:
        raise ConflictError(
            'O perfil Administrador não pode ser desativado.', code='conflict'
        )
    profile.set_deletion_audit(actor_id)
    await session.flush()
    await ensure_administrator_remains(session)
    session.add(change('profile.deactivated', 'profile', profile.id, actor_id))


async def get_user_access(session: AsyncSession, user_id: UUID) -> UserAccess:
    user = await session.scalar(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    )
    if user is None:
        raise NotFoundError('Usuário não encontrado.')
    profiles = await active_profiles_for_user(session, user_id)
    return UserAccess(
        user_id=user_id,
        profiles=[
            ProfileRef(id=item.id, name=item.name, active=True)
            for item in profiles
        ],
        effective_permissions=await effective_permission_codes(
            session, user_id
        ),
    )


async def grant_profile(
    session: AsyncSession,
    actor_id: UUID,
    user: User | None,
    profile_id: UUID,
) -> tuple[UserAccessProfile, AccessProfile]:
    """Concede o perfil à conta já travada por quem chama.

    O perfil em `KEY SHARE` faz a edição das permissões esperar esta
    concessão (Spec 056, FR-028). Conta ou perfil inativo é encontrado e
    responde `409 inactive_entity`.
    """
    profile = await session.scalar(
        select(AccessProfile)
        .where(AccessProfile.id == profile_id)
        .with_for_update(key_share=True)
        .execution_options(skip_soft_delete_filter=True)
    )
    if user is None or profile is None:
        raise NotFoundError('Usuário ou perfil não encontrado.')
    if user.deleted_at is not None or profile.deleted_at is not None:
        raise ConflictError(
            'Usuário ou perfil inativo.', code='inactive_entity'
        )
    if await active_profile_permissions(
        session, profile.id, system_key=profile.system_key
    ):
        await adhoc_evaluation.ensure_not_active_evaluator(session, [user.id])
    assignment = UserAccessProfile(user_id=user.id, profile_id=profile_id)
    assignment.set_creation_audit(actor_id)
    session.add(assignment)
    await flush_or_conflict(session)
    session.add(
        change('assignment.granted', 'assignment', assignment.id, actor_id)
    )
    return assignment, profile


async def assignment_public(
    session: AsyncSession,
    assignment: UserAccessProfile,
    profile: AccessProfile,
) -> ProfileAssignmentPublic:
    user_id = assignment.user_id
    people = await user_refs(
        session, [user_id, assignment.created_by, assignment.deleted_by]
    )
    return ProfileAssignmentPublic(
        id=assignment.id,
        user_id=user_id,
        user=people[user_id],
        profile_id=profile.id,
        profile=ProfileRef(
            id=profile.id,
            name=profile.name,
            active=profile.deleted_at is None,
        ),
        created_by=assignment.created_by,
        created_at=assignment.created_at,
        active=True,
        deleted_by=assignment.deleted_by,
        deleted_at=assignment.deleted_at,
        **audit_user_refs(
            people,
            created_by=assignment.created_by,
            deleted_by=assignment.deleted_by,
        ),
    )


async def revoke_profile(
    session: AsyncSession, actor_id: UUID, user_id: UUID, profile_id: UUID
) -> None:
    # O Administrador trava antes do vínculo: a concessão simultânea do
    # mesmo perfil segura o perfil e espera o vínculo (FR-028).
    await lock_administrator_profile(session)
    assignment = await session.scalar(
        select(UserAccessProfile)
        .where(
            UserAccessProfile.user_id == user_id,
            UserAccessProfile.profile_id == profile_id,
            UserAccessProfile.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if assignment is None:
        raise NotFoundError('Atribuição não encontrada.')
    assignment.set_deletion_audit(actor_id)
    await session.flush()
    await ensure_administrator_remains(session)
    session.add(
        change('assignment.revoked', 'assignment', assignment.id, actor_id)
    )


async def list_changes(
    session: AsyncSession, *, page: int, per_page: int
) -> RbacChangeListResponse:
    items, total = await paginate_query(
        session,
        select(RbacChange),
        order_by=(RbacChange.created_at.desc(), RbacChange.id.desc()),
        page=page,
        per_page=per_page,
    )
    actors = await user_refs(session, (item.created_by for item in items))
    return RbacChangeListResponse(
        data=[
            RbacChangePublic(
                id=item.id,
                action=item.action,
                target_type=item.target_type,
                target_id=item.target_id,
                actor_user_id=item.created_by,
                actor=actors.get(item.created_by),
                occurred_at=item.created_at,
            )
            for item in items
        ],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='occurred_at', order='desc'),
    )
