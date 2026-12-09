from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from pivma.core import adhoc_evaluation_service
from pivma.core.authorization import (
    ADMINISTRATOR_SYSTEM_KEY,
    RBAC_ASSIGNMENTS_MANAGE,
    RBAC_PROFILES_MANAGE,
    RBAC_READ,
    LastAdministratorError,
    active_profile_permissions,
    active_profiles_for_user,
    effective_permission_codes,
    ensure_administrator_remains,
    lock_administrator_profile,
    replace_profile_permissions,
)
from pivma.core.database.models import (
    AccessProfile,
    Permission,
    RbacChange,
    User,
    UserAccessProfile,
)
from pivma.core.errors import api_error
from pivma.core.listing import (
    PageQuery,
    PerPageQuery,
    build_pagination,
    paginate_query,
)
from pivma.core.process_engine import ConflictError
from pivma.core.references import (
    audit_detail,
    audit_user_refs,
    user_refs,
)
from pivma.dependencies import (
    Session,
    TrustedOrigin,
    lock_accounts,
    require_permission,
)
from pivma.schemas import (
    NoFilters,
    PermissionListResponse,
    PermissionPublic,
    ProfileAssignmentPublic,
    ProfileCreate,
    ProfileDetail,
    ProfileListResponse,
    ProfilePublic,
    ProfileRef,
    ProfileUpdate,
    RbacChangeListResponse,
    RbacChangePublic,
    SortApplied,
    UserAccess,
)

router = APIRouter(prefix='/rbac', tags=['rbac'])
ReadUser = Annotated[User, Depends(require_permission(RBAC_READ))]
ProfileManager = Annotated[
    User, Depends(require_permission(RBAC_PROFILES_MANAGE))
]
AssignmentManager = Annotated[
    User, Depends(require_permission(RBAC_ASSIGNMENTS_MANAGE))
]


def conflict(detail: str, code: str = 'conflict') -> HTTPException:
    return api_error(HTTPStatus.CONFLICT, code, detail)


def not_found(detail: str) -> HTTPException:
    return api_error(HTTPStatus.NOT_FOUND, 'not_found', detail)


def value_error_conflict(exc: ValueError) -> HTTPException:
    code = (
        'last_administrator'
        if isinstance(exc, LastAdministratorError)
        else 'conflict'
    )
    return conflict(str(exc), code)


