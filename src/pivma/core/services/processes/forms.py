"""Formulário de atividade e anexos de campo (Spec 016, Spec 049).

Leitura do formulário com valores, anexos e pareceres visíveis, e o envio,
a remoção e o download de anexo. Sem commit: o router grava e só então
apaga do disco o arquivo substituído ou removido.
"""

from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from pivma.core.access.authorization import (
    AccessLevel,
    has_process_review_access,
    require_activity_access,
)
from pivma.core.access.visibility import visible_process
from pivma.core.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
    form_field_errors,
)
from pivma.core.schemas.common import FieldReviewSummary
from pivma.core.schemas.processes import (
    AttachmentMetadata,
    FormFieldDefinition,
    FormInstanceResponse,
)
from pivma.core.services.processes.attachments import (
    Upload,
    resolve_allowed_extensions,
    resolve_max_bytes,
    store_upload,
    validate_extension,
)
from pivma.core.workflow.definition import PER_LABORATORY
from pivma.core.workflow.engine import (
    advance_from,
    complete_run,
    ensure_process_mutable,
    utc_now,
)
from pivma.core.workflow.handlers import SubmittedForm, handler_for
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Artifact,
    AuditEvent,
    EvaluationRun,
    FieldReview,
    FormField,
    FormInstance,
    FormTemplate,
    FormValue,
    ProcessInstance,
)
from pivma.infra.settings import Settings
from pivma.infra.storage import attachment_abspath, attachment_relpath


def _extract_form_field_value(fv: Any, field_type: str) -> Any:  # noqa: PLR0911
    if field_type in {'text', 'textarea'}:
        return fv.text_value
    if field_type == 'integer':
        return int(fv.numeric_value) if fv.numeric_value is not None else None
    if field_type == 'float':
        return (
            float(fv.numeric_value) if fv.numeric_value is not None else None
        )
    if field_type == 'boolean':
        return fv.boolean_value
    if field_type == 'date':
        return fv.date_value.isoformat() if fv.date_value else None
    if field_type == 'file_upload':
        return None
    return fv.json_value


def attachment_metadata(artifact: Artifact) -> AttachmentMetadata:
    meta = artifact.metadata_payload or {}
    return AttachmentMetadata(
        artifact_id=artifact.id,
        filename=meta.get('original_filename') or artifact.name,
        size=artifact.file_size or 0,
        mime_type=artifact.mime_type,
        extension=meta.get('extension') or '',
        checksum_sha256=artifact.checksum_sha256 or '',
        uploaded_at=artifact.created_at,
    )


