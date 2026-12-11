"""Preferências de notificação por categoria (Spec 058).

Este módulo não importa `alert_service`, que o usa para filtrar os
destinatários (research R3).
"""

from typing import NamedTuple
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    DateTime,
    Select,
    and_,
    cast,
    func,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.database.models import NotificationPreference, User

TASKS = 'tasks'
PROGRESS = 'progress'
ASSIGNMENTS = 'assignments'
BENCH = 'bench'

# Na ordem do contrato de `GET /notification-preferences`.
CATEGORIES = (TASKS, PROGRESS, ASSIGNMENTS, BENCH)
MANDATORY_CATEGORIES = frozenset({ASSIGNMENTS})


def wants_category(category: str) -> ColumnElement[bool]:
    """Cláusula sobre `User`: a pessoa não desligou a categoria (R1)."""
    return (
        ~select(NotificationPreference.id)
        .where(
            NotificationPreference.user_id == User.id,
            NotificationPreference.category == category,
            NotificationPreference.enabled.is_(False),
            NotificationPreference.deleted_at.is_(None),
        )
        .exists()
    )


class EmailRecipients(NamedTuple):
    """Quem recebe o e-mail de um acontecimento que também gera alert."""

    emails: list[str]
    # Passe a `add_alerts`: repete, no alert, a escolha usada em `emails`.
    wants: ColumnElement[bool]


async def email_recipients(
    session: AsyncSession, category: str, candidates: Select
) -> EmailRecipients:
    """Os `candidates` (`User.id`, `User.email`) que querem a categoria.

    Leia antes de gerar o alert. Com uma leitura só, uma troca confirmada
    entre o alert e o e-mail não separa os canais (R1).
    """
    rows = (
        await session.execute(
            candidates.add_columns(wants_category(category).label('wants'))
        )
    ).all()
    willing = [row for row in rows if row.wants]
    return EmailRecipients(
        emails=[row.email for row in willing],
        wants=or_(
            User.id.in_([row.id for row in willing]),
            # Quem recebe só o alert.
            and_(
                User.id.not_in([row.id for row in rows]),
                wants_category(category),
            ),
        ),
    )


async def _active(
    session: AsyncSession, user_id: UUID
) -> dict[str, NotificationPreference]:
    rows = await session.scalars(
        select(NotificationPreference).where(
            NotificationPreference.user_id == user_id,
            NotificationPreference.deleted_at.is_(None),
        )
    )
    return {row.category: row for row in rows}


async def get_preferences(
    session: AsyncSession, user_id: UUID
) -> dict[str, bool]:
    """As quatro categorias, ligadas quando a pessoa nunca escolheu."""
    active = await _active(session, user_id)
    return {
        category: active[category].enabled if category in active else True
        for category in CATEGORIES
    }


async def change_preferences(
    session: AsyncSession, user_id: UUID, changes: dict[str, bool]
) -> bool:
    """Grava as escolhas que mudaram; a anterior vira histórico. Comita.

    `False`, sem gravar, se a conta foi desativada enquanto esperava.
    """
    # Duas mudanças simultâneas da pessoa esperam uma à outra, sem travar a
    # criação de alerts para ela (R5).
    account = await session.scalar(
        select(User.id)
        .where(User.id == user_id, User.deleted_at.is_(None))
        .with_for_update(key_share=True)
    )
    if account is None:
        return False
    # O `now()` da auditoria é o início da transação, anterior à espera: com
    # ele, uma escolha poderia terminar antes de ter começado (R5).
    # Lido uma vez: a escolha anterior termina quando a nova começa.
    clock = await session.scalar(
        select(cast(func.clock_timestamp(), DateTime))
    )
    active = await _active(session, user_id)
    for category, enabled in changes.items():
        current = active.get(category)
        if enabled == (current is None or current.enabled):
            continue
        if current is not None:
            current.set_deletion_audit(user_id)
            current.deleted_at = clock
            current.updated_at = clock
            # A linha nova só entra depois que a antiga sai do índice único.
            await session.flush()
        preference = NotificationPreference(
            user_id=user_id, category=category, enabled=enabled
        )
        preference.set_creation_audit(user_id)
        preference.created_at = clock
        session.add(preference)
    await session.commit()
    return True
