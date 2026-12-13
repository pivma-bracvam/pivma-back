"""Versões da submissão devolvidas ao proponente."""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, Path

from pivma.api.deps import CurrentUser, PageQuery, PerPageQuery, Session
from pivma.api.errors import domain_error
from pivma.core.listing import build_pagination, paginate_items
from pivma.core.process_engine import (
    NotFoundError,
    get_returned_submission_version,
    list_returned_submission_versions,
)
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.core.schemas.submission import (
    SubmissionVersionListResponse,
    SubmissionVersionResponse,
)

router = APIRouter(prefix='/processes', tags=['Processes'])


@router.get(
    '/{id}/submission-versions',
    response_model=SubmissionVersionListResponse,
    status_code=HTTPStatus.OK,
)
async def list_submission_versions(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        # O serviço filtra por acesso e ordena; a página vem depois (R2).
        versions, total = paginate_items(
            await list_returned_submission_versions(
                session, id, current_user.id
            ),
            page,
            per_page,
        )
        return SubmissionVersionListResponse(
            data=versions,
            pagination=build_pagination(page, per_page, total),
            filters_applied=NoFilters(),
            sort=SortApplied(by='returned_at', order='desc'),
        )
    except NotFoundError as exc:
        raise domain_error(HTTPStatus.NOT_FOUND, exc) from exc


@router.get(
    '/{id}/submission-versions/{run_number}',
    response_model=SubmissionVersionResponse,
    status_code=HTTPStatus.OK,
)
async def get_submission_version(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    run_number: int = Path(..., ge=1),
):
    try:
        return await get_returned_submission_version(
            session, id, run_number, current_user.id
        )
    except NotFoundError as exc:
        raise domain_error(HTTPStatus.NOT_FOUND, exc) from exc
