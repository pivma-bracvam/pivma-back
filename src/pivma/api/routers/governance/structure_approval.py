"""Homologação da estrutura do estudo (Spec 042).

Admin e BraCVAM veem o painel; só o BraCVAM decide. As regras de acesso
vivem em ``governance.structure_approval``.
"""

from uuid import UUID

from fastapi import APIRouter

from pivma.api.deps import CurrentUser, Session, TrustedOrigin
from pivma.core.schemas.governance import (
    StructureApprovalPanel,
    StructureDecisionRequest,
    StructureDecisionResponse,
)
from pivma.core.services.governance import structure_approval as svc

router = APIRouter(prefix='/processes', tags=['Structure Approval'])


@router.get('/{id}/structure-approval', response_model=StructureApprovalPanel)
async def get_structure_approval(
    id: UUID, session: Session, current_user: CurrentUser
):
    return await svc.get_panel(session, id, current_user.id)


@router.post(
    '/{id}/structure-approval/decision',
    response_model=StructureDecisionResponse,
)
async def decide_structure_approval(
    id: UUID,
    body: StructureDecisionRequest,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    rejected = (
        [point.model_dump() for point in body.rejected_points]
        if body.rejected_points is not None
        else None
    )
    result = await svc.execute_structure_decision(
        session,
        id,
        current_user.id,
        body.outcome,
        body.justification,
        rejected,
    )
    await session.commit()
    return result