async def _attachments_by_field_key(
    session: AsyncSession, form_inst: Any, fields: list[FormField]
) -> dict[str, AttachmentMetadata]:
    file_field_keys = {
        f.id: f.field_key for f in fields if f.field_type == 'file_upload'
    }
    if not file_field_keys:
        return {}
    by_artifact = {
        fv.file_attachment_id: file_field_keys[fv.form_field_id]
        for fv in form_inst.values
        if fv.deleted_at is None
        and fv.form_field_id in file_field_keys
        and fv.file_attachment_id is not None
    }
    if not by_artifact:
        return {}
    rows = (
        (
            await session.execute(
                select(Artifact).where(
                    Artifact.id.in_(by_artifact.keys()),
                    Artifact.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    return {by_artifact[a.id]: attachment_metadata(a) for a in rows}


async def form_response(
    session: AsyncSession,
    user_id: UUID,
    process_id: UUID,
    activity_key: str,
    run_number: int | None,
) -> FormInstanceResponse:
    """Formulário da execução com valores, anexos e pareceres visíveis."""
    _, run, form_inst, template, fields = await get_current_form_instance(
        session,
        process_id,
        activity_key,
        user_id,
        run_number=run_number,
    )

    field_map = {f.id: f for f in fields}
    values_dict: dict[str, Any] = {}
    for fv in form_inst.values:
        if fv.deleted_at is None and fv.form_field_id in field_map:
            fld = field_map[fv.form_field_id]
            if fld.field_type == 'file_upload':
                continue
            values_dict[fld.field_key] = _extract_form_field_value(
                fv, fld.field_type
            )

    attachments = await _attachments_by_field_key(session, form_inst, fields)

    reviews = [
        fr
        for fr in form_inst.reviews
        if fr.deleted_at is None and fr.form_field_id in field_map
    ]
    # Sem `triage.review`, só os pareceres de triagem já decidida: o rascunho
    # do triador fica com ele (Spec 049, mesmo critério de
    # `submission_run_reviews`).
    if reviews and not await has_process_review_access(session, user_id):
        decided = set(
            await session.scalars(
                select(ActivityRun.id).where(
                    ActivityRun.id.in_({fr.activity_run_id for fr in reviews}),
                    ActivityRun.status == 'COMPLETED',
                )
            )
        )
        reviews = [fr for fr in reviews if fr.activity_run_id in decided]

    reviews_dict: dict[str, FieldReviewSummary] = {}
    for fr in reviews:
        fld = field_map[fr.form_field_id]
        reviews_dict[fld.field_key] = FieldReviewSummary(
            status=fr.status,
            comments=fr.comments,
            reviewed_at=fr.reviewed_at,
        )

    previous_reviews = (
        await submission_run_reviews(session, process_id, run.run_number - 1)
        if activity_key == 'proposal_submission'
        else {}
    )

    return FormInstanceResponse(
        form_instance_id=form_inst.id,
        template_key=template.key,
        is_submitted=form_inst.is_submitted,
        fields=[
            FormFieldDefinition(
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
                attachment=attachments.get(f.field_key),
            )
            for f in fields
        ],
        values=values_dict,
        reviews=reviews_dict,
        previous_reviews=previous_reviews,
    )


# ---------------------------------------------------------------------------
# Anexos de campo (Spec 016)
# ---------------------------------------------------------------------------


async def _load_file_field(  # noqa: PLR0913
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    field_key: str,
    user_id: UUID,
    *,
    access: AccessLevel = 'view',
    run_number: int | None = None,
) -> tuple[Any, Any, FormField]:
    _, run, form_inst, _, fields = await get_current_form_instance(
        session,
        process_id,
        activity_key,
        user_id,
        access,
        run_number=run_number,
    )

    field = next((f for f in fields if f.field_key == field_key), None)
    if field is None:
        raise NotFoundError('Campo não encontrado.')
    if field.field_type != 'file_upload':
        raise ValidationError(
            'O campo indicado não aceita anexos.', code='not_a_file_field'
        )
    return run, form_inst, field


async def _editable_file_field(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    field_key: str,
    user_id: UUID,
) -> tuple[Any, Any, FormField]:
    run, form_inst, field = await _load_file_field(
        session, process_id, activity_key, field_key, user_id, access='edit'
    )
    await ensure_process_mutable(session, process_id)
    if form_inst.is_submitted:
        raise ConflictError(
            'O formulário submetido é imutável.', code='form_submitted'
        )
    return run, form_inst, field


async def _active_form_value(
    session: AsyncSession, form_instance_id: UUID, form_field_id: UUID
) -> FormValue | None:
    return await session.scalar(
        select(FormValue).where(
            FormValue.form_instance_id == form_instance_id,
            FormValue.form_field_id == form_field_id,
            FormValue.deleted_at.is_(None),
        )
    )


async def upload_attachment(  # noqa: PLR0913, PLR0914, PLR0917
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    process_id: UUID,
    activity_key: str,
    field_key: str,
    file: Upload,
    content_type: str | None,
) -> tuple[Artifact, bool, Path | None]:
    """Grava o anexo do campo e devolve o artefato, se substituiu um
    anterior e o caminho do arquivo anterior a apagar depois do commit.
    """
    run, form_inst, field = await _editable_file_field(
        session, process_id, activity_key, field_key, user_id
    )

    allowed = resolve_allowed_extensions(field, settings)
    max_bytes = resolve_max_bytes(field, settings)
    extension = validate_extension(file.filename, allowed)

    artifact = Artifact(
        process_instance_id=process_id,
        activity_run_id=run.id,
        key='form_attachment',
        name=(file.filename or 'anexo')[:255],
        status='DRAFT',
        metadata_payload={
            'field_key': field_key,
            'original_filename': file.filename,
            'extension': extension,
        },
    )
    artifact.set_creation_audit(user_id)
    session.add(artifact)
    await session.flush()

    relpath = attachment_relpath(process_id, artifact.id, extension)
    dest = attachment_abspath(settings, relpath)
    size, checksum = await store_upload(file, dest, max_bytes)

    artifact.file_path = relpath
    artifact.file_size = size
    artifact.mime_type = content_type
    artifact.checksum_sha256 = checksum

    form_value = await _active_form_value(session, form_inst.id, field.id)
    replaced_previous = False
    previous_abspath = None
    if form_value is None:
        form_value = FormValue(
            form_instance_id=form_inst.id, form_field_id=field.id
        )
        form_value.set_creation_audit(user_id)
        session.add(form_value)
    else:
        form_value.set_update_audit(user_id)
        if form_value.file_attachment_id is not None:
            previous = await session.get(
                Artifact, form_value.file_attachment_id
            )
            preserve_previous = await is_artifact_referenced_by_submitted_form(
                session, form_value.file_attachment_id
            )
            if (
                previous is not None
                and previous.deleted_at is None
                and not preserve_previous
            ):
                previous.set_deletion_audit(user_id)
                replaced_previous = True
                if previous.file_path:
                    previous_abspath = attachment_abspath(
                        settings, previous.file_path
                    )
            elif previous is not None and previous.deleted_at is None:
                replaced_previous = True
    form_value.file_attachment_id = artifact.id

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='FORM_ATTACHMENT_UPLOADED',
            context_data={
                'activity_key': activity_key,
                'field_key': field_key,
                'artifact_id': str(artifact.id),
                'replaced_previous': replaced_previous,
            },
        )
    )
    return artifact, replaced_previous, previous_abspath


async def remove_attachment(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    process_id: UUID,
    activity_key: str,
    field_key: str,
) -> Path | None:
    """Tira o anexo do campo; devolve o arquivo a apagar depois do commit."""
    run, form_inst, field = await _editable_file_field(
        session, process_id, activity_key, field_key, user_id
    )

    form_value = await _active_form_value(session, form_inst.id, field.id)
    if form_value is None or form_value.file_attachment_id is None:
        raise NotFoundError('Campo sem anexo.')

    artifact = await session.get(Artifact, form_value.file_attachment_id)
    removed_abspath = None
    preserve_artifact = await is_artifact_referenced_by_submitted_form(
        session, form_value.file_attachment_id
    )
    if (
        artifact is not None
        and artifact.deleted_at is None
        and not preserve_artifact
    ):
        artifact.set_deletion_audit(user_id)
        if artifact.file_path:
            removed_abspath = attachment_abspath(settings, artifact.file_path)
    form_value.file_attachment_id = None
    form_value.set_update_audit(user_id)

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='FORM_ATTACHMENT_REMOVED',
            context_data={
                'activity_key': activity_key,
                'field_key': field_key,
            },
        )
    )
    return removed_abspath


