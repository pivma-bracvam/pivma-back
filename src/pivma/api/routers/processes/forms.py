from http import HTTPStatus
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse

from pivma.api.deps import (
    CurrentUser,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.core.process_engine import (
    save_form_values_draft,
    submit_activity_form,
)
from pivma.core.schemas.processes import (
    ActivityCompletionResponse,
    AttachmentRemovedResponse,
    AttachmentUploadResponse,
    FormInstanceResponse,
    SaveFormValuesRequest,
    SubmitFormRequest,
)
from pivma.core.services.processes import forms
from pivma.core.services.submission.pre_evaluation import run_pre_evaluation
from pivma.infra.storage import (
    remove_file_best_effort,
)

router = APIRouter(prefix='/processes', tags=['Forms'])


@router.get(
    '/{id}/activities/{activity_key}/form',
    response_model=FormInstanceResponse,
    status_code=HTTPStatus.OK,
)
async def get_activity_form(
    id: UUID,
    activity_key: str,
    session: Session,
    current_user: CurrentUser,
    run_number: int | None = Query(default=None, ge=1),
):
    return await forms.form_response(
        session, current_user.id, id, activity_key, run_number
    )


@router.put(
    '/{id}/activities/{activity_key}/form',
    status_code=HTTPStatus.OK,
)
async def save_form_draft(
    id: UUID,
    activity_key: str,
    body: SaveFormValuesRequest,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    form_inst = await save_form_values_draft(
        session=session,
        process_id=id,
        activity_key=activity_key,
        values_dict=body.values,
        user_id=current_user.id,
    )
    await session.commit()

    return {
        'message': 'Rascunho salvo com sucesso.',
        'form_instance_id': form_inst.id,
    }


@router.post(
    '/{id}/activities/{activity_key}/form',
    response_model=ActivityCompletionResponse,
    status_code=HTTPStatus.OK,
)
async def submit_form(  # noqa: PLR0913, PLR0917
    id: UUID,
    activity_key: str,
    body: SubmitFormRequest,
    session: Session,
    current_user: CurrentUser,
    background_tasks: BackgroundTasks,
    _: TrustedOrigin,
):
    act, run, artifact, pre_eval_run = await submit_activity_form(
        session=session,
        process_id=id,
        activity_key=activity_key,
        values_dict=body.values,
        user_id=current_user.id,
    )
    await session.commit()

    pre_evaluation = None
    if pre_eval_run is not None:
        background_tasks.add_task(run_pre_evaluation, pre_eval_run.id)
        pre_evaluation = {
            'run_id': str(pre_eval_run.id),
            'status': pre_eval_run.status,
        }

    return ActivityCompletionResponse(
        activity_key=act.key,
        run_number=run.run_number,
        status=run.status,
        artifact_id=artifact.id if artifact else None,
        pre_evaluation=pre_evaluation,
    )


# ---------------------------------------------------------------------------
# Anexos de campo (Spec 016)
# ---------------------------------------------------------------------------


@router.post(
    '/{id}/activities/{activity_key}/form/fields/{field_key}/attachment',
    response_model=AttachmentUploadResponse,
    status_code=HTTPStatus.OK,
)
async def upload_field_attachment(  # noqa: PLR0913, PLR0917
    id: UUID,
    activity_key: str,
    field_key: str,
    file: UploadFile,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _: TrustedOrigin,
):
    (
        artifact,
        replaced_previous,
        previous_abspath,
    ) = await forms.upload_attachment(
        session,
        settings,
        current_user.id,
        id,
        activity_key,
        field_key,
        file,
        file.content_type,
    )
    await session.commit()
    await session.refresh(artifact)

    if previous_abspath is not None:
        remove_file_best_effort(previous_abspath)

    return AttachmentUploadResponse(
        field_key=field_key,
        attachment=forms.attachment_metadata(artifact),
        replaced_previous=replaced_previous,
    )


@router.delete(
    '/{id}/activities/{activity_key}/form/fields/{field_key}/attachment',
    response_model=AttachmentRemovedResponse,
    status_code=HTTPStatus.OK,
)
async def delete_field_attachment(  # noqa: PLR0913, PLR0917
    id: UUID,
    activity_key: str,
    field_key: str,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    _: TrustedOrigin,
):
    removed_abspath = await forms.remove_attachment(
        session, settings, current_user.id, id, activity_key, field_key
    )
    await session.commit()

    if removed_abspath is not None:
        remove_file_best_effort(removed_abspath)

    return AttachmentRemovedResponse(field_key=field_key, removed=True)


@router.get(
    '/{id}/activities/{activity_key}/form/fields/{field_key}/attachment',
    status_code=HTTPStatus.OK,
)
async def download_field_attachment(  # noqa: PLR0913, PLR0917
    id: UUID,
    activity_key: str,
    field_key: str,
    session: Session,
    current_user: CurrentUser,
    settings: SettingsDependency,
    run_number: int | None = Query(default=None, ge=1),
):
    artifact, abspath = await forms.attachment_for_download(
        session,
        settings,
        current_user.id,
        id,
        activity_key,
        field_key,
        run_number,
    )

    meta = artifact.metadata_payload or {}
    return FileResponse(
        path=abspath,
        media_type=artifact.mime_type or 'application/octet-stream',
        filename=meta.get('original_filename') or artifact.name,
        headers={'ETag': f'"{artifact.checksum_sha256 or ""}"'},
    )
