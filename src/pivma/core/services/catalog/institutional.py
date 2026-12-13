"""Catálogo institucional: instituições, laboratórios e afiliações.

Quem chama faz o commit. Nome repetido responde `409 duplicate`.
"""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import active_institutional_affiliations
from pivma.core.errors import ConflictError, NotFoundError
from pivma.core.listing import build_pagination, paginate_items, paginate_query
from pivma.core.references import (
    audit_detail,
    institution_ref,
    laboratory_ref,
    user_refs,
)
from pivma.core.schemas.catalog import (
    AffiliationCreate,
    AffiliationDetail,
    AffiliationListResponse,
    AffiliationPublic,
    InstitutionalChangeListResponse,
    InstitutionalChangePublic,
    InstitutionCreate,
    InstitutionDetail,
    InstitutionListResponse,
    InstitutionPublic,
    InstitutionUpdate,
    LaboratoryCreate,
    LaboratoryDetail,
    LaboratoryListResponse,
    LaboratoryPublic,
    LaboratoryUpdate,
    SelfAffiliationListResponse,
    SelfAffiliationPublic,
)
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.core.services.governance.participants import (
    record_laboratory_validity_changes,
    snapshot_laboratory_designations,
)
from pivma.infra.db.models import (
    Institution,
    InstitutionalChange,
    Laboratory,
    User,
    UserInstitutionalAffiliation,
)

DUPLICATE_INSTITUTION = 'Já existe uma instituição com este nome.'
DUPLICATE_LABORATORY = 'Já existe um laboratório com este nome.'
DUPLICATE_AFFILIATION = 'O usuário já tem esta afiliação ativa.'


def _inactive(detail: str) -> ConflictError:
    return ConflictError(detail, code='inactive_entity')


async def flush_or_conflict(session: AsyncSession, detail: str) -> None:
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ConflictError(detail, code='duplicate') from None


def institution_public(item: Institution) -> InstitutionPublic:
    return InstitutionPublic(
        **institution_ref(item).model_dump(),
        created_by=item.created_by,
        created_at=item.created_at,
        updated_by=item.updated_by,
        updated_at=item.updated_at,
        deleted_by=item.deleted_by,
        deleted_at=item.deleted_at,
    )


def laboratory_public(
    item: Laboratory, institution: Institution
) -> LaboratoryPublic:
    return LaboratoryPublic(
        id=item.id,
        name=item.name,
        active=item.deleted_at is None,
        institution=institution_ref(institution),
        created_by=item.created_by,
        created_at=item.created_at,
        updated_by=item.updated_by,
        updated_at=item.updated_at,
        deleted_by=item.deleted_by,
        deleted_at=item.deleted_at,
    )


def _laboratory_ids(laboratory_id: UUID | None) -> list[UUID]:
    return [] if laboratory_id is None else [laboratory_id]


def record_change(
    session: AsyncSession,
    action: str,
    target_type: str,
    target_id: UUID,
    actor_id: UUID,
) -> None:
    change = InstitutionalChange(
        action=action, target_type=target_type, target_id=target_id
    )
    change.set_creation_audit(actor_id)
    session.add(change)


async def get_institution(
    session: AsyncSession, institution_id: UUID
) -> Institution:
    # Inativas continuam consultáveis por id (o campo `active` é quem
    # informa o estado); só listagens padrão as ocultam (Spec 022).
    item = await session.get(
        Institution,
        institution_id,
        execution_options={'skip_soft_delete_filter': True},
    )
    if item is None:
        raise NotFoundError('Instituição não encontrada.')
    return item


async def get_laboratory(
    session: AsyncSession, laboratory_id: UUID
) -> Laboratory:
    item = await session.get(
        Laboratory,
        laboratory_id,
        execution_options={'skip_soft_delete_filter': True},
    )
    if item is None:
        raise NotFoundError('Laboratório não encontrado.')
    return item


async def affiliation_public(
    session: AsyncSession, item: UserInstitutionalAffiliation
) -> AffiliationPublic:
    user = await session.get(User, item.user_id)
    institution = await get_institution(session, item.institution_id)
    laboratory = (
        await get_laboratory(session, item.laboratory_id)
        if item.laboratory_id is not None
        else None
    )
    active = (
        item.deleted_at is None
        and user is not None
        and user.deleted_at is None
        and institution.deleted_at is None
        and (laboratory is None or laboratory.deleted_at is None)
    )
    laboratory_institution = (
        institution
        if laboratory is None or laboratory.institution_id == institution.id
        else await get_institution(session, laboratory.institution_id)
    )
    return AffiliationPublic(
        id=item.id,
        user=(await user_refs(session, [item.user_id]))[item.user_id],
        institution=institution_ref(institution),
        laboratory=(
            laboratory_ref(laboratory, laboratory_institution)
            if laboratory
            else None
        ),
        active=active,
        created_by=item.created_by,
        created_at=item.created_at,
        updated_by=item.updated_by,
        updated_at=item.updated_at,
        deleted_by=item.deleted_by,
        deleted_at=item.deleted_at,
    )