async def attachment_for_download(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    user_id: UUID,
    process_id: UUID,
    activity_key: str,
    field_key: str,
    run_number: int | None,
) -> tuple[Artifact, Path]:
    """Artefato do anexo do campo e o caminho do arquivo em disco."""
    _run, form_inst, field = await _load_file_field(
        session,
        process_id,
        activity_key,
        field_key,
        user_id,
        run_number=run_number,
    )
    form_value = await _active_form_value(session, form_inst.id, field.id)
    if form_value is None or form_value.file_attachment_id is None:
        raise NotFoundError('Campo sem anexo.')
    artifact = await session.get(Artifact, form_value.file_attachment_id)
    if artifact is None or artifact.deleted_at is not None:
        raise NotFoundError('Anexo não encontrado.')

    abspath = attachment_abspath(settings, artifact.file_path or '')
    if not abspath.is_file():
        raise NotFoundError('Anexo não encontrado.')
    return artifact, abspath


async def get_current_form_instance(  # noqa: PLR0913
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    user_id: UUID | None = None,
    access: AccessLevel = 'view',
    *,
    run_number: int | None = None,
) -> tuple[
    ActivityInstance,
    ActivityRun,
    FormInstance,
    FormTemplate,
    list[FormField],
]:
    if user_id is not None:
        process_exists = await session.scalar(
            select(ProcessInstance.id).where(
                ProcessInstance.id == process_id,
                ProcessInstance.deleted_at.is_(None),
            )
        )
        if process_exists is None:
            raise NotFoundError('Processo não encontrado.')

    stmt = (
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == activity_key,
            ActivityInstance.deleted_at.is_(None),
        )
        .options(
            selectinload(ActivityInstance.runs)
            .selectinload(ActivityRun.form_instances)
            .selectinload(FormInstance.values),
            selectinload(ActivityInstance.runs)
            .selectinload(ActivityRun.form_instances)
            .selectinload(FormInstance.reviews),
        )
        # A execução mais recente decide o formulário corrente: recarrega a
        # coleção para não usar `runs` antigo do identity map da sessão.
        .execution_options(populate_existing=True)
    )
    act = (await session.execute(stmt)).scalar_one_or_none()
    if not act:
        raise NotFoundError(f'Atividade {activity_key!r} não encontrada.')
    if user_id is not None:
        await require_activity_access(session, user_id, act, access)
    if act.execution_scope == PER_LABORATORY:
        # Rota única de formulário escolheria a execução de um laboratório
        # qualquer; as issues da Etapa 3 estendem quando precisarem (R7).
        raise ConflictError(
            f'Atividade {activity_key!r} é executada por laboratório.'
        )

    runs = sorted(
        [r for r in act.runs if r.deleted_at is None],
        key=lambda x: x.run_number,
        reverse=True,
    )
    if not runs:
        raise NotFoundError(f'Sem execuções na atividade {activity_key!r}.')

    current_run = (
        runs[0]
        if run_number is None
        else next((r for r in runs if r.run_number == run_number), None)
    )
    if current_run is None:
        raise NotFoundError(
            f'Execução {run_number} não encontrada na atividade '
            f'{activity_key!r}.'
        )
    form_instances = [
        fi for fi in current_run.form_instances if fi.deleted_at is None
    ]
    if not form_instances:
        raise NotFoundError(f'Sem formulário na atividade {activity_key!r}.')

    form_instance = form_instances[0]

    f_stmt = (
        select(FormTemplate)
        .where(
            FormTemplate.id == form_instance.form_template_id,
            FormTemplate.deleted_at.is_(None),
        )
        .options(selectinload(FormTemplate.fields))
    )
    template = (await session.execute(f_stmt)).scalar_one_or_none()
    if not template:
        raise NotFoundError('Template do formulário não encontrado.')

    fields = sorted(
        [f for f in template.fields if f.deleted_at is None],
        key=lambda x: x.order_index,
    )
    return act, current_run, form_instance, template, fields


