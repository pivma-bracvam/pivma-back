"""Preferências de notificação da própria pessoa (Spec 058).

Contrato em `specs/058-notification-preferences/contracts/`.
"""

from http import HTTPStatus

import pytest
import pytest_asyncio
from sqlalchemy import select

from pivma.core.database.models import NotificationPreference
from tests.factories.adhoc_evaluation_factory import administrator
from tests.factories.alert_factory import make_alert, make_process
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.notification_preference_factory import turn_off

URL = '/notification-preferences'
ALL_ON = {
    'categories': [
        {'key': 'tasks', 'enabled': True, 'mandatory': False},
        {'key': 'progress', 'enabled': True, 'mandatory': False},
        {'key': 'assignments', 'enabled': True, 'mandatory': True},
        {'key': 'bench', 'enabled': True, 'mandatory': False},
    ]
}


def _with_off(*keys):
    return {
        'categories': [
            {**item, 'enabled': item['key'] not in keys}
            for item in ALL_ON['categories']
        ]
    }


def _change(client, **changes):
    return client.patch(URL, json=changes, headers=ORIGIN)


async def _rows(session, user):
    """Todas as linhas da pessoa. A sessão esconde as excluídas, que são o
    histórico."""
    rows = await session.scalars(
        select(NotificationPreference)
        .where(NotificationPreference.user_id == user.id)
        .execution_options(
            skip_soft_delete_filter=True, populate_existing=True
        )
    )
    return rows.all()


@pytest_asyncio.fixture
async def logged(client, user):
    authenticate(client, user)
    return user


# --- Mudar (US1) ---


@pytest.mark.usefixtures('logged')
def test_turning_off_one_category_keeps_the_others(client):
    response = _change(client, tasks=False)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == _with_off('tasks')


@pytest.mark.usefixtures('logged')
def test_changes_two_categories_at_once(client):
    response = _change(client, progress=False, bench=False)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == _with_off('progress', 'bench')


@pytest.mark.parametrize('body', [{}, {'tasks': None}], ids=['empty', 'null'])
@pytest.mark.asyncio
async def test_omitted_category_keeps_the_choice(
    client, session, logged, body
):
    await turn_off(session, logged, 'tasks')

    response = _change(client, **body)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == _with_off('tasks')


@pytest.mark.parametrize(
    'body',
    [{'invented': False}, {'tasks': 'false'}, {'tasks': 0}],
    ids=['unknown', 'text', 'number'],
)
@pytest.mark.usefixtures('logged')
def test_invalid_body_is_422(client, body):
    response = _change(client, **body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()['detail']['code'] == 'validation_error'


@pytest.mark.parametrize('refused', ['invented', 'assignments'])
@pytest.mark.asyncio
async def test_refused_field_keeps_the_valid_category(
    client, session, logged, refused
):
    response = _change(client, tasks=False, **{refused: False})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert await _rows(session, logged) == []


def test_change_requires_session(client):
    response = _change(client, tasks=False)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json()['detail']['code'] == 'not_authenticated'


@pytest.mark.asyncio
async def test_change_by_cookie_requires_trusted_origin(
    client, session, logged
):
    response = client.patch(
        URL, json={'tasks': False}, headers={'Origin': 'https://evil.test'}
    )

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()['detail']['code'] == 'invalid_origin'
    assert await _rows(session, logged) == []


@pytest.mark.asyncio
async def test_turning_off_keeps_the_inbox(client, session, logged):
    alert = await make_alert(session, logged, await make_process(session))

    assert _change(client, tasks=False).status_code == HTTPStatus.OK

    inbox = client.get('/alerts').json()
    assert [item['id'] for item in inbox['data']] == [str(alert.id)]
    assert inbox['unread_count'] == 1


@pytest.mark.asyncio
async def test_each_change_keeps_the_previous_choice(client, session, logged):
    """FR-010. Consulta o banco: nenhuma rota mostra o histórico."""
    for enabled in (False, True, False):
        response = _change(client, tasks=enabled)
        assert response.status_code == HTTPStatus.OK, response.text

    rows = await _rows(session, logged)
    assert {row.created_by for row in rows} == {logged.id}
    assert all(row.created_at for row in rows)
    past = [row for row in rows if row.deleted_at is not None]
    assert sorted(row.enabled for row in past) == [False, True]
    assert {row.deleted_by for row in past} == {logged.id}
    [active] = [row for row in rows if row.deleted_at is None]
    assert active.enabled is False


@pytest.mark.parametrize('enabled', [True, False], ids=['default', 'off'])
@pytest.mark.asyncio
async def test_repeating_the_choice_records_nothing(
    client, session, logged, enabled
):
    if not enabled:
        await turn_off(session, logged, 'tasks')
    before = [row.id for row in await _rows(session, logged)]

    assert _change(client, tasks=enabled).status_code == HTTPStatus.OK

    assert [row.id for row in await _rows(session, logged)] == before


# --- Obrigatórios (US2) ---


@pytest.mark.parametrize('enabled', [True, False])
@pytest.mark.usefixtures('logged')
def test_assignments_cannot_be_changed(client, enabled):
    response = _change(client, assignments=enabled)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()['detail']['code'] == 'validation_error'


# --- Consultar (US3) ---


@pytest.mark.usefixtures('logged')
def test_new_account_has_every_category_on(client):
    response = client.get(URL)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == ALL_ON


@pytest.mark.usefixtures('logged')
def test_turning_back_on_shows_as_on(client):
    for enabled in (False, True):
        response = _change(client, tasks=enabled)
        assert response.status_code == HTTPStatus.OK, response.text

    assert client.get(URL).json() == ALL_ON


def test_read_requires_session(client):
    response = client.get(URL)

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.json()['detail']['code'] == 'not_authenticated'


@pytest.mark.asyncio
async def test_administrator_cannot_change_another_person(
    client, session, user
):
    authenticate(client, await administrator(session))

    response = _change(client, tasks=False, user_id=str(user.id))

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert await _rows(session, user) == []


@pytest.mark.asyncio
async def test_administrator_reads_only_the_own_preferences(
    client, session, user
):
    await turn_off(session, user, 'tasks')
    authenticate(client, await administrator(session))

    response = client.get(URL, params={'user_id': str(user.id)})

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == ALL_ON