async def institution_detail(
    session: AsyncSession, item: Institution
) -> InstitutionDetail:
    return await audit_detail(
        session, institution_public(item), InstitutionDetail, item
    )


async def laboratory_detail(
    session: AsyncSession, item: Laboratory
) -> LaboratoryDetail:
    return await audit_detail(
        session,
        laboratory_public(
            item, await get_institution(session, item.institution_id)
        ),
        LaboratoryDetail,
        item,
    )


async def affiliation_detail(
    session: AsyncSession, item: UserInstitutionalAffiliation
) -> AffiliationDetail:
    return await audit_detail(
        session,
        await affiliation_public(session, item),
        AffiliationDetail,
        item,
    )


async def list_institutions(
    session: AsyncSession, *, page: int, per_page: int
) -> InstitutionListResponse:
    items, total = await paginate_query(
        session,
        select(Institution),
        order_by=(func.lower(Institution.name), Institution.id),
        page=page,
        per_page=per_page,
    )
    return InstitutionListResponse(
        data=[institution_public(item) for item in items],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='name', order='asc'),
    )


async def create_institution(
    session: AsyncSession, actor_id: UUID, payload: InstitutionCreate
) -> Institution:
    item = Institution(name=payload.name)
    item.set_creation_audit(actor_id)
    session.add(item)
    await flush_or_conflict(session, DUPLICATE_INSTITUTION)
    record_change(
        session, 'institution.created', 'institution', item.id, actor_id
    )
    return item


async def update_institution(
    session: AsyncSession,
    actor_id: UUID,
    institution_id: UUID,
    payload: InstitutionUpdate,
) -> Institution:
    item = await get_institution(session, institution_id)
    if item.deleted_at is not None:
        raise _inactive('Instituição inativa.')
    item.name = payload.name
    item.set_update_audit(actor_id)
    await flush_or_conflict(session, DUPLICATE_INSTITUTION)
    record_change(
        session, 'institution.updated', 'institution', item.id, actor_id
    )
    return item


async def deactivate_institution(
    session: AsyncSession, actor_id: UUID, institution_id: UUID
) -> None:
    item = await get_institution(session, institution_id)
    if item.deleted_at is not None:
        raise _inactive('Instituição inativa.')
    snapshot = await snapshot_laboratory_designations(
        session,
        laboratory_ids=await session.scalars(
            select(Laboratory.id).where(Laboratory.institution_id == item.id)
        ),
    )
    item.set_deletion_audit(actor_id)
    record_change(
        session, 'institution.deactivated', 'institution', item.id, actor_id
    )
    await record_laboratory_validity_changes(
        session, snapshot, actor_id=actor_id, reason='institution_deactivated'
    )


async def list_laboratories(
    session: AsyncSession, *, page: int, per_page: int
) -> LaboratoryListResponse:
    items, total = await paginate_query(
        session,
        select(Laboratory),
        order_by=(
            Laboratory.institution_id,
            func.lower(Laboratory.name),
            Laboratory.id,
        ),
        page=page,
        per_page=per_page,
    )
    institutions = {
        institution.id: institution
        for institution in await session.scalars(
            select(Institution)
            .where(Institution.id.in_({i.institution_id for i in items}))
            .execution_options(skip_soft_delete_filter=True)
        )
    }
    return LaboratoryListResponse(
        data=[
            laboratory_public(item, institutions[item.institution_id])
            for item in items
        ],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='institution', order='asc'),
    )


async def create_laboratory(
    session: AsyncSession, actor_id: UUID, payload: LaboratoryCreate
) -> Laboratory:
    institution = await get_institution(session, payload.institution_id)
    if institution.deleted_at is not None:
        raise _inactive('Instituição inativa.')
    item = Laboratory(institution_id=institution.id, name=payload.name)
    item.set_creation_audit(actor_id)
    session.add(item)
    await flush_or_conflict(session, DUPLICATE_LABORATORY)
    record_change(
        session, 'laboratory.created', 'laboratory', item.id, actor_id
    )
    return item


async def update_laboratory(
    session: AsyncSession,
    actor_id: UUID,
    laboratory_id: UUID,
    payload: LaboratoryUpdate,
) -> Laboratory:
    item = await get_laboratory(session, laboratory_id)
    if item.deleted_at is not None:
        raise _inactive('Laboratório inativo.')
    item.name = payload.name
    item.set_update_audit(actor_id)
    await flush_or_conflict(session, DUPLICATE_LABORATORY)
    record_change(
        session, 'laboratory.updated', 'laboratory', item.id, actor_id
    )
    return item


