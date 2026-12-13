"""Deliberação final e consulta pública dos métodos (Spec 057; issue #34).

``router`` tem as rotas do processo; ``public_router``, as de consulta sem
login. As regras de acesso vivem em ``deliberation_service``.
"""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Form, UploadFile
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
from pivma.api.routers.conclusion.adhoc_evaluation import pdf_response
from pivma.core import deliberation_service as svc
from pivma.core.listing import build_pagination
from pivma.core.schemas.common import SortApplied, Verdict
from pivma.core.schemas.conclusion import (
    ConclusionText,
    FinalDeliberationState,
    PublicationUpdate,
    PublicMethodFilters,
    PublicMethodPage,
)

router = APIRouter(prefix='/processes', tags=['Final Deliberation'])
public_router = APIRouter(prefix='/public/methods', tags=['Public Methods'])
BASE = '/{id}/final-deliberation'


@router.get(BASE, response_model=FinalDeliberationState)
async def get_final_deliberation(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.state(session, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.post(
    BASE,
    response_model=FinalDeliberationState,
    status_code=HTTPStatus.CREATED,
)
async def record_final_deliberation(  # noqa: PLR0913, PLR0917
    id: UUID,
    verdict: Annotated[Verdict, Form()],
    justification: Annotated[ConclusionText, Form()],
    recommendations: Annotated[ConclusionText, Form()],
    report: UploadFile,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    try:
        return await svc.deliberate(
            session,
            settings,
            id,
            current_user.id,
            verdict=verdict,
            justification=justification,
            recommendations=recommendations,
            report=report,
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc


@router.get(f'{BASE}/report', response_class=FileResponse)
async def download_final_report(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
):
    try:
        found = await svc.report_file(session, settings, id, current_user.id)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return pdf_response(*found)


@router.patch(f'{BASE}/publication', response_model=FinalDeliberationState)
async def update_publication(
    id: UUID,
    data: PublicationUpdate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.set_publication(
            session, id, current_user.id, data.is_public
        )
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    await session.commit()
    return result


@public_router.get('', response_model=PublicMethodPage)
async def list_public_methods(
    session: Session,
    verdict: Verdict | None = None,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    """Métodos publicados pelo BraCVAM. Não exige login."""
    methods, total = await svc.list_public_methods(
        session, verdict=verdict, page=page, per_page=per_page
    )
    return PublicMethodPage(
        data=methods,
        pagination=build_pagination(page, per_page, total),
        filters_applied=PublicMethodFilters(verdict=verdict),
        sort=SortApplied(by='decided_at', order='desc'),
    )


@public_router.get('/{code}/report', response_class=FileResponse)
async def download_public_report(
    code: str, session: Session, settings: SettingsDependency
):
    """Relatório final de um método publicado. Não exige login."""
    try:
        found = await svc.public_report_file(session, settings, code)
    except DOMAIN_ERRORS as exc:
        raise domain_http_error(exc) from exc
    return pdf_response(*found)
