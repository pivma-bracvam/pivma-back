from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.exc import IntegrityError

from pivma.api.deps import (
    PageQuery,
    PerPageQuery,
    Session,
    TrustedOrigin,
    lock_accounts,
    require_permission,
)
from pivma.api.errors import api_error
from pivma.core.access.authorization import (
    RBAC_ASSIGNMENTS_MANAGE,
    RBAC_PROFILES_MANAGE,
    RBAC_READ,
)
from pivma.core.schemas.accounts import (
    PermissionListResponse,
    ProfileAssignmentPublic,
    ProfileCreate,
    ProfileDetail,
    ProfileListResponse,
    ProfileUpdate,
    RbacChangeListResponse,
    UserAccess,
)
from pivma.core.services.accounts import rbac
from pivma.infra.db.models import User

router = APIRouter(prefix='/rbac', tags=['rbac'])
ReadUser = Annotated[User, Depends(require_permission(RBAC_READ))]
ProfileManager = Annotated[
    User, Depends(require_permission(RBAC_PROFILES_MANAGE))
]
AssignmentManager = Annotated[
    User, Depends(require_permission(RBAC_ASSIGNMENTS_MANAGE))
]


async def commit_or_conflict(session: Session) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise api_error(
            HTTPStatus.CONFLICT, 'conflict', rbac.RBAC_CONFLICT
        ) from exc


@router.get('/permissions', response_model=PermissionListResponse)
async def list_permissions(
    session: Session,
    actor: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    del actor
    return await rbac.list_permissions(session, page=page, per_page=per_page)


@router.get('/profiles', response_model=ProfileListResponse)
async def list_profiles(
    session: Session,
    actor: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    del actor
    return await rbac.list_profiles(session, page=page, per_page=per_page)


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
    profile = await rbac.create_profile(session, actor.id, payload)
    await commit_or_conflict(session)
    await session.refresh(profile)
    return await rbac.profile_detail(session, profile)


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
    profile = await rbac.update_profile(session, actor.id, profile_id, payload)
    await commit_or_conflict(session)
    await session.refresh(profile)
    return await rbac.profile_detail(session, profile)


@router.delete('/profiles/{profile_id}', status_code=HTTPStatus.NO_CONTENT)
async def deactivate_profile(
    profile_id: UUID,
    session: Session,
    actor: ProfileManager,
    origin: TrustedOrigin,
) -> Response:
    del origin
    await lock_accounts(session, actor)
    await rbac.deactivate_profile(session, actor.id, profile_id)
    await commit_or_conflict(session)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get('/users/{user_id}/access', response_model=UserAccess)
async def get_user_access(user_id: UUID, session: Session, actor: ReadUser):
    del actor
    return await rbac.get_user_access(session, user_id)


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
    # a conta em `FOR UPDATE` espera a designação simultânea. As contas
    # travam antes do perfil.
    user = await lock_accounts(session, actor, user_id)
    assignment, profile = await rbac.grant_profile(
        session, actor.id, user, profile_id
    )
    await commit_or_conflict(session)
    await session.refresh(assignment)
    return await rbac.assignment_public(session, assignment, profile)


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
    await rbac.revoke_profile(session, actor.id, user_id, profile_id)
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
    return await rbac.list_changes(session, page=page, per_page=per_page)