async def get_current_activity_run(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    user_id: UUID | None = None,
    access: AccessLevel = 'view',
) -> tuple[ActivityInstance, ActivityRun]:
    """Obtém a ActivityInstance e sua execução mais recente ativa.

    Não exige a presença de FormInstance.
    """
    if user_id is not None:
        process_exists = await session.scalar(
            select(ProcessInstance.id).where(
                ProcessInstance.id == process_id,
                ProcessInstance.deleted_at.is_(None),
            )
        )
        if process_exists is None:
            raise NotFoundError('Processo não encontrado.')

    stmt = (
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == activity_key,
            ActivityInstance.deleted_at.is_(None),
        )
        .options(
            selectinload(ActivityInstance.runs),
        )
        .execution_options(populate_existing=True)
    )
    act = (await session.execute(stmt)).scalar_one_or_none()
    if not act:
        raise NotFoundError(f'Atividade {activity_key!r} não encontrada.')
    if user_id is not None:
        await require_activity_access(session, user_id, act, access)
    if act.execution_scope == PER_LABORATORY:
        # Rota única de formulário escolheria a execução de um laboratório
        # qualquer; as issues da Etapa 3 estendem quando precisarem (R7).
        raise ConflictError(
            f'Atividade {activity_key!r} é executada por laboratório.'
        )

    runs = sorted(
        [r for r in act.runs if r.deleted_at is None],
        key=lambda x: x.run_number,
        reverse=True,
    )
    if not runs:
        raise NotFoundError(f'Sem execuções na atividade {activity_key!r}.')

    return act, runs[0]


def set_value_on_field(
    form_value: FormValue, field_type: str, val: Any
) -> None:
    if field_type in {'text', 'textarea'}:
        form_value.text_value = str(val) if val is not None else None
    elif field_type == 'integer':
        form_value.numeric_value = int(val) if val is not None else None
    elif field_type == 'float':
        form_value.numeric_value = float(val) if val is not None else None
    elif field_type == 'boolean':
        form_value.boolean_value = bool(val) if val is not None else None
    elif field_type == 'date':
        if isinstance(val, str):
            form_value.date_value = date.fromisoformat(val)
        elif isinstance(val, date):
            form_value.date_value = val
        else:
            form_value.date_value = None
    elif field_type == 'file_upload':
        # Anexos vivem em `file_attachment_id`, gerido pela rota de anexo.
        return
    else:
        form_value.json_value = val


