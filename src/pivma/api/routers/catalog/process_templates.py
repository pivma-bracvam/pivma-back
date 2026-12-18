"""Templates de processo e os formulários deles."""

from http import HTTPStatus

from fastapi import APIRouter

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    TrustedOrigin,
)
from pivma.api.errors import http_error
from pivma.core.access.authorization import can_manage_process_templates
from pivma.core.listing import build_pagination
from pivma.core.schemas.catalog import (
    FormFieldUpdateDefinition,
    FormTemplateDetailResponse,
    ProcessTemplateDetail,
    ProcessTemplateListResponse,
    ProcessTemplateSummary,
    UpdateFormTemplateRequest,
)
from pivma.core.schemas.common import NoFilters, SortApplied
from pivma.core.services.catalog import process_templates as svc
from pivma.core.services.catalog.process_templates import (
    update_form_template_definition,
)

router = APIRouter(prefix='/processes', tags=['Processes'])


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
    items, total = await svc.list_templates(session, page, per_page)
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
    return await svc.template_detail(session, key)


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
    form_template = await svc.form_template(session, key, form_key)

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
    template, fields = await update_form_template_definition(
        session=session,
        process_template_key=key,
        form_template_key=form_key,
        fields_data=fields_data,
        user_id=current_user.id,
        name=body.name,
        description=body.description,
    )
    await session.commit()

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
