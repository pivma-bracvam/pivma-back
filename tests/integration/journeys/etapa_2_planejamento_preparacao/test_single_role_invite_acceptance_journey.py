"""Jornada: quem já aceitou um cargo não aceita outro convite (Spec 052, US3).

Persona: o BraCVAM, que convida uma pessoa ainda sem conta para dois cargos
do mesmo processo, Patrocinadora e Colaboradora. Ela cria a conta, aceita o
primeiro convite e, ao tentar o segundo, recebe a recusa que nomeia o cargo
que já ocupa. O BraCVAM vê o segundo convite pendente e a atribuição de
Colaborador aberta. Ele revoga o convite, e a atribuição continua aberta,
porque não fecha com o cargo vazio.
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
from tests.integration.journeys.sample_steps import ok


def _invite(client, invites, role_key):
    return ok(
        client.post(
            invites, json={'email': 'paula@example.com', 'role_key': role_key}
        ),
        HTTPStatus.CREATED,
    )


def _collaborator_task(client, process_id):
    [task] = ok(
        client.get(
            '/tasks',
            params={
                'process_id': process_id,
                'activity_key': 'assign_collaborator',
            },
        )
    )['data']
    return task


@pytest.mark.asyncio
async def test_convidada_aceita_um_cargo_e_o_segundo_convite_fica_pendente(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'helena')
    sign_up(client, 'proponente')
    log_in(client, 'proponente')
    process_id = ok(
        client.post(
            '/processes',
            json={'template_key': 'pre_validated_method', 'title': 'Método'},
        ),
        HTTPStatus.CREATED,
    )['id']
    ok(
        client.post(
            f'/processes/{process_id}/activities/proposal_submission/form',
            json={'values': submission_values('Ensaio RhCE')},
        )
    )
    log_out(client)
    log_in(client, 'helena')
    ok(
        client.post(
            f'/processes/{process_id}/triage/decision',
            json={'outcome': 'APPROVED', 'justification': 'Completa.'},
        )
    )

    # 1. O BraCVAM convida o e-mail, ainda sem conta, para os dois cargos.
    invites = f'/processes/{process_id}/participants/invites'
    sponsor = _invite(client, invites, 'sponsor')
    collaborator = _invite(client, invites, 'collaborator')
    assert {sponsor['status'], collaborator['status']} == {'pending'}
    log_out(client)

    # 2. A pessoa cria a conta com esse e-mail e aceita o primeiro convite.
    sign_up(client, 'paula')
    log_in(client, 'paula')
    ok(client.post(f'/invites/{sponsor["token"]}/accept'))

    # 3. O segundo aceite é recusado com o cargo que ela já ocupa.
    response = client.post(f'/invites/{collaborator["token"]}/accept')
    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert response.json()['detail'] == {
        'code': 'role_already_held',
        'message': 'O usuário já tem o cargo sponsor neste processo.',
    }
    log_out(client)

    # 4. O BraCVAM vê o segundo convite pendente e a atribuição aberta.
    log_in(client, 'helena')
    status = {i['id']: i['status'] for i in ok(client.get(invites))['data']}
    assert status == {sponsor['id']: 'accepted', collaborator['id']: 'pending'}
    assert _collaborator_task(client, process_id)['status'] == 'READY'

    # 5. Ele revoga o convite; sem Colaborador, a atribuição segue aberta.
    ok(client.post(f'{invites}/{collaborator["id"]}/revoke'))
    assert _collaborator_task(client, process_id)['status'] == 'READY'
