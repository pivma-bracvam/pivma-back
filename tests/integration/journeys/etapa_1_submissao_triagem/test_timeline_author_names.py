"""Jornada: a triagem lê na linha do tempo o nome de quem fez cada evento
(Spec 053, US1).

O proponente cria e envia a submissão. O BraCVAM aprova a triagem e lê a
linha do tempo: vê o nome do proponente na criação do processo e o próprio
nome na decisão. O proponente lê a mesma linha do tempo e não descobre quem
decidiu, nem pelo identificador nem pela referência.
"""

from http import HTTPStatus

import pytest

from tests.factories.submission_factory import submission_values
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
    sign_up,
)


def _event(client, process_id, event_type):
    response = client.get(
        f'/processes/{process_id}/timeline', params={'per_page': 100}
    )
    assert response.status_code == HTTPStatus.OK, response.text
    [event] = [
        e for e in response.json()['data'] if e['event_type'] == event_type
    ]
    return response, event


@pytest.mark.asyncio
async def test_triagem_le_o_nome_dos_autores_e_o_proponente_nao_ve_o_triador(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'triador')

    # 1. O proponente cria o processo e envia a submissão.
    proponente = sign_up(client, 'proponente')
    log_in(client, 'proponente')
    response = client.post(
        '/processes',
        json={'template_key': 'pre_validated_method', 'title': 'Método'},
    )
    assert response.status_code == HTTPStatus.CREATED, response.text
    process_id = response.json()['id']
    response = client.post(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json={'values': submission_values('Ensaio RhCE')},
    )
    assert response.status_code == HTTPStatus.OK, response.text
    log_out(client)

    # 2. O triador aprova a triagem.
    log_in(client, 'triador')
    triador = client.get('/auth/me').json()['user']
    response = client.post(
        f'/processes/{process_id}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Proposta completa.'},
    )
    assert response.status_code == HTTPStatus.OK, response.text

    # 3. Na linha do tempo, ele vê o nome do proponente e o próprio.
    _, created = _event(client, process_id, 'PROCESS_CREATED')
    assert created['user'] == {
        'id': proponente['id'],
        'username': 'proponente',
        'full_name': 'Usuário proponente',
    }
    assert created['user_id'] == proponente['id']
    _, approved = _event(client, process_id, 'TRIAGE_APPROVED')
    assert approved['user']['id'] == triador['id']
    assert approved['user']['full_name'] == triador['full_name']
    log_out(client)

    # 4. O proponente lê a decisão sem saber quem decidiu.
    log_in(client, 'proponente')
    response, approved = _event(client, process_id, 'TRIAGE_APPROVED')
    assert approved['user'] is None
    assert approved['user_id'] is None
    assert triador['id'] not in response.text
    assert triador['username'] not in response.text
