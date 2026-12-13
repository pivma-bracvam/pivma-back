from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.exc import IntegrityError

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    TrustedOrigin,
    require_permission,
)
from pivma.api.errors import api_error
from pivma.core.access.authorization import (
    INSTITUTIONAL_AFFILIATIONS_MANAGE,
    INSTITUTIONAL_CATALOGS_MANAGE,
    INSTITUTIONAL_READ,
)
from pivma.core.schemas.catalog import (
    AffiliationCreate,
    AffiliationDetail,
    AffiliationListResponse,
    InstitutionalChangeListResponse,
    InstitutionCreate,
    InstitutionDetail,
    InstitutionListResponse,
    InstitutionUpdate,
    LaboratoryCreate,
    LaboratoryDetail,
    LaboratoryListResponse,
    LaboratoryUpdate,
    SelfAffiliationListResponse,
)
from pivma.core.services.catalog import institutional
from pivma.infra.db.models import User

router = APIRouter(prefix='/institutional', tags=['institutional'])
ReadUser = Annotated[User, Depends(require_permission(INSTITUTIONAL_READ))]
CatalogManager = Annotated[
    User, Depends(require_permission(INSTITUTIONAL_CATALOGS_MANAGE))
]
AffiliationManager = Annotated[
    User, Depends(require_permission(INSTITUTIONAL_AFFILIATIONS_MANAGE))
]


async def commit_or_conflict(session: Session, detail: str) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise api_error(HTTPStatus.CONFLICT, 'duplicate', detail) from None


@router.get('/institutions', response_model=InstitutionListResponse)
async def list_institutions(
    session: Session,
    _: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    return await institutional.list_institutions(
        session, page=page, per_page=per_page
    )


@router.post(
    '/institutions',
    response_model=InstitutionDetail,
    status_code=HTTPStatus.CREATED,
)
async def create_institution(
    payload: InstitutionCreate,
    session: Session,
    actor: CatalogManager,
    _: TrustedOrigin,
):
    item = await institutional.create_institution(session, actor.id, payload)
    await commit_or_conflict(session, institutional.DUPLICATE_INSTITUTION)
    await session.refresh(item)
    return await institutional.institution_detail(session, item)


@router.get('/institutions/{institution_id}', response_model=InstitutionDetail)
async def read_institution(
    institution_id: UUID, session: Session, _: ReadUser
):
    item = await institutional.get_institution(session, institution_id)
    return await institutional.institution_detail(session, item)


@router.patch(
    '/institutions/{institution_id}', response_model=InstitutionDetail
)
async def update_institution(
    institution_id: UUID,
    payload: InstitutionUpdate,
    session: Session,
    actor: CatalogManager,
    _: TrustedOrigin,
):
    item = await institutional.update_institution(
        session, actor.id, institution_id, payload
    )
    await commit_or_conflict(session, institutional.DUPLICATE_INSTITUTION)
    await session.refresh(item)
    return await institutional.institution_detail(session, item)


@router.delete(
    '/institutions/{institution_id}', status_code=HTTPStatus.NO_CONTENT
)
async def deactivate_institution(
    institution_id: UUID,
    session: Session,
    actor: CatalogManager,
    _: TrustedOrigin,
) -> Response:
    await institutional.deactivate_institution(
        session, actor.id, institution_id
    )
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get('/laboratories', response_model=LaboratoryListResponse)
async def list_laboratories(
    session: Session,
    _: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    return await institutional.list_laboratories(
        session, page=page, per_page=per_page
    )


@router.post(
    '/laboratories',
    response_model=LaboratoryDetail,
    status_code=HTTPStatus.CREATED,
)
async def create_laboratory(
    payload: LaboratoryCreate,
    session: Session,
    actor: CatalogManager,
    _: TrustedOrigin,
):
    item = await institutional.create_laboratory(session, actor.id, payload)
    await commit_or_conflict(session, institutional.DUPLICATE_LABORATORY)
    await session.refresh(item)
    return await institutional.laboratory_detail(session, item)


@router.get('/laboratories/{laboratory_id}', response_model=LaboratoryDetail)
async def read_laboratory(laboratory_id: UUID, session: Session, _: ReadUser):
    item = await institutional.get_laboratory(session, laboratory_id)
    return await institutional.laboratory_detail(session, item)


@router.patch('/laboratories/{laboratory_id}', response_model=LaboratoryDetail)
async def update_laboratory(
    laboratory_id: UUID,
    payload: LaboratoryUpdate,
    session: Session,
    actor: CatalogManager,
    _: TrustedOrigin,
):
    item = await institutional.update_laboratory(
        session, actor.id, laboratory_id, payload
    )
    await commit_or_conflict(session, institutional.DUPLICATE_LABORATORY)
    await session.refresh(item)
    return await institutional.laboratory_detail(session, item)


@router.delete(
    '/laboratories/{laboratory_id}', status_code=HTTPStatus.NO_CONTENT
)
async def deactivate_laboratory(
    laboratory_id: UUID,
    session: Session,
    actor: CatalogManager,
    _: TrustedOrigin,
) -> Response:
    await institutional.deactivate_laboratory(session, actor.id, laboratory_id)
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get(
    '/users/{user_id}/affiliations', response_model=AffiliationListResponse
)
async def list_user_affiliations(
    user_id: UUID,
    session: Session,
    _: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    return await institutional.list_user_affiliations(
        session, user_id, page=page, per_page=per_page
    )


@router.post(
    '/users/{user_id}/affiliations',
    response_model=AffiliationDetail,
    status_code=HTTPStatus.CREATED,
)
async def create_affiliation(
    user_id: UUID,
    payload: AffiliationCreate,
    session: Session,
    actor: AffiliationManager,
    _: TrustedOrigin,
):
    item = await institutional.create_affiliation(
        session, actor.id, user_id, payload
    )
    await commit_or_conflict(session, institutional.DUPLICATE_AFFILIATION)
    await session.refresh(item)
    return await institutional.affiliation_detail(session, item)


@router.delete(
    '/users/{user_id}/affiliations/{affiliation_id}',
    status_code=HTTPStatus.NO_CONTENT,
)
async def deactivate_affiliation(
    user_id: UUID,
    affiliation_id: UUID,
    session: Session,
    actor: AffiliationManager,
    _: TrustedOrigin,
) -> Response:
    await institutional.deactivate_affiliation(
        session, actor.id, user_id, affiliation_id
    )
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get('/me/affiliations', response_model=SelfAffiliationListResponse)
async def list_my_affiliations(
    session: Session,
    user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    return await institutional.list_my_affiliations(
        session, user.id, page=page, per_page=per_page
    )


@router.get('/changes', response_model=InstitutionalChangeListResponse)
async def list_changes(
    session: Session,
    _: ReadUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    return await institutional.list_changes(
        session, page=page, per_page=per_page
    )