def clear_form_value(form_value: FormValue) -> None:
    """Limpa todas as colunas de armazenamento antes de gravar um valor."""
    form_value.text_value = None
    form_value.numeric_value = None
    form_value.boolean_value = None
    form_value.date_value = None
    form_value.json_value = None


def form_value_to_python(  # noqa: PLR0911
    form_value: FormValue, field_type: str
) -> Any:
    if field_type in {'text', 'textarea'}:
        return form_value.text_value
    if field_type == 'integer':
        return (
            int(form_value.numeric_value)
            if form_value.numeric_value is not None
            else None
        )
    if field_type == 'float':
        return (
            float(form_value.numeric_value)
            if form_value.numeric_value is not None
            else None
        )
    if field_type == 'boolean':
        return form_value.boolean_value
    if field_type == 'date':
        return (
            form_value.date_value.isoformat()
            if form_value.date_value
            else None
        )
    if field_type == 'file_upload':
        return None
    return form_value.json_value


def draft_validation_error(
    field_key: str, code: str, message: str
) -> dict[str, str]:
    return {'field_key': field_key, 'code': code, 'message': message}


def _configured_option_values(options: Any) -> list[Any]:
    if not isinstance(options, list):
        return []
    result: list[Any] = []
    for option in options:
        if isinstance(option, dict) and 'value' in option:
            result.append(option['value'])
        elif isinstance(option, (str, int, float, bool)):
            result.append(option)
    return result


def draft_value_errors(  # noqa: PLR0912
    fields: list[FormField], values_dict: dict[str, Any]
) -> None:
    field_map = {field.field_key: field for field in fields}
    errors: list[dict[str, str]] = []

    for field_key, value in values_dict.items():
        field = field_map.get(field_key)
        if field is None:
            errors.append(
                draft_validation_error(
                    field_key,
                    'unknown_field',
                    (
                        f"O campo '{field_key}' não pertence à definição "
                        'do formulário.'
                    ),
                )
            )
            continue

        field_type = field.field_type
        if field_type == 'file_upload':
            errors.append(
                draft_validation_error(
                    field_key,
                    'file_upload_uses_attachment_endpoint',
                    (
                        'Anexos são enviados pela rota dedicada '
                        '.../form/fields/{field_key}/attachment, não no '
                        'corpo do rascunho.'
                    ),
                )
            )
            continue

        if value is None:
            continue

        compatible = True
        code = 'invalid_type'
        if field_type in {'text', 'textarea'}:
            compatible = isinstance(value, str)
        elif field_type == 'integer':
            compatible = isinstance(value, int) and not isinstance(value, bool)
        elif field_type == 'float':
            compatible = isinstance(value, (int, float)) and not isinstance(
                value, bool
            )
        elif field_type == 'boolean':
            compatible = isinstance(value, bool)
        elif field_type == 'date':
            if isinstance(value, str):
                try:
                    compatible = date.fromisoformat(value).isoformat() == value
                except ValueError:
                    compatible = False
            else:
                compatible = False
        elif field_type == 'select':
            compatible = any(
                value == option
                for option in _configured_option_values(field.options)
            )
            code = 'invalid_option'
        else:
            compatible = False
            code = 'unsupported_field_type'

        if not compatible:
            errors.append(
                draft_validation_error(
                    field_key,
                    code,
                    f"Valor incompatível com o tipo '{field_type}'.",
                )
            )
            continue

        if field_type in {'integer', 'float'}:
            rules = field.validation_rules or {}
            minimum = rules.get('min')
            maximum = rules.get('max')
            if minimum is not None and value < minimum:
                errors.append(
                    draft_validation_error(
                        field_key,
                        'min_value',
                        f'O valor deve ser maior ou igual a {minimum}.',
                    )
                )
            if maximum is not None and value > maximum:
                errors.append(
                    draft_validation_error(
                        field_key,
                        'max_value',
                        f'O valor deve ser menor ou igual a {maximum}.',
                    )
                )

    return errors


def _form_values_error(errors: list[dict[str, str]]) -> ValidationError:
    return ValidationError(
        'Há campos do formulário com valores inválidos.',
        code='invalid_form_values',
        fields=form_field_errors(errors),
    )


