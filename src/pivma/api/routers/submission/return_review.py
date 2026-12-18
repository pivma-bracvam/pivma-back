"""Revisão do retorno ao proponente (Spec 030, US4)."""

from uuid import UUID

from fastapi import APIRouter

from pivma.api.deps import CurrentUser, Session, TrustedOrigin
from pivma.core.schemas.submission import (
    ReturnReviewDecisionRequest,
    ReturnReviewDecisionResponse,
    ReturnReviewResponse,
)
from pivma.core.services.submission import return_review as svc

router = APIRouter(prefix='/processes', tags=['Return Review'])


@router.get('/{id}/return-review', response_model=ReturnReviewResponse)
async def get_return_review(
    id: UUID, session: Session, current_user: CurrentUser
):
    return await svc.get_open_return_review(session, id, current_user.id)


@router.post(
    '/{id}/return-review', response_model=ReturnReviewDecisionResponse
)
async def decide_return_review(
    id: UUID,
    body: ReturnReviewDecisionRequest,
    session: Session,
    current_user: CurrentUser,
    _origin: TrustedOrigin,
):
    result = await svc.decide_return_review(
        session, id, current_user.id, body.choice, body.justification
    )
    await session.commit()
    return result
