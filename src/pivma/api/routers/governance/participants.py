from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.core.listing import build_pagination
from pivma.core.schemas.common import NoFilters, ParticipantRole, SortApplied
from pivma.core.schemas.governance import (
    ConflictDeclarationCreate,
    ConflictDeclarationPublic,
    InviteCreate,
    InviteCreatedResponse,
    InviteListResponse,
    InvitePublic,
    ParticipantAssignmentCreate,
    ParticipantAssignmentPublic,
    ParticipantCandidateListResponse,
    ParticipantHistoryListResponse,
    ParticipantListResponse,
    RoleAssignmentCompletionResponse,
)
from pivma.core.services.governance import invites, participants

router = APIRouter(prefix='/processes', tags=['Process Participants'])


@router.get(
    '/{process_id}/participants/candidates',
    response_model=ParticipantCandidateListResponse,
    status_code=HTTPStatus.OK,
)
async def list_participant_candidates(  # noqa: PLR0913, PLR0917
    process_id: UUID,
    role_key: ParticipantRole,
    session: Session,
    current_user: CurrentUser,
    laboratory_id: UUID | None = None,
    search: Annotated[str | None, Query()] = None,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    data, total = await participants.list_role_candidates(
        session,
        current_user.id,
        process_id,
        role_key,
        laboratory_id=laboratory_id,
        search=search,
        page=page,
        per_page=per_page,
    )
    return ParticipantCandidateListResponse(
        data=data,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='full_name', order='asc'),
    )


@router.get(
    '/{process_id}/participants',
    response_model=ParticipantListResponse,
    status_code=HTTPStatus.OK,
)
async def list_participants(
    process_id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    data, total = await participants.list_participants(
        session, current_user.id, process_id, page, per_page
    )
    return ParticipantListResponse(
        data=data,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='assigned_at', order='desc'),
    )


@router.post(
    '/{process_id}/participants',
    response_model=ParticipantAssignmentPublic,
    status_code=HTTPStatus.CREATED,
)
async def create_participant(
    process_id: UUID,
    payload: ParticipantAssignmentCreate,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    assignment = await participants.add_participant(
        session,
        settings,
        current_user.id,
        process_id,
        payload.user_id,
        payload.role_key,
        payload.laboratory_id,
    )

    await session.commit()
    await session.refresh(assignment)

    publics = await participants.participant_publics(
        session, process_id, [assignment]
    )
    return publics[0]


@router.delete(
    '/{process_id}/participants/{assignment_id}',
    status_code=HTTPStatus.NO_CONTENT,
)
async def revoke_participant(
    process_id: UUID,
    assignment_id: UUID,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
) -> Response:
    await participants.revoke_assignment(
        session, current_user.id, process_id, assignment_id
    )
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(
    '/{process_id}/participants/roles/{role_key}/complete',
    response_model=RoleAssignmentCompletionResponse,
    status_code=HTTPStatus.OK,
)
async def complete_participant_role(
    process_id: UUID,
    role_key: str,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    """Declara concluída a atribuição do cargo (Spec 042, research R14)."""
    act, run = await participants.complete_role(
        session, current_user.id, process_id, role_key
    )

    await session.commit()
    return RoleAssignmentCompletionResponse(
        activity_key=act.key, run_number=run.run_number, status=act.status
    )


@router.post(
    '/{process_id}/participants/{assignment_id}/conflicts',
    response_model=ConflictDeclarationPublic,
    status_code=HTTPStatus.CREATED,
)
async def declare_conflict(
    process_id: UUID,
    assignment_id: UUID,
    payload: ConflictDeclarationCreate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    declaration = await participants.declare_conflict(
        session,
        current_user.id,
        process_id,
        assignment_id,
        payload.has_conflict,
        payload.justification,
    )
    await session.commit()
    await session.refresh(declaration)

    return participants.declaration_public(declaration)


@router.get(
    '/{process_id}/participants/history',
    response_model=ParticipantHistoryListResponse,
    status_code=HTTPStatus.OK,
)
async def get_participant_history(
    process_id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    items, total = await participants.participant_history(
        session, current_user.id, process_id, page, per_page
    )
    return ParticipantHistoryListResponse(
        data=items,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='assigned_at', order='desc'),
    )


# ==========================================
# ROLE ASSIGNMENT INVITES (Spec 028)
# ==========================================


@router.post(
    '/{process_id}/participants/invites',
    response_model=InviteCreatedResponse,
    status_code=HTTPStatus.CREATED,
)
async def create_participant_invite(
    process_id: UUID,
    payload: InviteCreate,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    invite, token = await invites.add_invite(
        session, settings, current_user.id, process_id, payload
    )

    await session.commit()
    await session.refresh(invite)
    return await invites.invite_public(session, invite, token=token)


@router.get(
    '/{process_id}/participants/invites',
    response_model=InviteListResponse,
    status_code=HTTPStatus.OK,
)
async def list_participant_invites(
    process_id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    data, total = await invites.list_invites(
        session, current_user.id, process_id, page, per_page
    )
    return InviteListResponse(
        data=data,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='created_at', order='desc'),
    )


@router.post(
    '/{process_id}/participants/invites/{invite_id}/resend',
    response_model=InviteCreatedResponse,
    status_code=HTTPStatus.OK,
)
async def resend_participant_invite(
    process_id: UUID,
    invite_id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    invite = await invites.invite_for_manager(
        session, current_user.id, process_id, invite_id
    )
    invite, token = await invites.resend_invite(
        session,
        invite,
        actor_id=current_user.id,
        expiration_hours=settings.INVITE_EXPIRATION_HOURS,
        settings=settings,
    )

    await session.commit()
    await session.refresh(invite)
    return await invites.invite_public(session, invite, token=token)


@router.post(
    '/{process_id}/participants/invites/{invite_id}/revoke',
    response_model=InvitePublic,
    status_code=HTTPStatus.OK,
)
async def revoke_participant_invite(
    process_id: UUID,
    invite_id: UUID,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    invite = await invites.invite_for_manager(
        session, current_user.id, process_id, invite_id
    )
    invite = await invites.revoke_and_close(
        session, invite, actor_id=current_user.id
    )

    await session.commit()
    await session.refresh(invite)
    return await invites.invite_public(session, invite)