async def _visible_submission(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> None:
    """Exige ver a submissão, além do cabeçalho do processo (Spec 030)."""
    await visible_process(session, process_id, user_id)
    submission_act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if submission_act is None:
        raise NotFoundError('Processo não encontrado.')
    await require_activity_access(session, user_id, submission_act, 'view')


async def list_returned_submission_versions(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> list[dict[str, Any]]:
    """Projeta versões submetidas que foram devolvidas para revisão."""
    await _visible_submission(session, process_id, user_id)
    revision_events = list(
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.event_type == 'REVISION_REQUESTED',
                AuditEvent.deleted_at.is_(None),
            )
            .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        )
    )
    returned_by_run: dict[int, AuditEvent] = {}
    for event in revision_events:
        context = event.context_data or {}
        try:
            previous_run = int(context['new_run_number']) - 1
        except KeyError, TypeError, ValueError:
            continue
        if previous_run > 0 and previous_run not in returned_by_run:
            returned_by_run[previous_run] = event

    if not returned_by_run:
        return []
    return await _load_submission_version_rows(
        session, process_id, returned_by_run
    )


async def get_returned_submission_version(
    session: AsyncSession,
    process_id: UUID,
    run_number: int,
    user_id: UUID,
) -> dict[str, Any]:
    await _visible_submission(session, process_id, user_id)
    revision_events = list(
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.event_type == 'REVISION_REQUESTED',
                AuditEvent.deleted_at.is_(None),
            )
            .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
        )
    )
    returned_by_run: dict[int, AuditEvent] = {}
    for event in revision_events:
        context = event.context_data or {}
        try:
            previous_run = int(context['new_run_number']) - 1
        except KeyError, TypeError, ValueError:
            continue
        if previous_run > 0 and previous_run not in returned_by_run:
            returned_by_run[previous_run] = event
    if run_number not in returned_by_run:
        raise NotFoundError('Versão de submissão não encontrada.')
    rows = await _load_submission_version_rows(
        session, process_id, {run_number: returned_by_run[run_number]}
    )
    if not rows:
        raise NotFoundError('Versão de submissão não encontrada.')
    return {
        **rows[0],
        'reviews': await submission_run_reviews(
            session, process_id, run_number
        ),
    }


async def submission_run_reviews(
    session: AsyncSession, process_id: UUID, run_number: int
) -> dict[str, dict[str, Any]]:
    """Pareceres por campo de uma execução da submissão, por `field_key`.

    Só entram pareceres de triagem concluída: o rascunho do triador não é
    consulta histórica (Spec 046). Sem filtro de exclusão em `FormField`: o
    parecer sobrevive ao campo que saiu da definição do formulário. Por isso
    a consulta dispensa o filtro global. A ordem deixa o parecer mais recente
    valer.
    """
    triage_run = aliased(ActivityRun)
    rows = await session.execute(
        select(
            FormField.field_key,
            FieldReview.status,
            FieldReview.comments,
            FieldReview.reviewed_at,
        )
        .join(FormField, FormField.id == FieldReview.form_field_id)
        .join(triage_run, triage_run.id == FieldReview.activity_run_id)
        .join(FormInstance, FormInstance.id == FieldReview.form_instance_id)
        .join(ActivityRun, ActivityRun.id == FormInstance.activity_run_id)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityRun.run_number == run_number,
            triage_run.status == 'COMPLETED',
            FieldReview.deleted_at.is_(None),
            FormInstance.deleted_at.is_(None),
            ActivityRun.deleted_at.is_(None),
            ActivityInstance.deleted_at.is_(None),
        )
        .order_by(FieldReview.reviewed_at)
        .execution_options(skip_soft_delete_filter=True)
    )
    return {
        row.field_key: {
            'status': row.status,
            'comments': row.comments,
            'reviewed_at': row.reviewed_at,
        }
        for row in rows
    }


