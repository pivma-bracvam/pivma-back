"""Consolidação técnica e pedidos de esclarecimento (Spec 057; issue #33).

As regras de acesso vivem em ``consolidation_service``; o router comita.
"""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter

from pivma.core import consolidation_service as svc
from pivma.core.listing import PageQuery, PerPageQuery, build_pagination
from pivma.dependencies import (
    CurrentUser,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.routers.samples import _DOMAIN_ERRORS, _http_error  # noqa: PLC2701
from pivma.schemas import (
    ClarificationAnswer,
    ClarificationCreate,
    ClarificationPage,
    ClarificationPublic,
    ConsolidationPanel,
    ConsolidationPublic,
    ConsolidationUpdate,
    NoFilters,
    SortApplied,
)

router = APIRouter(prefix='/processes', tags=['Technical Consolidation'])
BASE = '/{id}/technical-consolidation'
CLARIFICATIONS = '/{id}/clarifications'


@router.get(BASE, response_model=ConsolidationPanel)
async def get_technical_consolidation(
    id: UUID, session: Session, current_user: CurrentUser
):
    try:
        return await svc.panel(session, id, current_user.id)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc


@router.put(BASE, response_model=ConsolidationPublic)
async def save_technical_consolidation(
    id: UUID,
    data: ConsolidationUpdate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.save_draft(
            session, id, current_user.id, data.model_dump()
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    await session.commit()
    return result


@router.post(f'{BASE}/submit', response_model=ConsolidationPublic)
async def submit_technical_consolidation(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.submit(session, id, current_user.id)
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    await session.commit()
    return result


@router.get(CLARIFICATIONS, response_model=ClarificationPage)
async def list_clarifications(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    try:
        items, total = await svc.list_clarifications(
            session, id, current_user.id, page=page, per_page=per_page
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    return ClarificationPage(
        data=items,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='requested_at', order='desc'),
    )


@router.post(
    CLARIFICATIONS,
    response_model=ClarificationPublic,
    status_code=HTTPStatus.CREATED,
)
async def request_clarification(  # noqa: PLR0913, PLR0917
    id: UUID,
    data: ClarificationCreate,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.request_clarification(
            session,
            settings,
            id,
            current_user.id,
            recipient_id=data.recipient_id,
            message=data.message,
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    await session.commit()
    return result


@router.post(
    f'{CLARIFICATIONS}/{{clarification_id}}/answer',
    response_model=ClarificationPublic,
)
async def answer_clarification(  # noqa: PLR0913, PLR0917
    id: UUID,
    clarification_id: UUID,
    data: ClarificationAnswer,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    try:
        result = await svc.answer_clarification(
            session, id, clarification_id, current_user.id, data.answer
        )
    except _DOMAIN_ERRORS as exc:
        raise _http_error(exc) from exc
    await session.commit()
    return result