async def profile_public(
    session: Session, profile: AccessProfile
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


def change(
    action: str, target_type: str, target_id: UUID, actor_id: UUID | None
) -> RbacChange:
    item = RbacChange(
        action=action, target_type=target_type, target_id=target_id
    )
    if actor_id is not None:
        item.set_creation_audit(actor_id)
    return item


async def commit_or_conflict(session: Session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise conflict(
            'O estado atual do RBAC conflita com a operação.'
        ) from exc


async def flush_or_conflict(session: Session) -> None:
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise conflict(
            'O estado atual do RBAC conflita com a operação.'
        ) from exc


@router.get('/permissions', response_model=PermissionListResponse)
async def list_permissions(
    session: Session,
    actor: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    del actor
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


@router.get('/profiles', response_model=ProfileListResponse)
async def list_profiles(
    session: Session,
    actor: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    del actor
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


@router.post(
    '/profiles', status_code=HTTPStatus.CREATED, response_model=ProfileDetail
)
async def create_profile(
    payload: ProfileCreate,
    session: Session,
    actor: ProfileManager,
    origin: TrustedOrigin,
):
    del origin
    official = await session.scalar(
        select(AccessProfile).where(
            AccessProfile.system_key.is_not(None),
            AccessProfile.name.ilike(payload.name),
        )
    )
    if official is not None:
        raise conflict('Nome reservado a um perfil oficial.', 'duplicate')
    profile = AccessProfile(
        name=payload.name, description=payload.description, system_key=None
    )
    profile.set_creation_audit(actor.id)
    session.add(profile)
    await flush_or_conflict(session)
    try:
        await replace_profile_permissions(
            session, profile, payload.permission_codes, actor.id
        )
    except ValueError as exc:
        await session.rollback()
        raise value_error_conflict(exc) from exc
    session.add(change('profile.created', 'profile', profile.id, actor.id))
    if payload.permission_codes:
        session.add(
            change(
                'profile.permissions_replaced',
                'profile_permissions',
                profile.id,
                actor.id,
            )
        )
    await commit_or_conflict(session)
    await session.refresh(profile)
    return await audit_detail(
        session, await profile_public(session, profile), ProfileDetail, profile
    )


@router.patch('/profiles/{profile_id}', response_model=ProfileDetail)
async def update_profile(
    profile_id: UUID,
    payload: ProfileUpdate,
    session: Session,
    actor: ProfileManager,
    origin: TrustedOrigin,
):
    del origin
    await lock_accounts(session, actor)
    await lock_administrator_profile(session, profile_id)
    # `FOR UPDATE` espera a concessão e a designação em curso (FR-028).
    profile = await session.scalar(
        select(AccessProfile)
        .where(AccessProfile.id == profile_id)
        .with_for_update()
    )
    if profile is None:
        raise not_found('Perfil não encontrado.')
    if profile.deleted_at is not None:
        raise conflict('Perfil inativo.', 'inactive_entity')
    if payload.permission_codes:
        try:
            await adhoc_evaluation_service.ensure_holders_not_evaluators(
                session, profile.id
            )
        except ConflictError as exc:
            raise conflict(str(exc), exc.code) from exc
    if payload.name is not None:
        if profile.system_key is not None:
            raise conflict('O nome de um perfil oficial não pode mudar.')
        official = await session.scalar(
            select(AccessProfile.id).where(
                AccessProfile.system_key.is_not(None),
                AccessProfile.name.ilike(payload.name),
            )
        )
        if official is not None:
            raise conflict('Nome reservado a um perfil oficial.', 'duplicate')
        profile.name = payload.name
    if payload.description is not None:
        profile.description = payload.description
    if payload.name is not None or payload.description is not None:
        profile.set_update_audit(actor.id)
        session.add(change('profile.updated', 'profile', profile.id, actor.id))
    if payload.permission_codes is not None:
        try:
            await replace_profile_permissions(
                session, profile, payload.permission_codes, actor.id
            )
            await ensure_administrator_remains(session)
        except ValueError as exc:
            await session.rollback()
            raise value_error_conflict(exc) from exc
        session.add(
            change(
                'profile.permissions_replaced',
                'profile_permissions',
                profile.id,
                actor.id,
            )
        )
    await commit_or_conflict(session)
    await session.refresh(profile)
    return await audit_detail(
        session, await profile_public(session, profile), ProfileDetail, profile
    )


@router.delete('/profiles/{profile_id}', status_code=HTTPStatus.NO_CONTENT)
async def deactivate_profile(
    profile_id: UUID,
    session: Session,
    actor: ProfileManager,
    origin: TrustedOrigin,
) -> Response:
    del origin
    await lock_accounts(session, actor)
    await lock_administrator_profile(session, profile_id)
    profile = await session.scalar(
        select(AccessProfile).where(AccessProfile.id == profile_id)
    )
    if profile is None:
        raise not_found('Perfil não encontrado.')
    if profile.deleted_at is not None:
        raise conflict('Perfil inativo.', 'inactive_entity')
    if profile.system_key == ADMINISTRATOR_SYSTEM_KEY:
        raise conflict('O perfil Administrador não pode ser desativado.')
    profile.set_deletion_audit(actor.id)
    await session.flush()
    try:
        await ensure_administrator_remains(session)
    except ValueError as exc:
        await session.rollback()
        raise value_error_conflict(exc) from exc
    session.add(change('profile.deactivated', 'profile', profile.id, actor.id))
    await commit_or_conflict(session)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get('/users/{user_id}/access', response_model=UserAccess)
async def get_user_access(user_id: UUID, session: Session, actor: ReadUser):
    del actor
    user = await session.scalar(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    )
    if user is None:
        raise not_found('Usuário não encontrado.')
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


@router.post(
    '/users/{user_id}/profiles/{profile_id}',
    status_code=HTTPStatus.CREATED,
    response_model=ProfileAssignmentPublic,
)
async def grant_profile(
    user_id: UUID,
    profile_id: UUID,
    session: Session,
    actor: AssignmentManager,
    origin: TrustedOrigin,
):
    del origin
    # Travas contra o parecerista ad hoc com permissão (Spec 056, FR-028):
    # a conta em `FOR UPDATE` espera a designação simultânea, e o perfil
    # em `KEY SHARE` faz a edição das permissões esperar esta concessão.
    # As contas travam antes do perfil. Conta ou perfil inativo é
    # encontrado e responde `409 inactive_entity`.
    user = await lock_accounts(session, actor, user_id)
    profile = await session.scalar(
        select(AccessProfile)
        .where(AccessProfile.id == profile_id)
        .with_for_update(key_share=True)
        .execution_options(skip_soft_delete_filter=True)
    )
    if user is None or profile is None:
        raise not_found('Usuário ou perfil não encontrado.')
    if user.deleted_at is not None or profile.deleted_at is not None:
        raise conflict('Usuário ou perfil inativo.', 'inactive_entity')
    if await active_profile_permissions(
        session, profile.id, system_key=profile.system_key
    ):
        try:
            await adhoc_evaluation_service.ensure_not_active_evaluator(
                session, [user_id]
            )
        except ConflictError as exc:
            raise conflict(str(exc), exc.code) from exc
    assignment = UserAccessProfile(user_id=user_id, profile_id=profile_id)
    assignment.set_creation_audit(actor.id)
    session.add(assignment)
    await flush_or_conflict(session)
    session.add(
        change('assignment.granted', 'assignment', assignment.id, actor.id)
    )
    await commit_or_conflict(session)
    await session.refresh(assignment)
    people = await user_refs(
        session, [user_id, assignment.created_by, assignment.deleted_by]
    )
    return ProfileAssignmentPublic(
        id=assignment.id,
        user_id=user_id,
        user=people[user_id],
        profile_id=profile_id,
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


@router.delete(
    '/users/{user_id}/profiles/{profile_id}', status_code=HTTPStatus.NO_CONTENT
)
async def revoke_profile(
    user_id: UUID,
    profile_id: UUID,
    session: Session,
    actor: AssignmentManager,
    origin: TrustedOrigin,
) -> Response:
    del origin
    await lock_accounts(session, actor)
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
        raise not_found('Atribuição não encontrada.')
    assignment.set_deletion_audit(actor.id)
    await session.flush()
    try:
        await ensure_administrator_remains(session)
    except ValueError as exc:
        await session.rollback()
        raise value_error_conflict(exc) from exc
    session.add(
        change('assignment.revoked', 'assignment', assignment.id, actor.id)
    )
    await commit_or_conflict(session)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get('/changes', response_model=RbacChangeListResponse)
async def list_changes(
    session: Session,
    actor: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    del actor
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
