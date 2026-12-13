"""Envio e consulta dos resultados da bancada (Spec 055, US1; issue #30).

O laboratório participante envia o arquivo, vê a prévia e confirma; quem a
matriz de acesso permite consulta os envios confirmados por código cego. As
regras de acesso vivem em ``results_service``.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response, UploadFile
from fastapi.responses import FileResponse

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.api.errors import DOMAIN_ERRORS, domain_http_error
from pivma.core import results_service as svc
from pivma.core.collection_template_service import (
    CSV_MEDIA_TYPE,
    XLSX_MEDIA_TYPE,
)
from pivma.core.listing import build_pagination, paginate_items
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.core.schemas.execution import (
    ResultRowListResponse,
    ResultsDraftPublic,
    ResultsDraftSubmit,
    ResultsTemplatePublic,
    ResultSubmissionListResponse,
    ResultSubmissionPublic,
)

router = APIRouter(prefix='/processes', tags=['Results'])


def _rows_page(rows: list, page: int, per_page: int) -> ResultRowListResponse:
    items, total = paginate_items(rows, page, per_page)
    return ResultRowListResponse(
        data=items,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='line', order='asc'),
    )


@router.get('/{id}/results/template', response_model=ResultsTemplatePublic)
async def get_results_template(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.template_for_process(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get(
    '/{id}/results/template/file',
    response_class=Response,
    responses={
        200: {
            'description': 'Arquivo-modelo só com o cabeçalho',
            'content': {CSV_MEDIA_TYPE: {}, XLSX_MEDIA_TYPE: {}},
        }
    },
)
async def download_results_template(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    format: Annotated[Literal['csv', 'xlsx'], Query()],
) -> Response:
    try:
        content, media_type, template = await svc.template_file(
            session, id, current_user.id, format
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return Response(
        content=content,
        media_type=media_type,
        headers={
            'Content-Disposition': (
                'attachment; '
                f'filename="template-coleta-{template.id}.{format}"'
            )
        },
    )


@router.put('/{id}/results/draft', response_model=ResultsDraftPublic)
async def upload_results_draft(  # noqa: PLR0913, PLR0917
    id: UUID,
    file: UploadFile,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    try:
        return await svc.upload_draft(
            session, settings, id, current_user.id, file
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get('/{id}/results/draft', response_model=ResultsDraftPublic)
async def get_results_draft(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.get_draft(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get('/{id}/results/draft/rows', response_model=ResultRowListResponse)
async def list_results_draft_rows(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    file_id: Annotated[
        UUID, Query(description='Arquivo da prévia em revisão')
    ],
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        rows = await svc.draft_rows(session, id, current_user.id, file_id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return _rows_page(rows, page, per_page)


@router.post(
    '/{id}/results/draft/submit', response_model=ResultSubmissionPublic
)
async def submit_results_draft(
    id: UUID,
    data: ResultsDraftSubmit,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        return await svc.submit_draft(
            session, id, current_user.id, data.file_id
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get('/{id}/results', response_model=ResultSubmissionListResponse)
async def list_results(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        submissions = await svc.list_submissions(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    items, total = paginate_items(submissions, page, per_page)
    return ResultSubmissionListResponse(
        data=items,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='laboratory', order='asc'),
    )


@router.get(
    '/{id}/results/{laboratory_id}', response_model=ResultSubmissionPublic
)
async def get_results(
    id: UUID, laboratory_id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.get_submission(
            session, id, current_user.id, laboratory_id
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get(
    '/{id}/results/{laboratory_id}/rows', response_model=ResultRowListResponse
)
async def list_results_rows(  # noqa: PLR0913, PLR0917
    id: UUID,
    laboratory_id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        rows = await svc.submission_rows(
            session, id, current_user.id, laboratory_id
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return _rows_page(rows, page, per_page)


@router.get('/{id}/results/{laboratory_id}/file')
async def download_results_file(
    id: UUID,
    laboratory_id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    try:
        artifact, path = await svc.submission_file(
            session, settings, id, current_user.id, laboratory_id
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return FileResponse(
        path=path,
        media_type=artifact.mime_type,
        filename=svc.artifact_filename(artifact),
    )
