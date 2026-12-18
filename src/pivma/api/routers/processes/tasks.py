from http import HTTPStatus
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query

from pivma.api.deps import CurrentUser, Session
from pivma.core.schemas.processes import (
    TaskDetail,
    TaskListResponse,
    TaskStatus,
)
from pivma.core.services.processes import tasks

router = APIRouter(prefix='/tasks', tags=['Tasks'])


@router.get(
    '',
    response_model=TaskListResponse,
    status_code=HTTPStatus.OK,
)
async def list_tasks(  # noqa: PLR0913, PLR0917
    session: Session,
    current_user: CurrentUser,
    status: list[TaskStatus] = Query([]),
    activity_key: list[str] = Query([]),
    phase_order: int | None = Query(None, ge=1),
    role: str | None = None,
    process_id: UUID | None = None,
    actionable: bool = False,
    current_run: bool = True,
    overdue: bool = False,
    sort_by: Literal['due_date', 'created_at'] = 'due_date',
    sort_order: Literal['asc', 'desc'] = 'asc',
    include: list[Literal['facets', 'summary']] = Query([]),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
):
    return await tasks.list_tasks(
        session,
        current_user.id,
        status=status,
        activity_key=activity_key,
        phase_order=phase_order,
        role=role,
        process_id=process_id,
        actionable=actionable,
        current_run=current_run,
        overdue=overdue,
        sort_by=sort_by,
        sort_order=sort_order,
        include=include,
        page=page,
        per_page=per_page,
    )


@router.get(
    '/{id}',
    response_model=TaskDetail,
    status_code=HTTPStatus.OK,
)
async def get_task_detail(
    id: UUID,
    session: Session,
    current_user: CurrentUser,
):
    return await tasks.get_task_detail(session, current_user.id, id)
