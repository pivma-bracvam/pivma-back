"""Preferências de notificação gravadas direto no banco (Spec 058)."""

from sqlalchemy import select

from pivma.core.services.notifications import alerts as alert_service
from pivma.infra.db.models import NotificationPreference, User

OPTIONAL_CATEGORIES = ('tasks', 'progress', 'bench')


async def turn_off(session, user: User, *categories: str) -> None:
    """Desliga as categorias; sem nenhuma, desliga as três."""
    for category in categories or OPTIONAL_CATEGORIES:
        preference = NotificationPreference(
            user_id=user.id, category=category, enabled=False
        )
        preference.set_creation_audit(user.id)
        session.add(preference)
    await session.commit()


def switch_between_channels(  # noqa: PLR0913
    monkeypatch, function: str, user: User, category: str, *, enabled, kind
) -> None:
    """Troca a escolha da pessoa entre o alert e o e-mail do acontecimento.

    Simula outra transação que confirma a troca logo depois que `function`,
    de `alert_service`, gera o alert `kind`.
    """
    original = getattr(alert_service, function)

    async def switching(session, *args, **kwargs):
        alerts = await original(session, *args, **kwargs)
        if kwargs.get('kind', alert_service.TASK_OPENED) == kind:
            preference = await session.scalar(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == user.id,
                    NotificationPreference.category == category,
                )
            )
            if preference is None:
                preference = NotificationPreference(
                    user_id=user.id, category=category, enabled=enabled
                )
                session.add(preference)
            preference.enabled = enabled
            await session.flush()
        return alerts

    monkeypatch.setattr(alert_service, function, switching)
