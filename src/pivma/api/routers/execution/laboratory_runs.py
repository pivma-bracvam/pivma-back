"""Dispensa e reabertura de execuções por laboratório (Spec 036).

Só o gestor do processo (`group_manager` efetivo, Admin, BraCVAM) usa estas
rotas; quem não vê o processo recebe 404.
"""

from http import HTTPStatus
from uuid import UUID

from fastapi import APIRouter

from pivma.api.deps import CurrentUser, Session, TrustedOrigin
from pivma.core.schemas.execution import (
    LaboratoryRunReopened,
    LaboratoryRunReopenRequest,
    LaboratoryWaiverCreate,
    LaboratoryWaiverPublic,
)
from pivma.core.services.execution.laboratory_runs import (
    reopen_laboratory_run,
    reopened_public,
    require_process_manager,
    waive_laboratory,
    waiver_public,
)

router = APIRouter(prefix='/processes', tags=['Laboratory Runs'])


@router.post(
    '/{id}/phases/{phase_key}/laboratory-waivers',
    response_model=LaboratoryWaiverPublic,
    status_code=HTTPStatus.CREATED,
)
async def create_laboratory_waiver(  # noqa: PLR0913, PLR0917
    id: UUID,
    phase_key: str,
    body: LaboratoryWaiverCreate,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    await require_process_manager(session, current_user.id, id)
    waiver, waived_keys = await waive_laboratory(
        session,
        id,
        phase_key,
        body.laboratory_id,
        body.reason,
        current_user.id,
    )
    await session.commit()
    return await waiver_public(
        session, id, waiver, waived_keys, current_user.id
    )


@router.post(
    '/{id}/activities/{activity_key}/laboratories/{laboratory_id}/reopen',
    response_model=LaboratoryRunReopened,
    status_code=HTTPStatus.CREATED,
)
async def reopen_laboratory_execution(  # noqa: PLR0913, PLR0917
    id: UUID,
    activity_key: str,
    laboratory_id: UUID,
    body: LaboratoryRunReopenRequest,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    await require_process_manager(session, current_user.id, id)
    run, reblocked = await reopen_laboratory_run(
        session,
        id,
        activity_key,
        laboratory_id,
        body.reason,
        current_user.id,
    )
    await session.commit()
    return await reopened_public(
        session, activity_key, laboratory_id, run, reblocked
    )
