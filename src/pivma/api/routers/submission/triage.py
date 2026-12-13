from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends

from pivma.api.deps import Session, TrustedOrigin, require_permission
from pivma.core.access.authorization import TRIAGE_REVIEW
from pivma.core.schemas.submission import (
    SaveFieldReviewsRequest,
    TriageDecisionRequest,
    TriageDecisionResponse,
)
from pivma.core.services.submission.triage import (
    execute_triage_decision,
    save_field_reviews,
)
from pivma.infra.db.models import User

router = APIRouter(prefix='/processes', tags=['Triage'])

TriageUser = Annotated[User, Depends(require_permission(TRIAGE_REVIEW))]


@router.post(
    '/{id}/triage/reviews',
    status_code=HTTPStatus.OK,
)
async def submit_field_reviews(
    id: UUID,
    body: SaveFieldReviewsRequest,
    session: Session,
    current_user: TriageUser,
    _origin: TrustedOrigin,
):
    reviews_dicts = [r.model_dump() for r in body.reviews]
    await save_field_reviews(
        session=session,
        process_id=id,
        reviews_list=reviews_dicts,
        user_id=current_user.id,
    )
    await session.commit()

    return {'message': 'Avaliações de campo registradas com sucesso.'}


@router.post(
    '/{id}/triage/decision',
    response_model=TriageDecisionResponse,
    status_code=HTTPStatus.OK,
)
async def submit_triage_decision(
    id: UUID,
    body: TriageDecisionRequest,
    session: Session,
    current_user: TriageUser,
    _origin: TrustedOrigin,
):
    decision, new_status, next_run = await execute_triage_decision(
        session=session,
        process_id=id,
        outcome=body.outcome,
        justification=body.justification,
        user_id=current_user.id,
    )
    await session.commit()

    return TriageDecisionResponse(
        process_id=id,
        process_status=new_status,
        decision_id=decision.id,
        outcome=decision.outcome,
        return_review_run=next_run,
    )