async def _load_submission_version_rows(
    session: AsyncSession,
    process_id: UUID,
    returned_by_run: dict[int, AuditEvent],
) -> list[dict[str, Any]]:
    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if act is None:
        return []

    runs = list(
        await session.scalars(
            select(ActivityRun)
            .where(
                ActivityRun.activity_instance_id == act.id,
                ActivityRun.run_number.in_(returned_by_run.keys()),
                ActivityRun.status == 'COMPLETED',
                ActivityRun.deleted_at.is_(None),
            )
            .options(
                selectinload(ActivityRun.form_instances),
                selectinload(ActivityRun.artifacts),
            )
            .order_by(ActivityRun.run_number.desc())
        )
    )
    result: list[dict[str, Any]] = []
    for run in runs:
        form_instance = next(
            (
                item
                for item in run.form_instances
                if item.deleted_at is None and item.is_submitted
            ),
            None,
        )
        artifact = next(
            (
                item
                for item in run.artifacts
                if item.key == 'proposal_dossier' and item.deleted_at is None
            ),
            None,
        )
        if form_instance is None or artifact is None:
            continue
        metadata = artifact.metadata_payload or {}
        returned_event = returned_by_run[run.run_number]
        context = returned_event.context_data or {}
        submitted_at = form_instance.submitted_at or run.completed_at
        if submitted_at is None:
            continue
        result.append({
            'run_number': run.run_number,
            'submitted_at': submitted_at,
            'returned_at': returned_event.occurred_at,
            'title': metadata.get('title', ''),
            'return_justification': str(context.get('justification') or ''),
            'values': metadata.get('values') or {},
            'attachments': metadata.get('attachments') or [],
        })
    return result


async def is_artifact_referenced_by_submitted_form(
    session: AsyncSession, artifact_id: UUID
) -> bool:
    """Indica se um anexo ainda compõe algum snapshot submetido."""
    return (
        await session.scalar(
            select(FormValue.id)
            .join(FormInstance, FormInstance.id == FormValue.form_instance_id)
            .where(
                FormValue.file_attachment_id == artifact_id,
                FormValue.deleted_at.is_(None),
                FormInstance.is_submitted.is_(True),
                FormInstance.deleted_at.is_(None),
            )
            .limit(1)
        )
        is not None
    )


async def save_form_values_draft(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    values_dict: dict[str, Any],
    user_id: UUID,
) -> FormInstance:
    await ensure_process_mutable(session, process_id)
    _, current_run, form_instance, _, fields = await get_current_form_instance(
        session, process_id, activity_key, user_id, 'edit'
    )

    if form_instance.is_submitted:
        raise ConflictError('Formulário já submetido.')

    errors = draft_value_errors(fields, values_dict)
    if errors:
        raise _form_values_error(errors)

    field_map = {f.field_key: f for f in fields}
    val_stmt = select(FormValue).where(
        FormValue.form_instance_id == form_instance.id,
        FormValue.deleted_at.is_(None),
    )
    existing_vals = {
        v.form_field_id: v for v in (await session.execute(val_stmt)).scalars()
    }

    for f_key, val in values_dict.items():
        field = field_map[f_key]
        fv = existing_vals.get(field.id)
        if fv is None:
            fv = FormValue(
                form_instance_id=form_instance.id,
                form_field_id=field.id,
            )
            fv.set_creation_audit(user_id)
            session.add(fv)
        else:
            fv.set_update_audit(user_id)

        set_value_on_field(fv, field.field_type, val)

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=current_run.id,
            user_id=user_id,
            event_type='FORM_DRAFT_SAVED',
            context_data={'activity_key': activity_key},
        )
    )
    await session.flush()
    return form_instance


def _validate_form_values(
    fields: list[FormField], values_dict: dict[str, Any]
) -> None:
    errors = []
    for field in fields:
        if field.field_type == 'file_upload':
            # Anexos são validados por `_required_attachment_errors`, contra o
            # vínculo `FormValue.file_attachment_id`, não contra `values_dict`.
            continue
        val = values_dict.get(field.field_key)
        missing = val is None or (isinstance(val, str) and not val.strip())
        if field.is_required and (
            field.field_key not in values_dict or missing
        ):
            errors.append(
                f"O campo '{field.label}' ({field.field_key}) é obrigatório."
            )
    if errors:
        raise ValidationError('; '.join(errors))


