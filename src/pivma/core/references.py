"""Referências resumidas carregadas em lote (Spec 033, research R6).

Uma consulta por tipo para a página inteira, em vez de uma por item.
Pessoas, laboratórios e instituições desativados continuam aparecendo: a
referência mostra a situação, não esconde o registro.
"""

from collections.abc import Iterable
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.schemas.common import (
    InstitutionRef,
    LaboratoryRef,
    TemplateRef,
    UserRef,
)
from pivma.infra.db.models import (
    Institution,
    Laboratory,
    ProcessTemplate,
    ProcessTemplateVersion,
    User,
)


async def user_refs(
    session: AsyncSession, ids: Iterable[UUID | None]
) -> dict[UUID, UserRef]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await session.execute(
        select(User.id, User.username, User.full_name)
        .where(User.id.in_(wanted))
        .execution_options(skip_soft_delete_filter=True)
    )
    return {
        row.id: UserRef(
            id=row.id, username=row.username, full_name=row.full_name
        )
        for row in rows
    }


async def audit_detail[T: BaseModel](
    session: AsyncSession, public: BaseModel, detail_cls: type[T], item
) -> T:
    """Schema de detalhe a partir do resumo, com a auditoria com nome.

    Cada campo `<x>_by_user` do detalhe sai do `<x>_by` do registro, numa
    consulta só (Spec 053, R3).
    """
    names = [
        name.removesuffix('_user')
        for name in detail_cls.model_fields
        if name.endswith('_by_user')
    ]
    ids = {name: getattr(item, name) for name in names}
    refs = await user_refs(session, ids.values())
    return detail_cls(**public.model_dump(), **audit_user_refs(refs, **ids))


def audit_user_refs(
    refs: dict[UUID, UserRef], **ids: UUID | None
) -> dict[str, UserRef | None]:
    """Referências de auditoria (Spec 053): `created_by` → `created_by_user`.

    Recebe o mapa já carregado por `user_refs`, para a página sair numa
    consulta só.
    """
    return {
        f'{name}_user': refs.get(value) if value is not None else None
        for name, value in ids.items()
    }


async def laboratory_refs(
    session: AsyncSession, ids: Iterable[UUID | None]
) -> dict[UUID, LaboratoryRef]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await session.execute(
        select(Laboratory, Institution)
        .join(Institution, Institution.id == Laboratory.institution_id)
        .where(Laboratory.id.in_(wanted))
        .execution_options(skip_soft_delete_filter=True)
    )
    return {
        laboratory.id: laboratory_ref(laboratory, institution)
        for laboratory, institution in rows
    }


async def template_refs(
    session: AsyncSession, version_ids: Iterable[UUID]
) -> dict[UUID, TemplateRef]:
    """Inclui tipos aposentados: o processo segue no tipo em que nasceu."""
    wanted = set(version_ids)
    if not wanted:
        return {}
    rows = await session.execute(
        select(
            ProcessTemplateVersion.id,
            ProcessTemplateVersion.version_number,
            ProcessTemplate.key,
            ProcessTemplate.name,
        )
        .join(
            ProcessTemplate,
            ProcessTemplate.id == ProcessTemplateVersion.template_id,
        )
        .where(ProcessTemplateVersion.id.in_(wanted))
        .execution_options(skip_soft_delete_filter=True)
    )
    return {
        row.id: TemplateRef(
            key=row.key, name=row.name, version=row.version_number
        )
        for row in rows
    }


def institution_ref(institution: Institution) -> InstitutionRef:
    return InstitutionRef(
        id=institution.id,
        name=institution.name,
        active=institution.deleted_at is None,
    )


def laboratory_ref(
    laboratory: Laboratory, institution: Institution
) -> LaboratoryRef:
    return LaboratoryRef(
        id=laboratory.id,
        name=laboratory.name,
        active=laboratory.deleted_at is None,
        institution=institution_ref(institution),
    )
