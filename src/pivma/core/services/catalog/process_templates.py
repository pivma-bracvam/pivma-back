"""Leitura dos templates de processo e dos formulários deles."""

from copy import deepcopy
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from pivma.core.errors import NotFoundError, ValidationError
from pivma.core.listing import paginate_query
from pivma.core.schemas.catalog import ProcessTemplateDetail
from pivma.core.workflow.definition import DEFAULT_ACTIVITY_TYPE
from pivma.infra.db.models import (
    EvaluationAssignment,
    FormField,
    FormTemplate,
    ProcessTemplate,
    ProcessTemplateVersion,
)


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


# Alvos de avaliação por IA que se prendem a `field_keys` do formulário.
FIELD_TARGET_TYPES = frozenset({'field', 'field_set', 'document'})


async def prune_evaluation_assignments(
    session: AsyncSession,
    form_template_id: UUID,
    removed_field_keys: set[str],
    user_id: UUID,
) -> None:
    """Remove chaves de campos apagados das associações de avaliação por IA.

    Uma associação que fique sem nenhum ``field_key`` é desativada (soft
    delete). Assim, remover/renomear um campo no editor não deixa associações
    órfãs que fariam ``replace_assignments`` rejeitar todo o lote depois.
    """
    stmt = select(EvaluationAssignment).where(
        EvaluationAssignment.form_template_id == form_template_id,
        EvaluationAssignment.deleted_at.is_(None),
    )
    for assignment in (await session.execute(stmt)).scalars():
        current = assignment.field_keys or []
        kept = [k for k in current if k not in removed_field_keys]
        if kept == current:
            continue
        assignment.field_keys = kept
        assignment.set_update_audit(user_id)
        if not kept and assignment.target_type in FIELD_TARGET_TYPES:
            assignment.set_deletion_audit(user_id)


async def update_form_template_definition(  # noqa: PLR0912, PLR0913, PLR0914, PLR0915, PLR0917
    session: AsyncSession,
    process_template_key: str,
    form_template_key: str,
    fields_data: list[dict[str, Any]],
    user_id: UUID,
    name: str | None = None,
    description: str | None = None,
) -> tuple[FormTemplate, list[FormField]]:
    """Atualiza a definição de um template de formulário e campos."""
    # 1. Validar chaves duplicadas
    keys = [f['field_key'] for f in fields_data if 'field_key' in f]
    if len(keys) != len(set(keys)):
        msg = 'Chaves de campos (field_key) duplicadas no formulário.'
        raise ValidationError(msg)

    # 2. Buscar ProcessTemplate
    p_stmt = select(ProcessTemplate).where(
        ProcessTemplate.key == process_template_key,
        ProcessTemplate.deleted_at.is_(None),
    )
    p_res = await session.execute(p_stmt)
    process_template = p_res.scalar_one_or_none()
    if not process_template:
        raise NotFoundError(
            f"Template de processo '{process_template_key}' não encontrado."
        )

    # 3. Buscar FormTemplate
    f_stmt = (
        select(FormTemplate)
        .where(
            FormTemplate.key == form_template_key,
            FormTemplate.deleted_at.is_(None),
        )
        .options(selectinload(FormTemplate.fields))
    )
    f_res = await session.execute(f_stmt)
    form_template = f_res.scalar_one_or_none()
    if not form_template:
        raise NotFoundError(
            f"Template de formulário '{form_template_key}' não encontrado."
        )

    if name:
        form_template.name = name
    if description is not None:
        form_template.description = description
    form_template.version += 1
    form_template.set_update_audit(user_id)

    # 4. Sincronizar FormField no banco
    existing_stmt = select(FormField).where(
        FormField.form_template_id == form_template.id,
        FormField.deleted_at.is_(None),
    )
    existing_fields = {
        f.field_key: f
        for f in (await session.execute(existing_stmt)).scalars().all()
    }

    processed_keys = set()
    result_fields: list[FormField] = []

    for f_data in fields_data:
        f_key = f_data['field_key']
        processed_keys.add(f_key)

        v_rules = dict(f_data.get('validation_rules') or {})
        if f_data.get('section'):
            v_rules['section'] = f_data['section']

        if f_key in existing_fields:
            field = existing_fields[f_key]
            field.label = f_data['label']
            field.field_type = f_data.get('field_type', 'text')
            field.help_text = f_data.get('help_text')
            field.is_required = f_data.get('is_required', False)
            field.order_index = f_data.get('order_index', 0)
            field.options = f_data.get('options')
            field.validation_rules = v_rules
            field.ai_evaluation_enabled = f_data.get(
                'ai_evaluation_enabled', False
            )
            field.ai_context_instructions = f_data.get(
                'ai_context_instructions'
            )
            field.ai_validation_rules = f_data.get('ai_validation_rules')
            field.set_update_audit(user_id)
            result_fields.append(field)
        else:
            field = FormField(
                form_template_id=form_template.id,
                field_key=f_key,
                label=f_data['label'],
                field_type=f_data.get('field_type', 'text'),
                help_text=f_data.get('help_text'),
                is_required=f_data.get('is_required', False),
                order_index=f_data.get('order_index', 0),
                options=f_data.get('options'),
                validation_rules=v_rules,
                ai_evaluation_enabled=f_data.get(
                    'ai_evaluation_enabled', False
                ),
                ai_context_instructions=f_data.get('ai_context_instructions'),
                ai_validation_rules=f_data.get('ai_validation_rules'),
            )
            field.set_creation_audit(user_id)
            session.add(field)
            result_fields.append(field)

    # Soft-delete nos campos removidos + limpeza em cascata das avaliações por
    # IA associadas a eles (senão a associação órfã trava o PUT de
    # evaluation-assignments, que valida a lista inteira).
    removed_keys = {
        f_key for f_key in existing_fields if f_key not in processed_keys
    }
    for f_key in removed_keys:
        existing_fields[f_key].set_deletion_audit(user_id)
    if removed_keys:
        await prune_evaluation_assignments(
            session, form_template.id, removed_keys, user_id
        )

    # 5. Sincronizar ProcessTemplateVersion (definition_payload)
    v_stmt = (
        select(ProcessTemplateVersion)
        .where(
            ProcessTemplateVersion.template_id == process_template.id,
            ProcessTemplateVersion.deleted_at.is_(None),
            ProcessTemplateVersion.is_published.is_(True),
        )
        .order_by(ProcessTemplateVersion.version_number.desc())
    )
    latest_version = (await session.execute(v_stmt)).scalars().first()
    if latest_version and latest_version.definition_payload:
        payload = dict(latest_version.definition_payload)
        forms_list = list(payload.get('forms', []))
        updated_forms = []
        found_form = False

        for frm in forms_list:
            if frm.get('key') == form_template_key:
                found_form = True
                updated_form = dict(frm)
                if name:
                    updated_form['name'] = name
                if description is not None:
                    updated_form['description'] = description
                updated_form['version'] = form_template.version
                updated_form['fields'] = fields_data
                updated_forms.append(updated_form)
            else:
                updated_forms.append(frm)

        if not found_form:
            updated_forms.append({
                'key': form_template_key,
                'name': name or form_template.name,
                'version': form_template.version,
                'description': description or form_template.description,
                'fields': fields_data,
            })

        payload['forms'] = updated_forms
        latest_version.definition_payload = payload
        latest_version.set_update_audit(user_id)

    await session.flush()
    return form_template, result_fields
