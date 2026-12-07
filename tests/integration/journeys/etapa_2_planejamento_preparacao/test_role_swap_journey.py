"""Jornada: trocar o cargo de uma pessoa no processo (Spec 052, US4).

Persona: o BraCVAM, que designou uma pessoa como Colaboradora e decide que
ela será a Estatística. A designação direta no segundo cargo é recusada.
Ele revoga a de Colaboradora e a designa como Estatística. O histórico
mostra as duas designações. A pessoa entra e vê só o cargo novo entre os
vigentes, e o antigo entre os revogados.
"""

from http import HTTPStatus

import pytest

from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
    sign_up,
)
from tests.integration.journeys.sample_steps import ok


def _designate(client, process_id, user_id, role_key):
    return client.post(
        f'/processes/{process_id}/participants',
        json={'user_id': user_id, 'role_key': role_key},
    )


def _roles(client, user_id, *, active):
    page = ok(
        client.get(
            f'/users/{user_id}/process-roles', params={'active': active}
        )
    )
    return {
        item['process']['id']: [role['role_key'] for role in item['roles']]
        for item in page['data']
    }


@pytest.mark.asyncio
async def test_bracvam_troca_colaboradora_por_estatistica(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'helena')
    pessoa_id = sign_up(client, 'paula')['id']
    sign_up(client, 'proponente')
    log_in(client, 'proponente')
    process_id = ok(
        client.post(
            '/processes',
            json={'template_key': 'pre_validated_method', 'title': 'Método'},
        ),
        HTTPStatus.CREATED,
    )['id']
    log_out(client)

    # 1. O BraCVAM designa a pessoa como Colaboradora.
    log_in(client, 'helena')
    collaborator = ok(
        _designate(client, process_id, pessoa_id, 'collaborator'),
        HTTPStatus.CREATED,
    )

    # 2. A designação como Estatística é recusada.
    response = _designate(client, process_id, pessoa_id, 'statistician')
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()['detail']['code'] == 'role_already_held'

    # 3. Ele revoga a designação de Colaboradora e a designa Estatística.
    revoked = client.delete(
        f'/processes/{process_id}/participants/{collaborator["id"]}'
    )
    assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text
    statistician = ok(
        _designate(client, process_id, pessoa_id, 'statistician'),
        HTTPStatus.CREATED,
    )

    # 4. O histórico mostra as duas designações.
    history = ok(
        client.get(
            f'/processes/{process_id}/participants/history',
            params={'per_page': 100},
        )
    )
    assert {
        item['assignment']['id']
        for item in history['data']
        if item['assignment']['user']['id'] == pessoa_id
    } == {collaborator['id'], statistician['id']}
    log_out(client)

    # 5. A pessoa vê só o cargo novo entre os vigentes e o antigo entre os
    #    revogados.
    log_in(client, 'paula')
    assert _roles(client, pessoa_id, active=True) == {
        process_id: ['statistician']
    }
    assert _roles(client, pessoa_id, active=False) == {
        process_id: ['collaborator']
    }
