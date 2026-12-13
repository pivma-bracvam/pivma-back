"""Preferências de notificação sob concorrência (Spec 058, research R5).

Os dados são confirmados fora da transação do teste, para que as requisições
concorram de verdade, e todas as tabelas são esvaziadas ao final.
"""

import asyncio
from datetime import datetime
from http import HTTPStatus
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.app import app
from pivma.core.services.notifications import alerts as alert_service
from pivma.core.services.notifications.preferences import change_preferences
from pivma.infra.db.models import NotificationPreference, User
from pivma.infra.db.session import get_session
from tests.api.routers.test_adhoc_evaluation_concurrency import (
    _until_waiting,  # noqa: PLC2701
)
from tests.api.routers.test_sample_receipt_concurrency import (
    _headers,  # noqa: PLC2701
    _session_factory,  # noqa: PLC2701
    _truncate,  # noqa: PLC2701
)
from tests.factories.alert_factory import make_process, make_user
from tests.factories.notification_preference_factory import turn_off

SECONDS = 5


@pytest.fixture
def race(engine):
    """Cliente sobre dados confirmados; esvazia as tabelas ao final."""
    app.dependency_overrides[get_session] = _session_factory(engine)
    try:
        with TestClient(app, base_url='https://testserver') as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        asyncio.run(_truncate(engine))


@pytest.fixture
def people(engine, race):
    del race

    async def create():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return SimpleNamespace(
                user=await make_user(session),
                colleague=await make_user(session),
                process=await make_process(session),
            )

    return asyncio.run(create())


def _turn_off_tasks(client, user):
    return client.patch(
        '/notification-preferences',
        json={'tasks': False},
        headers=_headers(user.id),
    )


async def _add_alerts(session, people):
    return await alert_service.add_alerts(
        session,
        kind=alert_service.TASK_OPENED,
        user_ids=[people.user.id, people.colleague.id],
        process_id=people.process.id,
        target_type=alert_service.TARGET_PROCESS,
        params={},
        actor_id=None,
    )


def test_two_changes_at_once_leave_one_active_choice(engine, race, people):
    """As duas chegam com a conta travada e esperam a vez."""

    async def run():
        async with AsyncSession(engine) as session:
            await session.execute(
                select(User.id)
                .where(User.id == people.user.id)
                .with_for_update()
            )
            requests = [
                asyncio.create_task(
                    asyncio.to_thread(_turn_off_tasks, race, people.user)
                )
                for _ in range(2)
            ]
            await _until_waiting(engine, 2)
            await session.commit()
        responses = await asyncio.gather(*requests)
        async with AsyncSession(engine) as session:
            rows = await session.scalars(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == people.user.id
                )
            )
            return responses, rows.all()

    responses, active = asyncio.run(run())

    assert [r.status_code for r in responses] == [HTTPStatus.OK] * 2
    assert [row.enabled for row in active] == [False]


def test_change_does_not_wait_for_an_alert_being_created(engine, race, people):
    async def run():
        async with AsyncSession(engine) as session:
            await _add_alerts(session, people)
            await session.flush()
            return await asyncio.wait_for(
                asyncio.to_thread(_turn_off_tasks, race, people.user), SECONDS
            )

    assert asyncio.run(run()).status_code == HTTPStatus.OK


def test_alert_uses_the_choice_confirmed_so_far(engine, people):
    """A pessoa religa a categoria, sem confirmar: vale a desligada."""

    async def run():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await turn_off(session, people.user, 'tasks')
        async with AsyncSession(engine) as changing:
            await changing.execute(
                select(User.id)
                .where(User.id == people.user.id)
                .with_for_update(key_share=True)
            )
            preference = await changing.scalar(
                select(NotificationPreference).where(
                    NotificationPreference.user_id == people.user.id
                )
            )
            preference.enabled = True
            await changing.flush()
            async with AsyncSession(engine) as session:
                alerts = await asyncio.wait_for(
                    _add_alerts(session, people), SECONDS
                )
                await asyncio.wait_for(session.flush(), SECONDS)
                return [alert.user_id for alert in alerts]

    assert asyncio.run(run()) == [people.colleague.id]


def test_account_deactivated_while_waiting_changes_nothing(
    engine, race, people
):
    async def run():
        async with AsyncSession(engine) as session:
            user = await session.get_one(
                User, people.user.id, with_for_update=True
            )
            request = asyncio.create_task(
                asyncio.to_thread(_turn_off_tasks, race, people.user)
            )
            await _until_waiting(engine, 1)
            user.deleted_at = datetime(2026, 12, 11)
            await session.commit()
        response = await request
        async with AsyncSession(engine) as session:
            rows = await session.scalars(select(NotificationPreference))
            return response, rows.all()

    response, rows = asyncio.run(run())

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert rows == []


def test_history_keeps_the_order_of_the_changes(engine, race, people):
    """A mudança que começou antes grava depois: a escolha anterior não pode
    terminar antes de ter começado."""

    async def run():
        async with AsyncSession(engine) as late:
            # Abre a transação, cujo horário de início fica sendo este.
            await late.execute(select(1))
            first = await asyncio.to_thread(_turn_off_tasks, race, people.user)
            assert first.status_code == HTTPStatus.OK, first.text
            await change_preferences(late, people.user.id, {'tasks': True})
            await late.commit()
        async with AsyncSession(engine) as session:
            rows = await session.scalars(
                select(NotificationPreference).execution_options(
                    skip_soft_delete_filter=True
                )
            )
            return {row.enabled: row for row in rows}

    rows = asyncio.run(run())
    past, active = rows[False], rows[True]

    assert past.created_at <= past.updated_at
    # A troca é atômica: uma escolha termina quando a outra começa.
    assert past.created_at <= past.deleted_at == active.created_at