async def deactivate_laboratory(
    session: AsyncSession, actor_id: UUID, laboratory_id: UUID
) -> None:
    item = await get_laboratory(session, laboratory_id)
    if item.deleted_at is not None:
        raise _inactive('Laboratório inativo.')
    snapshot = await snapshot_laboratory_designations(
        session, laboratory_ids=[item.id]
    )
    item.set_deletion_audit(actor_id)
    record_change(
        session, 'laboratory.deactivated', 'laboratory', item.id, actor_id
    )
    await record_laboratory_validity_changes(
        session, snapshot, actor_id=actor_id, reason='laboratory_deactivated'
    )


async def list_user_affiliations(
    session: AsyncSession, user_id: UUID, *, page: int, per_page: int
) -> AffiliationListResponse:
    if await session.get(User, user_id) is None:
        raise NotFoundError('Usuário não encontrado.')
    items, total = await paginate_query(
        session,
        select(UserInstitutionalAffiliation).where(
            UserInstitutionalAffiliation.user_id == user_id
        ),
        order_by=(
            UserInstitutionalAffiliation.created_at.desc(),
            UserInstitutionalAffiliation.id.desc(),
        ),
        page=page,
        per_page=per_page,
    )
    return AffiliationListResponse(
        data=[await affiliation_public(session, item) for item in items],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='created_at', order='desc'),
    )


async def create_affiliation(
    session: AsyncSession,
    actor_id: UUID,
    user_id: UUID,
    payload: AffiliationCreate,
) -> UserInstitutionalAffiliation:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError('Usuário não encontrado.')
    if user.deleted_at is not None:
        raise _inactive('Usuário inativo.')
    institution = await get_institution(session, payload.institution_id)
    if institution.deleted_at is not None:
        raise _inactive('Instituição inativa.')
    laboratory = None
    if payload.laboratory_id is not None:
        laboratory = await get_laboratory(session, payload.laboratory_id)
        if laboratory.deleted_at is not None:
            raise _inactive('Laboratório inativo.')
        if laboratory.institution_id != institution.id:
            raise ConflictError(
                'O laboratório não pertence à instituição informada.',
                code='conflict',
            )
    snapshot = await snapshot_laboratory_designations(
        session,
        laboratory_ids=_laboratory_ids(payload.laboratory_id),
        user_id=user.id,
    )
    item = UserInstitutionalAffiliation(
        user_id=user.id,
        institution_id=institution.id,
        laboratory_id=payload.laboratory_id,
    )
    item.set_creation_audit(actor_id)
    session.add(item)
    await flush_or_conflict(session, DUPLICATE_AFFILIATION)
    record_change(
        session, 'affiliation.created', 'affiliation', item.id, actor_id
    )
    await record_laboratory_validity_changes(
        session, snapshot, actor_id=actor_id, reason='affiliation_created'
    )
    return item


async def deactivate_affiliation(
    session: AsyncSession, actor_id: UUID, user_id: UUID, affiliation_id: UUID
) -> None:
    item = await session.scalar(
        select(UserInstitutionalAffiliation).where(
            UserInstitutionalAffiliation.id == affiliation_id,
            UserInstitutionalAffiliation.user_id == user_id,
        )
    )
    if item is None:
        raise NotFoundError('Afiliação não encontrada.')
    if item.deleted_at is not None:
        raise _inactive('Afiliação inativa.')
    snapshot = await snapshot_laboratory_designations(
        session,
        laboratory_ids=_laboratory_ids(item.laboratory_id),
        user_id=user_id,
    )
    item.set_deletion_audit(actor_id)
    record_change(
        session, 'affiliation.deactivated', 'affiliation', item.id, actor_id
    )
    await record_laboratory_validity_changes(
        session, snapshot, actor_id=actor_id, reason='affiliation_ended'
    )


async def list_my_affiliations(
    session: AsyncSession, user_id: UUID, *, page: int, per_page: int
) -> SelfAffiliationListResponse:
    # O serviço já filtra e ordena (created_at desc, id desc); a paginação
    # vem depois do filtro (Spec 033, R2).
    items, total = paginate_items(
        await active_institutional_affiliations(session, user_id),
        page,
        per_page,
    )
    response = []
    for item in items:
        public = await affiliation_public(session, item)
        response.append(
            SelfAffiliationPublic(
                id=public.id,
                institution=public.institution,
                laboratory=public.laboratory,
            )
        )
    return SelfAffiliationListResponse(
        data=response,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='created_at', order='desc'),
    )


async def list_changes(
    session: AsyncSession, *, page: int, per_page: int
) -> InstitutionalChangeListResponse:
    items, total = await paginate_query(
        session,
        select(InstitutionalChange),
        order_by=(
            InstitutionalChange.created_at.desc(),
            InstitutionalChange.id.desc(),
        ),
        page=page,
        per_page=per_page,
    )
    actors = await user_refs(session, (item.created_by for item in items))
    return InstitutionalChangeListResponse(
        data=[
            InstitutionalChangePublic(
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
