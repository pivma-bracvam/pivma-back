import logging
from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    Session,
    TrustedOrigin,
)
from pivma.api.errors import api_error, http_error
from pivma.core.access.authorization import (
    COLLECTION_TEMPLATES_MANAGE,
    has_permission,
)
from pivma.core.listing import build_pagination
from pivma.core.schemas.common import (
    CollectionTemplateRef,
    NoFilters,
    ParticipantRole,
    ProcessLifecycle,
    SortApplied,
    Verdict,
)
from pivma.core.schemas.processes import (
    CreateProcessRequest,
    PatchSubmissionRequest,
    ProcessCollectionTemplatePublic,
    ProcessCollectionTemplateUpdate,
    ProcessInstanceDetail,
    ProcessLifecycleResponse,
    ProcessListFilters,
    ProcessListResponse,
    ProcessProgress,
    ProcessSubmissionResponse,
    ReplaceSubmissionRequest,
    SubmissionState,
    TimelineListResponse,
)
from pivma.core.services.catalog.collection_templates import link_to_process
from pivma.core.services.processes import processes
from pivma.core.services.processes.processes import (
    archive_process,
    delete_process,
    instantiate_process,
)
from pivma.core.services.submission.submission import update_process_submission

logger = logging.getLogger(__name__)
router = APIRouter(prefix='/processes', tags=['Processes'])


@router.post(
    '',
    response_model=ProcessInstanceDetail,
    status_code=HTTPStatus.CREATED,
)
async def create_process(
    body: CreateProcessRequest,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    latest_version = await processes.version_for_creation(
        session,
        current_user.id,
        body.template_key,
        body.collection_template_id,
    )

    try:
        process = await instantiate_process(
            session=session,
            template_version=latest_version,
            title=body.title,
            creator_user_id=current_user.id,
            collection_template_id=body.collection_template_id,
        )
        await session.commit()
    except Exception as e:
        # O detalhe vai para o log, nunca para a resposta (Spec 034, R4).
        logger.exception('process instantiation failed')
        raise api_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            'internal_error',
            'Não foi possível criar o processo.',
        ) from e

    return await processes.created_detail(
        session, process, latest_version, current_user.id
    )


@router.get(
    '',
    response_model=ProcessListResponse,
    status_code=HTTPStatus.OK,
)
async def list_processes(  # noqa: PLR0913, PLR0917
    session: Session,
    current_user: CurrentUser,
    status: ProcessLifecycle | None = None,
    mine: bool = False,
    role: ParticipantRole | None = None,
    submission_state: SubmissionState | None = None,
    verdict: Verdict | None = None,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    detail_items, total = await processes.list_processes(
        session,
        current_user.id,
        status,
        mine,
        role,
        submission_state,
        verdict,
        page,
        per_page,
    )

    return ProcessListResponse(
        data=detail_items,
        pagination=build_pagination(page, per_page, total),
        filters_applied=ProcessListFilters(
            status=status,
            mine=mine,
            role=role,
            submission_state=submission_state,
            verdict=verdict,
        ),
        sort=SortApplied(by='created_at', order='desc'),
    )


@router.get(
    '/{id}',
    response_model=ProcessInstanceDetail,
    status_code=HTTPStatus.OK,
)
async def get_process(id: UUID, session: Session, current_user: CurrentUser):
    return await processes.process_detail(session, current_user.id, id)


@router.get(
    '/{id}/progress',
    response_model=ProcessProgress,
    status_code=HTTPStatus.OK,
)
async def get_process_progress(
    id: UUID, session: Session, current_user: CurrentUser
):
    """Andamento do processo, filtrado pelos cargos do usuário (Spec 048)."""
    return await processes.process_progress(session, current_user.id, id)


@router.delete(
    '/{id}',
    status_code=HTTPStatus.NO_CONTENT,
)
async def delete_process_endpoint(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    await delete_process(session, id, current_user.id)
    await session.commit()


@router.patch(
    '/{id}/archive',
    response_model=ProcessLifecycleResponse,
    response_model_exclude_none=True,
    status_code=HTTPStatus.OK,
)
async def archive_process_endpoint(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    result = await archive_process(session, id, current_user.id)
    await session.commit()
    return result


@router.put(
    '/{id}',
    response_model=ProcessSubmissionResponse,
    status_code=HTTPStatus.OK,
)
async def replace_process_submission(
    id: UUID,
    body: ReplaceSubmissionRequest,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    result = await update_process_submission(
        session,
        id,
        current_user.id,
        mode='PUT',
        title=body.title,
        values_dict=body.values,
    )
    await session.commit()
    return result


@router.patch(
    '/{id}',
    response_model=ProcessSubmissionResponse,
    status_code=HTTPStatus.OK,
)
async def patch_process_submission(
    id: UUID,
    body: PatchSubmissionRequest,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    result = await update_process_submission(
        session,
        id,
        current_user.id,
        mode='PATCH',
        title=body.title,
        values_dict=body.values,
    )
    await session.commit()
    return result


@router.put(
    '/{id}/collection-template',
    response_model=ProcessCollectionTemplatePublic,
    status_code=HTTPStatus.OK,
)
async def link_process_collection_template(
    id: UUID,
    body: ProcessCollectionTemplateUpdate,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    """Vincula ou troca o template de coleta antes da Etapa 3 (Spec 055)."""
    # A permissão vem antes de qualquer consulta, para não revelar quais
    # processos e templates existem (Spec 041, research R10).
    if not await has_permission(
        session, current_user.id, COLLECTION_TEMPLATES_MANAGE
    ):
        raise http_error(
            HTTPStatus.FORBIDDEN,
            'Sem permissão para vincular um template de coleta.',
        )
    template, previous = await link_to_process(
        session, id, body.collection_template_id, current_user.id
    )
    await session.commit()
    return ProcessCollectionTemplatePublic(
        process_id=id,
        collection_template=CollectionTemplateRef(
            id=template.id, name=template.name
        ),
        previous_collection_template=(
            CollectionTemplateRef(id=previous.id, name=previous.name)
            if previous is not None
            else None
        ),
    )


@router.get(
    '/{id}/timeline',
    response_model=TimelineListResponse,
    status_code=HTTPStatus.OK,
)
async def get_process_timeline(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    data, total = await processes.timeline(
        session, current_user.id, id, page, per_page
    )

    return TimelineListResponse(
        data=data,
        pagination=build_pagination(page, per_page, total),
        filters_applied=NoFilters(),
        sort=SortApplied(by='occurred_at', order='asc'),
    )
