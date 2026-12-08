"""Destinação das amostras ao fim da bancada (Spec 055, US3; issue #31).

O laboratório participante consulta o inventário, anexa o MTR e envia o
balanço com o aceite do termo; quem a matriz de acesso permite consulta os
registros. As regras de acesso vivem em ``sample_disposal_service``.
"""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse

from pivma.core import sample_disposal_service as svc
from pivma.core.listing import (
    PageQuery,
    PerPageQuery,
    build_pagination,
    paginate_items,
)
from pivma.dependencies import (
    CurrentUser,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.routers.samples import _DOMAIN_ERRORS, _http_error  # noqa: PLC2701
from pivma.schemas import (
    DisposalAttachment,
    DisposalInventory,
    NoFilters,
    SampleDisposalListResponse,
    SampleDisposalPublic,
    SampleDisposalSubmit,
    SortApplied,
)

router = APIRouter(prefix='/processes', tags=['Sample Disposal'])


@router.get(
    '/{id}/sample-disposal/inventory', response_model=DisposalInventory
)
async def get_disposal_inventory(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.inventory(session, id, current_user.id)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc


@router.put('/{id}/sample-disposal/mtr', response_model=DisposalAttachment)
async def attach_disposal_mtr(  # noqa: PLR0913, PLR0917
    id: UUID,
    file: UploadFile,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    try:
        return await svc.attach_mtr(
            session, settings, id, current_user.id, file
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc


@router.post(
    '/{id}/sample-disposal',
    response_model=SampleDisposalPublic,
    status_code=HTTPStatus.CREATED,
)
async def submit_sample_disposal(
    id: UUID,
    body: SampleDisposalSubmit,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        return await svc.submit(session, id, current_user.id, body)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc


@router.get('/{id}/sample-disposal', response_model=SampleDisposalListResponse)
async def list_sample_disposals(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        disposals = await svc.list_disposals(session, id, current_user.id)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    items, total = paginate_items(disposals, page, per_page)
    return SampleDisposalListResponse(
        data=items,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='laboratory', order='asc'),
    )


@router.get(
    '/{id}/sample-disposal/{laboratory_id}',
    response_model=SampleDisposalPublic,
)
async def get_sample_disposal(
    id: UUID, laboratory_id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.get_disposal(
            session, id, current_user.id, laboratory_id
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc


@router.get('/{id}/sample-disposal/{laboratory_id}/mtr')
async def download_disposal_mtr(
    id: UUID,
    laboratory_id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    try:
        artifact, path = await svc.mtr_file(
            session, settings, id, current_user.id, laboratory_id
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    return FileResponse(
        path=path,
        media_type=artifact.mime_type,
        filename=svc.artifact_filename(artifact),
    )
