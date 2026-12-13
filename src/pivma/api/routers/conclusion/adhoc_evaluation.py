"""Avaliação independente do Comitê ad hoc (Spec 056; issue #32).

O parecerista lê os resultados confirmados sob rótulos cegos, consulta as
métricas, salva o rascunho, anexa o PDF e envia o parecer. A gestão
acompanha quem já enviou, encerra a avaliação e lê os pareceres depois do
encerramento. As regras de acesso vivem em ``adhoc_evaluation_service``;
o router comita.
"""

from uuid import UUID

from fastapi import APIRouter, UploadFile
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
from pivma.core import adhoc_evaluation_service as svc
from pivma.core.listing import build_pagination, paginate_items
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.core.schemas.conclusion import (
    AdhocDatasetPage,
    AdhocEvaluationStatePublic,
    AdhocEvaluatorProgressPage,
    AdhocMetricsReport,
    AdhocOpinionManagerPage,
    AdhocOpinionPeerPage,
    AdhocOpinionPublic,
    AdhocOpinionUpdate,
    AdhocStructurePublic,
)

router = APIRouter(prefix='/processes', tags=['Adhoc Evaluation'])
BASE = '/{id}/adhoc-evaluation'


def _page(model, items: list, page: int, per_page: int, sort_by: str):
    chunk, total = paginate_items(items, page, per_page)
    return model(
        data=chunk,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by=sort_by, order='asc'),
    )


def pdf_response(artifact, path, filename) -> FileResponse:
    return FileResponse(
        path=path, media_type=artifact.mime_type, filename=filename
    )


@router.get(BASE, response_model=AdhocEvaluationStatePublic)
async def get_adhoc_evaluation(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.state(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get(f'{BASE}/structure', response_model=AdhocStructurePublic)
async def get_adhoc_structure(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        result = await svc.structure(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    # O primeiro acesso cria os rótulos e grava o sorteio.
    await session.commit()
    return result


@router.get(f'{BASE}/dataset', response_model=AdhocDatasetPage)
async def list_adhoc_dataset(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        rows = await svc.dataset(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return _page(AdhocDatasetPage, rows, page, per_page, 'laboratory')


@router.get(f'{BASE}/metrics', response_model=AdhocMetricsReport)
async def get_adhoc_metrics(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        result = await svc.metrics(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return result


@router.get(f'{BASE}/opinion', response_model=AdhocOpinionPublic)
async def get_own_adhoc_opinion(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.get_own_opinion(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.put(f'{BASE}/opinion', response_model=AdhocOpinionPublic)
async def save_adhoc_opinion(
    id: UUID,
    data: AdhocOpinionUpdate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.save_draft(
            session,
            id,
            current_user.id,
            data.classification,
            data.justification,
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return result


@router.post(f'{BASE}/opinion/attachment', response_model=AdhocOpinionPublic)
async def attach_adhoc_opinion_pdf(  # noqa: PLR0913, PLR0917
    id: UUID,
    file: UploadFile,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.attach_pdf(
            session, settings, id, current_user.id, file
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return result


@router.get(f'{BASE}/opinion/attachment')
async def download_own_adhoc_opinion_pdf(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    try:
        found = await svc.own_pdf_file(session, settings, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return pdf_response(*found)


@router.post(f'{BASE}/opinion/submit', response_model=AdhocOpinionPublic)
async def submit_adhoc_opinion(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.submit_opinion(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return result


@router.get(f'{BASE}/evaluators', response_model=AdhocEvaluatorProgressPage)
async def list_adhoc_evaluators(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        items = await svc.evaluator_progress(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return _page(
        AdhocEvaluatorProgressPage, items, page, per_page, 'full_name'
    )


@router.post(f'{BASE}/close', response_model=AdhocEvaluationStatePublic)
async def close_adhoc_evaluation(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.close_by_manager(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return result


@router.get(
    f'{BASE}/opinions',
    response_model=AdhocOpinionManagerPage | AdhocOpinionPeerPage,
)
async def list_adhoc_opinions(  # noqa: PLR0913, PLR0917
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        items, peer = await svc.list_opinions(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    model = AdhocOpinionPeerPage if peer else AdhocOpinionManagerPage
    return _page(model, items, page, per_page, 'evaluator_number')


@router.get(f'{BASE}/opinions/{{evaluator_number}}/attachment')
async def download_adhoc_opinion_pdf(  # noqa: PLR0913, PLR0917
    id: UUID,
    evaluator_number: int,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    try:
        found = await svc.opinion_pdf_file(
            session, settings, id, current_user.id, evaluator_number
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return pdf_response(*found)
