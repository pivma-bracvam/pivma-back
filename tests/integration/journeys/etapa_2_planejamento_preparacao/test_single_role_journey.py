"""Jornada: cada pessoa ocupa no máximo um cargo por processo.

Spec 052, US1. Persona: o BraCVAM, que compõe a governança. Ele designa uma
pessoa como Patrocinadora de um processo e tenta designá-la também como
Estatística no mesmo processo. A API recusa, nomeia o cargo que ela já ocupa
e a lista de participantes continua com uma designação dela. Num segundo
processo, a mesma pessoa pode ser Estatística, e ao entrar ela vê um cargo em
cada processo. O Administrador também não consegue dar ao proponente um
segundo cargo no processo que ele criou.
"""

from http import HTTPStatus

import pytest

from tests.integration.journeys.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
    sign_up,
)
from tests.integration.journeys.sample_steps import ok


def _create_process(client, title):
    return ok(
        client.post(
            '/processes',
            json={'template_key': 'pre_validated_method', 'title': title},
        ),
        HTTPStatus.CREATED,
    )['id']


def _designate(client, process_id, user_id, role_key):
    return client.post(
        f'/processes/{process_id}/participants',
        json={'user_id': user_id, 'role_key': role_key},
    )


def _participant_roles(client, process_id, user_id):
    page = ok(
        client.get(
            f'/processes/{process_id}/participants',
            params={'per_page': 100},
        )
    )
    return [p['role_key'] for p in page['data'] if p['user']['id'] == user_id]


@pytest.mark.asyncio
async def test_bracvam_nao_consegue_dar_segundo_cargo_no_mesmo_processo(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'helena')
    pessoa_id = sign_up(client, 'paula')['id']
    proponente_id = sign_up(client, 'proponente')['id']
    log_in(client, 'proponente')
    first = _create_process(client, 'Método A')
    second = _create_process(client, 'Método B')
    log_out(client)

    # 1. O BraCVAM designa a pessoa como Patrocinadora e a vê na lista.
    log_in(client, 'helena')
    ok(_designate(client, first, pessoa_id, 'sponsor'), HTTPStatus.CREATED)
    assert _participant_roles(client, first, pessoa_id) == ['sponsor']

    # 2. Ele tenta designá-la como Estatística no mesmo processo.
    response = _designate(client, first, pessoa_id, 'statistician')
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()['detail'] == {
        'code': 'role_already_held',
        'message': 'O usuário já tem o cargo sponsor neste processo.',
    }

    # 3. A lista continua com uma designação dela.
    assert _participant_roles(client, first, pessoa_id) == ['sponsor']

    # 4. Num segundo processo, ela pode ser Estatística.
    ok(
        _designate(client, second, pessoa_id, 'statistician'),
        HTTPStatus.CREATED,
    )
    log_out(client)

    # 5. A pessoa entra e vê um cargo em cada processo.
    log_in(client, 'paula')
    scopes = ok(client.get('/auth/me'))['access']['scopes']
    roles = {scope['process_id']: scope['roles'] for scope in scopes}
    assert roles == {first: ['sponsor'], second: ['statistician']}
    log_out(client)

    # 6. O Administrador tenta dar ao proponente outro cargo no processo
    #    que ele criou.
    log_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    response = _designate(client, first, proponente_id, 'collaborator')
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()['detail']['code'] == 'role_already_held'
