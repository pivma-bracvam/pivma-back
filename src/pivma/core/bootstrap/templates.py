import asyncio
from copy import deepcopy
from datetime import UTC, datetime
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.errors import ValidationError
from pivma.core.services.catalog.process_templates import (
    prune_evaluation_assignments,
)
from pivma.core.workflow.definition import validate_execution_scopes
from pivma.infra.db.models import (
    FormField,
    FormTemplate,
    ProcessTemplate,
    ProcessTemplateVersion,
)
from pivma.infra.settings import get_settings


@lru_cache(maxsize=64)
def _read_yaml_cached(resolved_path: str, mtime_ns: int) -> dict[str, Any]:
    del mtime_ns
    with open(resolved_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def load_yaml_template(file_path: Path | str) -> dict[str, Any]:
    path = Path(file_path).resolve()
    return deepcopy(_read_yaml_cached(str(path), path.stat().st_mtime_ns))


async def _sync_form_fields(
    session: AsyncSession,
    form_template_id: Any,
    fields_data: list[dict[str, Any]],
) -> None:
    existing_fields = {
        field.field_key: field
        for field in (
            await session.scalars(
                select(FormField).where(
                    FormField.form_template_id == form_template_id,
                    FormField.deleted_at.is_(None),
                )
            )
        ).all()
    }
    for fld in fields_data:
        field = existing_fields.get(fld['field_key'])

        if field is None:
            field = FormField(
                form_template_id=form_template_id,
                field_key=fld['field_key'],
                label=fld['label'],
                field_type=fld['field_type'],
                help_text=fld.get('help_text'),
                is_required=fld.get('is_required', False),
                order_index=fld.get('order_index', 0),
                options=fld.get('options'),
                validation_rules=fld.get('validation_rules'),
                ai_evaluation_enabled=fld.get('ai_evaluation_enabled', False),
                ai_context_instructions=fld.get('ai_context_instructions'),
                ai_validation_rules=fld.get('ai_validation_rules'),
            )
            session.add(field)
        else:
            field.label = fld['label']
            field.field_type = fld['field_type']
            field.help_text = fld.get('help_text')
            field.is_required = fld.get('is_required', False)
            field.order_index = fld.get('order_index', 0)
            field.options = fld.get('options')
            field.validation_rules = fld.get('validation_rules')
            field.ai_evaluation_enabled = fld.get(
                'ai_evaluation_enabled', False
            )
            field.ai_context_instructions = fld.get('ai_context_instructions')
            field.ai_validation_rules = fld.get('ai_validation_rules')

    # Campos fora do YAML (criados pelo editor) saem com as avaliações deles.
    yaml_keys = {fld['field_key'] for fld in fields_data}
    extra_fields = [
        field
        for key, field in existing_fields.items()
        if key not in yaml_keys
    ]
    for field in extra_fields:
        field.deleted_at = datetime.now(UTC)
    if extra_fields:
        await prune_evaluation_assignments(
            session,
            form_template_id,
            {field.field_key for field in extra_fields},
            None,
        )


async def _sync_forms(
    session: AsyncSession, forms_data: list[dict[str, Any]]
) -> tuple[list[FormTemplate], set[str]]:
    """Devolve os formulários e as chaves dos que o editor alterou."""
    synced = []
    edited_keys = set()
    for f_data in forms_data:
        f_key = f_data['key']
        stmt = select(FormTemplate).where(
            FormTemplate.key == f_key, FormTemplate.deleted_at.is_(None)
        )
        res = await session.execute(stmt)
        form = res.scalar_one_or_none()

        if form is None:
            form = FormTemplate(
                key=f_key,
                name=f_data['name'],
                version=f_data.get('version', 1),
                description=f_data.get('description'),
            )
            session.add(form)
            await session.flush()
        elif form.version > f_data.get('version', 1):
            # O editor soma 1 à versão a cada gravação: o banco prevalece
            # até o YAML subir a versão acima dela.
            edited_keys.add(f_key)
            synced.append(form)
            continue
        else:
            form.name = f_data['name']
            form.version = f_data.get('version', 1)
            form.description = f_data.get('description')

        await _sync_form_fields(session, form.id, f_data.get('fields', []))
        synced.append(form)
    return synced, edited_keys


def _keep_edited_forms(
    data: dict[str, Any],
    current_payload: dict[str, Any] | None,
    edited_keys: set[str],
) -> dict[str, Any]:
    """Troca, no YAML, a entrada dos formulários editados pela que está na
    definição gravada."""
    if not edited_keys or not current_payload:
        return data
    current = {f['key']: f for f in current_payload.get('forms', [])}
    forms = [
        current.get(f['key'], f) if f['key'] in edited_keys else f
        for f in data.get('forms', [])
    ]
    return {**data, 'forms': forms}


async def _sync_process_template_and_version(
    session: AsyncSession, data: dict[str, Any], edited_form_keys: set[str]
) -> tuple[ProcessTemplate, ProcessTemplateVersion]:
    pt_data = data['process_template']
    p_key = pt_data['key']
    stmt = select(ProcessTemplate).where(
        ProcessTemplate.key == p_key, ProcessTemplate.deleted_at.is_(None)
    )
    res = await session.execute(stmt)
    process_template = res.scalar_one_or_none()

    if process_template is None:
        process_template = ProcessTemplate(
            key=p_key,
            name=pt_data['name'],
            description=pt_data.get('description'),
            is_active=pt_data.get('is_active', True),
            display_order=pt_data.get('display_order'),
        )
        session.add(process_template)
        await session.flush()
    else:
        process_template.name = pt_data['name']
        process_template.description = pt_data.get('description')
        process_template.is_active = pt_data.get('is_active', True)
        process_template.display_order = pt_data.get('display_order')

    version_num = pt_data.get('version', 1)
    v_stmt = select(ProcessTemplateVersion).where(
        ProcessTemplateVersion.template_id == process_template.id,
        ProcessTemplateVersion.version_number == version_num,
        ProcessTemplateVersion.deleted_at.is_(None),
    )
    v_res = await session.execute(v_stmt)
    version = v_res.scalar_one_or_none()

    latest = await session.scalar(
        select(ProcessTemplateVersion)
        .where(
            ProcessTemplateVersion.template_id == process_template.id,
            ProcessTemplateVersion.deleted_at.is_(None),
        )
        .order_by(ProcessTemplateVersion.version_number.desc())
    )
    payload = _keep_edited_forms(
        data, latest.definition_payload if latest else None, edited_form_keys
    )

    if version is None:
        version = ProcessTemplateVersion(
            template_id=process_template.id,
            version_number=version_num,
            definition_payload=payload,
            is_published=True,
        )
        session.add(version)
        await session.flush()
    else:
        version.definition_payload = payload

    return process_template, version


def _activities(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        activity
        for phase in payload.get('phases', [])
        for activity in phase.get('activities', [])
    ]


def validate_activity_access(data: dict[str, Any]) -> None:
    """Recusa o template antes de gravar se alguma atividade estiver fora da
    matriz de acesso ou declarar `access` (Spec 051, FR-006 e FR-010)."""
    template_key = data.get('process_template', {}).get('key')
    matrix = current_access_matrix()
    for activity in _activities(data):
        key = activity.get('key')
        if 'access' in activity:
            raise ValidationError(
                f'Template {template_key!r}: atividade {key!r} declara '
                "'access'; as concessões ficam na matriz de acesso."
            )
        if key not in matrix.grants:
            raise ValidationError(
                f'Template {template_key!r}: atividade {key!r} fora da '
                'matriz de acesso.'
            )


async def validate_saved_versions(session: AsyncSession) -> None:
    """Toda versão salva e não excluída tem só atividades da matriz.

    Processos antigos ficam em versões sem YAML; sem a linha na matriz, a
    atividade deles some para todos (Spec 051, FR-010, research R7).
    """
    matrix = current_access_matrix()
    rows = await session.execute(
        select(
            ProcessTemplate.key,
            ProcessTemplateVersion.version_number,
            ProcessTemplateVersion.definition_payload,
        )
        .select_from(ProcessTemplateVersion)
        .join(
            ProcessTemplate,
            ProcessTemplate.id == ProcessTemplateVersion.template_id,
        )
        .where(ProcessTemplateVersion.deleted_at.is_(None))
        .order_by(ProcessTemplate.key, ProcessTemplateVersion.version_number)
        # O template aposentado fica excluído, e as versões dele continuam
        # servindo aos processos que nasceram nelas.
        .execution_options(skip_soft_delete_filter=True)
    )
    for template_key, version_number, payload in rows:
        for activity in _activities(payload or {}):
            if activity.get('key') not in matrix.grants:
                raise ValidationError(
                    f'Template {template_key!r} v{version_number}: atividade '
                    f'{activity.get("key")!r} fora da matriz de acesso.'
                )


def validate_display_order(data: dict[str, Any]) -> None:
    """Recusa o YAML sem ordem de exibição inteira >= 1 (Spec 043,
    FR-003a)."""
    pt_data = data.get('process_template', {})
    order = pt_data.get('display_order')
    if type(order) is not int or order < 1:
        raise ValidationError(
            f'Template {pt_data.get("key")!r}: display_order deve ser um '
            'inteiro maior ou igual a 1.'
        )


async def sync_template_from_dict(
    session: AsyncSession, data: dict[str, Any]
) -> tuple[ProcessTemplate, ProcessTemplateVersion, list[FormTemplate]]:
    validate_activity_access(data)
    validate_execution_scopes(data)
    synced_forms, edited_form_keys = await _sync_forms(
        session, data.get('forms', [])
    )
    process_template, version = await _sync_process_template_and_version(
        session, data, edited_form_keys
    )
    await session.commit()
    return process_template, version, synced_forms


TEMPLATES_DIR = Path(__file__).parent / 'data' / 'templates'


@cache
def bundled_templates() -> tuple[dict[str, Any], ...]:
    """Os YAMLs de template versionados, lidos uma vez por processo.

    Só para leitura: `bootstrap_all_templates` relê os arquivos.
    """
    return tuple(
        load_yaml_template(yaml_file)
        for yaml_file in sorted(TEMPLATES_DIR.glob('*.yaml'))
    )


async def bootstrap_all_templates(session: AsyncSession) -> None:
    templates_dir = TEMPLATES_DIR
    if not templates_dir.exists():
        return

    # Valida todos os YAMLs antes de gravar: sync_template_from_dict faz
    # commit a cada template.
    templates = [
        load_yaml_template(yaml_file)
        for yaml_file in sorted(templates_dir.glob('*.yaml'))
    ]
    for data in templates:
        validate_display_order(data)

    loaded_keys = set()
    loaded_form_keys = set()
    for data in templates:
        if 'process_template' in data and 'key' in data['process_template']:
            loaded_keys.add(data['process_template']['key'])
        for f_data in data.get('forms', []):
            if 'key' in f_data:
                loaded_form_keys.add(f_data['key'])
        await sync_template_from_dict(session, data)

    # Desativar e soft-delete em templates descontinuados (ex: full_validation)
    all_stmt = select(ProcessTemplate).where(
        ProcessTemplate.deleted_at.is_(None)
    )
    res = await session.execute(all_stmt)
    for pt in res.scalars().all():
        if pt.key not in loaded_keys:
            pt.is_active = False
            pt.deleted_at = datetime.now(UTC)

    # Desativar e soft-delete em form templates descontinuados (ex:
    # triage_review_v1)
    all_forms_stmt = select(FormTemplate).where(
        FormTemplate.deleted_at.is_(None)
    )
    forms_res = await session.execute(all_forms_stmt)
    for ft in forms_res.scalars().all():
        if ft.key not in loaded_form_keys:
            ft.deleted_at = datetime.now(UTC)

    await session.commit()
    await validate_saved_versions(session)


async def main() -> None:
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL)
    async with AsyncSession(engine) as session:
        await bootstrap_all_templates(session)
    await engine.dispose()
    print('Process templates bootstrap completed successfully.')


if __name__ == '__main__':
    asyncio.run(main())
