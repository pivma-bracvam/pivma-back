"""Leitura dos templates de processo e dos formulários deles."""

from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from pivma.core.errors import NotFoundError
from pivma.core.listing import paginate_query
from pivma.core.schemas.catalog import ProcessTemplateDetail
from pivma.core.workflow.definition import DEFAULT_ACTIVITY_TYPE
from pivma.infra.db.models import FormTemplate, ProcessTemplate


def _normalize_definition_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Garante `activity_type` explícito em cada atividade da definição.

    A definição declarativa (YAML) de um template pode não declarar
    `activity_type` — os métodos oficiais anteriores à Spec 017 não o
    fazem. O valor padrão (`form`) só é aplicado no banco no momento da
    instanciação (`_create_phases_and_activities`); esta função aplica a
    mesma regra na leitura (Spec 017 FR-006), para que
    `GET /processes/templates/{key}` seja consistente independentemente de
    o YAML de origem declarar o campo ou não. Retorna uma cópia — nunca
    modifica o payload persistido.
    """
    normalized = deepcopy(payload)
    for phase in normalized.get('phases', []):
        for activity in phase.get('activities', []):
            activity.setdefault('activity_type', DEFAULT_ACTIVITY_TYPE)
    return normalized


async def list_templates(
    session: AsyncSession, page: int, per_page: int
) -> tuple[list[ProcessTemplate], int]:
    """Templates ativos, pela ordem de exibição e depois pela chave."""
    return await paginate_query(
        session,
        select(ProcessTemplate).where(
            ProcessTemplate.deleted_at.is_(None),
            ProcessTemplate.is_active.is_(True),
        ),
        order_by=(
            ProcessTemplate.display_order.asc().nulls_last(),
            ProcessTemplate.key,
        ),
        page=page,
        per_page=per_page,
    )


async def template_detail(
    session: AsyncSession, key: str
) -> ProcessTemplateDetail:
    """Template com a definição da versão publicada mais recente."""
    template = await session.scalar(
        select(ProcessTemplate)
        .where(
            ProcessTemplate.key == key, ProcessTemplate.deleted_at.is_(None)
        )
        .options(selectinload(ProcessTemplate.versions))
    )
    if not template:
        raise NotFoundError('Template não encontrado.')

    published_versions = sorted(
        [
            v
            for v in template.versions
            if v.deleted_at is None and v.is_published
        ],
        key=lambda x: x.version_number,
        reverse=True,
    )
    if not published_versions:
        raise NotFoundError(
            'Nenhuma versão publicada encontrada para o template.'
        )

    latest = published_versions[0]
    return ProcessTemplateDetail(
        id=template.id,
        key=template.key,
        name=template.name,
        version_number=latest.version_number,
        definition=_normalize_definition_payload(latest.definition_payload),
    )


async def form_template(
    session: AsyncSession, key: str, form_key: str
) -> FormTemplate:
    """Formulário com os campos, desde que o template de processo exista."""
    process_template = await session.scalar(
        select(ProcessTemplate).where(
            ProcessTemplate.key == key, ProcessTemplate.deleted_at.is_(None)
        )
    )
    if not process_template:
        raise NotFoundError('Template de processo não encontrado.')

    found = await session.scalar(
        select(FormTemplate)
        .where(
            FormTemplate.key == form_key,
            FormTemplate.deleted_at.is_(None),
        )
        .options(selectinload(FormTemplate.fields))
    )
    if not found:
        raise NotFoundError('Template de formulário não encontrado.')
    return found
