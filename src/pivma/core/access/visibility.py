"""Quem vê o quê: cláusulas de visibilidade de processo e atividade."""

from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from pivma.core.access.authorization import (
    PROPONENT_ROLE_KEY,
    active_participant_process_scope,
    global_cargos,
    has_platform_wide_access,
    matrix_grant_clause,
    process_cargos_scope,
)
from pivma.core.errors import NotFoundError
from pivma.infra.db.models import Assignment, ProcessInstance


async def process_visibility_clause(
    session: AsyncSession, user_id: UUID
) -> ColumnElement | None:
    """Quem vê o cabeçalho de um processo (Spec 018; Spec 030, FR-015).

    `None` significa "sem restrição" — Admin e BraCVAM, que têm concessão de
    ver em toda atividade. Os demais veem os processos em que têm atribuição
    ativa, em qualquer cargo; o conteúdo de cada atividade segue as
    concessões (`require_activity_access`), não esta cláusula.
    """
    if await has_platform_wide_access(session, user_id):
        return None
    return ProcessInstance.id.in_(active_participant_process_scope(user_id))


def proponent_process_clause(user_id: UUID) -> ColumnElement:
    """Processos em que o usuário tem o cargo de proponente ativo."""
    return role_process_clause(user_id, PROPONENT_ROLE_KEY)


def role_process_clause(user_id: UUID, role_key: str) -> ColumnElement:
    """Processos em que o usuário tem o cargo `role_key` efetivo."""
    return exists(
        process_cargos_scope(user_id).where(
            Assignment.process_instance_id == ProcessInstance.id,
            Assignment.role_key == role_key,
        )
    )


async def activity_view_clause(
    session: AsyncSession, user_id: UUID
) -> ColumnElement[bool]:
    """Filtro SQL das atividades que o usuário vê (Spec 051, FR-011).

    Algum cargo do usuário, global ou designado no processo da atividade,
    tem o nível ver na matriz de acesso. O escopo de laboratório fica em
    `laboratory_run_visibility_clause`.
    """
    cargos = await global_cargos(session, user_id)
    return matrix_grant_clause(user_id, cargos, 'view')


async def visible_process(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ProcessInstance:
    stmt = select(ProcessInstance).where(
        ProcessInstance.id == process_id,
        ProcessInstance.deleted_at.is_(None),
    )
    visibility = await process_visibility_clause(session, user_id)
    if visibility is not None:
        stmt = stmt.where(visibility)
    process = await session.scalar(stmt)
    if process is None:
        raise NotFoundError('Processo não encontrado.')
    return process
