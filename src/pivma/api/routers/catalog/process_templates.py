"""Templates de processo e os formulários deles."""

from copy import deepcopy
from http import HTTPStatus
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    TrustedOrigin,
)
from pivma.api.errors import domain_error, http_error
from pivma.core.authorization import can_manage_process_templates
from pivma.core.listing import build_pagination, paginate_query
from pivma.core.process_engine import (
    NotFoundError,
    ValidationError,
    update_form_template_definition,
)
from pivma.core.schemas.catalog import (
    FormFieldUpdateDefinition,
    FormTemplateDetailResponse,
    ProcessTemplateDetail,
    ProcessTemplateListResponse,
    ProcessTemplateSummary,
    UpdateFormTemplateRequest,
)
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.infra.db.models import FormTemplate, ProcessTemplate

router = APIRouter(prefix='/processes', tags=['Processes'])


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
            activity.setdefault('activity_type', 'form')
    return normalized


@router.get(
    '/templates',
    response_model=ProcessTemplateListResponse,
    status_code=HTTPStatus.OK,
)
async def list_templates(
    session: Session,
    _: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    items, total = await paginate_query(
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
    return ProcessTemplateListResponse(
        data=[
            ProcessTemplateSummary.model_validate(item, from_attributes=True)
            for item in items
        ],
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='display_order', order='asc'),
    )


@router.get(
    '/templates/{key}',
    response_model=ProcessTemplateDetail,
    status_code=HTTPStatus.OK,
)
async def get_template_detail(key: str, session: Session, _: CurrentUser):
    stmt = (
        select(ProcessTemplate)
        .where(
            ProcessTemplate.key == key, ProcessTemplate.deleted_at.is_(None)
        )
        .options(selectinload(ProcessTemplate.versions))
    )
    res = await session.execute(stmt)
    template = res.scalar_one_or_none()
    if not template:
        raise http_error(HTTPStatus.NOT_FOUND, 'Template não encontrado.')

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
        raise http_error(
            HTTPStatus.NOT_FOUND,
            'Nenhuma versão publicada encontrada para o template.',
        )

    latest = published_versions[0]
    return ProcessTemplateDetail(
        id=template.id,
        key=template.key,
        name=template.name,
        version_number=latest.version_number,
        definition=_normalize_definition_payload(latest.definition_payload),
    )


@router.get(
    '/templates/{key}/forms/{form_key}',
    response_model=FormTemplateDetailResponse,
    status_code=HTTPStatus.OK,
)
async def get_form_template_detail(
    key: str,
    form_key: str,
    session: Session,
    _: CurrentUser,
):
    # Validar se o processo existe
    p_stmt = select(ProcessTemplate).where(
        ProcessTemplate.key == key, ProcessTemplate.deleted_at.is_(None)
    )
    if not (await session.execute(p_stmt)).scalar_one_or_none():
        raise http_error(
            HTTPStatus.NOT_FOUND, 'Template de processo não encontrado.'
        )

    stmt = (
        select(FormTemplate)
        .where(
            FormTemplate.key == form_key,
            FormTemplate.deleted_at.is_(None),
        )
        .options(selectinload(FormTemplate.fields))
    )
    form_template = (await session.execute(stmt)).scalar_one_or_none()
    if not form_template:
        raise http_error(
            HTTPStatus.NOT_FOUND, 'Template de formulário não encontrado.'
        )

    active_fields = sorted(
        [f for f in form_template.fields if f.deleted_at is None],
        key=lambda x: x.order_index,
    )

    return FormTemplateDetailResponse(
        id=form_template.id,
        key=form_template.key,
        name=form_template.name,
        version=form_template.version,
        description=form_template.description,
        fields=[
            FormFieldUpdateDefinition(
                field_key=f.field_key,
                label=f.label,
                help_text=f.help_text,
                field_type=f.field_type,
                is_required=f.is_required,
                order_index=f.order_index,
                section=(
                    f.validation_rules.get('section')
                    if f.validation_rules
                    else 'Geral'
                ),
                options=f.options,
                validation_rules=f.validation_rules,
                ai_evaluation_enabled=f.ai_evaluation_enabled,
                ai_context_instructions=f.ai_context_instructions,
                ai_validation_rules=f.ai_validation_rules,
            )
            for f in active_fields
        ],
    )


@router.put(
    '/templates/{key}/forms/{form_key}',
    response_model=FormTemplateDetailResponse,
    status_code=HTTPStatus.OK,
)
async def update_form_template_definition_endpoint(
    key: str,
    form_key: str,
    body: UpdateFormTemplateRequest,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    if not await can_manage_process_templates(session, current_user.id):
        raise http_error(
            HTTPStatus.FORBIDDEN, 'Acesso restrito à equipe de gestão BraCVAM.'
        )

    fields_data = [f.model_dump() for f in body.fields]
    try:
        template, fields = await update_form_template_definition(
            session=session,
            process_template_key=key,
            form_template_key=form_key,
            fields_data=fields_data,
            user_id=current_user.id,
            name=body.name,
            description=body.description,
        )
    except NotFoundError as exc:
        raise domain_error(HTTPStatus.NOT_FOUND, exc) from exc
    except ValidationError as exc:
        raise domain_error(HTTPStatus.UNPROCESSABLE_ENTITY, exc) from exc

    active_fields = sorted(
        [f for f in fields if f.deleted_at is None],
        key=lambda x: x.order_index,
    )

    return FormTemplateDetailResponse(
        id=template.id,
        key=template.key,
        name=template.name,
        version=template.version,
        description=template.description,
        fields=[
            FormFieldUpdateDefinition(
                field_key=f.field_key,
                label=f.label,
                help_text=f.help_text,
                field_type=f.field_type,
                is_required=f.is_required,
                order_index=f.order_index,
                section=(
                    f.validation_rules.get('section')
                    if f.validation_rules
                    else 'Geral'
                ),
                options=f.options,
                validation_rules=f.validation_rules,
                ai_evaluation_enabled=f.ai_evaluation_enabled,
                ai_context_instructions=f.ai_context_instructions,
                ai_validation_rules=f.ai_validation_rules,
            )
            for f in active_fields
        ],
    )