async def _required_attachment_errors(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
) -> list[dict[str, str]]:
    required = {
        f.id: f
        for f in fields
        if f.field_type == 'file_upload' and f.is_required
    }
    if not required:
        return []
    rows = (
        (
            await session.execute(
                select(FormValue).where(
                    FormValue.form_instance_id == form_instance_id,
                    FormValue.form_field_id.in_(required.keys()),
                    FormValue.deleted_at.is_(None),
                    FormValue.file_attachment_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    satisfied = {fv.form_field_id for fv in rows}
    return [
        {
            'field_key': field.field_key,
            'code': 'attachment_required',
            'message': f"O anexo '{field.label}' é obrigatório.",
        }
        for field_id, field in required.items()
        if field_id not in satisfied
    ]


async def _mark_submitted_attachments(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
    user_id: UUID,
) -> list[dict[str, Any]]:
    file_fields = {
        f.id: f.field_key for f in fields if f.field_type == 'file_upload'
    }
    if not file_fields:
        return []
    form_values = (
        (
            await session.execute(
                select(FormValue).where(
                    FormValue.form_instance_id == form_instance_id,
                    FormValue.form_field_id.in_(file_fields.keys()),
                    FormValue.deleted_at.is_(None),
                    FormValue.file_attachment_id.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if not form_values:
        return []
    by_artifact = {
        fv.file_attachment_id: file_fields[fv.form_field_id]
        for fv in form_values
    }
    artifacts = (
        (
            await session.execute(
                select(Artifact).where(
                    Artifact.id.in_(by_artifact.keys()),
                    Artifact.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    manifest: list[dict[str, Any]] = []
    for artifact in artifacts:
        artifact.status = 'SUBMITTED'
        artifact.set_update_audit(user_id)
        meta = artifact.metadata_payload or {}
        manifest.append({
            'field_key': by_artifact[artifact.id],
            'artifact_id': str(artifact.id),
            'filename': meta.get('original_filename') or artifact.name,
            'size': artifact.file_size,
            'mime_type': artifact.mime_type,
            'checksum': artifact.checksum_sha256,
        })
    return manifest


async def _save_submitted_values(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
    values_dict: dict[str, Any],
    user_id: UUID,
) -> None:
    field_map = {f.field_key: f for f in fields}
    val_stmt = select(FormValue).where(
        FormValue.form_instance_id == form_instance_id,
        FormValue.deleted_at.is_(None),
    )
    existing_vals = {
        v.form_field_id: v for v in (await session.execute(val_stmt)).scalars()
    }

    for f_key, val in values_dict.items():
        if f_key not in field_map:
            continue
        field = field_map[f_key]
        if field.field_type == 'file_upload':
            continue
        fv = existing_vals.get(field.id)
        if fv is None:
            fv = FormValue(
                form_instance_id=form_instance_id,
                form_field_id=field.id,
            )
            fv.set_creation_audit(user_id)
            session.add(fv)
        else:
            fv.set_update_audit(user_id)

        set_value_on_field(fv, field.field_type, val)


async def submit_activity_form(
    session: AsyncSession,
    process_id: UUID,
    activity_key: str,
    values_dict: dict[str, Any],
    user_id: UUID,
) -> tuple[
    ActivityInstance, ActivityRun, Artifact | None, EvaluationRun | None
]:
    """Envia o formulário da execução atual da atividade.

    O handler do `activity_type` registra o envio e diz se as dependentes
    abrem agora. A submissão da proposta gera o Dossiê de Submissão e espera
    a pré-avaliação por IA; os demais formulários, como o plano estatístico,
    liberam as dependentes (Spec 042, research R13).
    """
    await ensure_process_mutable(session, process_id)
    (
        act,
        current_run,
        form_inst,
        template,
        fields,
    ) = await get_current_form_instance(
        session, process_id, activity_key, user_id, 'edit'
    )

    if form_inst.is_submitted:
        raise ConflictError('O formulário desta execução já foi submetido.')

    _validate_form_values(fields, values_dict)
    attachment_errors = await _required_attachment_errors(
        session, form_inst.id, fields
    )
    if attachment_errors:
        raise _form_values_error(attachment_errors)
    await _save_submitted_values(
        session, form_inst.id, fields, values_dict, user_id
    )
    attachments_manifest = await _mark_submitted_attachments(
        session, form_inst.id, fields, user_id
    )

    form_inst.is_submitted = True
    form_inst.submitted_at = utc_now()
    form_inst.set_update_audit(user_id)

    await complete_run(session, current_run, act, actor_id=user_id)

    p_stmt = select(ProcessInstance).where(ProcessInstance.id == process_id)
    process = (await session.execute(p_stmt)).scalar_one()

    handler = handler_for(act.activity_type)
    artifact, pending_run = await handler.on_submit(
        session,
        SubmittedForm(
            process=process,
            act=act,
            run=current_run,
            instance=form_inst,
            template=template,
            fields=fields,
            attachments=attachments_manifest,
        ),
        user_id,
    )
    if await handler.should_advance(session, current_run):
        await advance_from(
            session,
            process,
            act,
            actor_id=user_id,
            task_titles=handler.advance_task_titles,
        )
    process.set_update_audit(user_id)
    await session.flush()
    return act, current_run, artifact, pending_run
