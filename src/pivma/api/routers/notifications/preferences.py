"""Preferências de notificação da pessoa logada (Spec 058).

Contrato em
`specs/058-notification-preferences/contracts/notification-preferences-api.md`.
"""

from uuid import UUID

from fastapi import APIRouter
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.api.deps import (
    CurrentUser,
    Session,
    TrustedOrigin,
    not_authenticated,
)
from pivma.core.schemas.notifications import (
    NotificationCategory,
    NotificationPreferencesPublic,
    NotificationPreferencesUpdate,
)
from pivma.core.services.notifications import preferences as service

router = APIRouter(
    prefix='/notification-preferences', tags=['Notification preferences']
)


async def _public(
    session: AsyncSession, user_id: UUID
) -> NotificationPreferencesPublic:
    preferences = await service.get_preferences(session, user_id)
    return NotificationPreferencesPublic(
        categories=[
            NotificationCategory(
                key=category,
                enabled=enabled,
                mandatory=category in service.MANDATORY_CATEGORIES,
            )
            for category, enabled in preferences.items()
        ]
    )


@router.get('', response_model=NotificationPreferencesPublic)
async def read_notification_preferences(
    session: Session, current_user: CurrentUser
):
    return await _public(session, current_user.id)


@router.patch('', response_model=NotificationPreferencesPublic)
async def change_notification_preferences(
    data: NotificationPreferencesUpdate,
    session: Session,
    current_user: CurrentUser,
    _: TrustedOrigin,
):
    if not await service.change_preferences(
        session, current_user.id, data.model_dump(exclude_none=True)
    ):
        raise not_authenticated()
    await session.commit()
    return await _public(session, current_user.id)
