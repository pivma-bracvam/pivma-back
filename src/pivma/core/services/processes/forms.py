"""Formulário de atividade e anexos de campo (Spec 016, Spec 049).

Leitura do formulário com valores, anexos e pareceres visíveis, e o envio,
a remoção e o download de anexo. Sem commit: o router grava e só então
apaga do disco o arquivo substituído ou removido.
"""

from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import has_process_review_access
from pivma.core.errors import ConflictError, NotFoundError, ValidationError
from pivma.core.process_engine import (
    AccessLevel,
    ensure_process_mutable,
    get_current_form_instance,
    is_artifact_referenced_by_submitted_form,
    submission_run_reviews,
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
from pivma.infra.db.models import (
    ActivityRun,
    Artifact,
    AuditEvent,
    FormField,
    FormValue,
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
