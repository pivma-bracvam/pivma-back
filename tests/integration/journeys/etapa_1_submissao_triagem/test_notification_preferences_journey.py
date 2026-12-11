"""Jornada: a triadora desliga os avisos de tarefa (Spec 058, US1).

Personas:

- Tereza, do BraCVAM. Recebe avisos demais e quer se guiar só pela lista de
  tarefas.
- Célia, colega dela. Não mexe em nada.
- Pedro, o proponente. Envia duas propostas.

Parte de um deploy novo e usa só a API pública. Sem avaliação por IA
associada, a proposta enviada vai direto para a triagem.

Passos:

1. Tereza desliga os avisos de tarefa.
2. Pedro envia a primeira proposta.
3. Célia entra. Espera ver: o aviso e a tarefa.
4. Tereza entra. Espera ver: a tarefa e nenhum aviso.
5. Tereza religa os avisos. Espera ver: a caixa ainda vazia, sem o aviso
   que perdeu.
6. Pedro envia a segunda proposta.
7. Tereza entra. Espera ver: só o aviso da segunda proposta.
"""

from http import HTTPStatus

import pytest

from tests.factories.submission_factory import submission_values
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
    process_tasks,
    sign_up,
)
from tests.integration.journeys.sample_steps import ok


def _enter(client, username):
    if client.cookies:
        log_out(client)
    log_in(client, username)


def _switch_tasks(client, enabled):
    ok(client.patch('/notification-preferences', json={'tasks': enabled}))


def _send_proposal(client, title):
    process = ok(
        client.post(
            '/processes',
            json={'template_key': 'pre_validated_method', 'title': title},
        ),
        HTTPStatus.CREATED,
    )
    ok(
        client.post(
            f'/processes/{process["id"]}/activities/proposal_submission/form',
            json={'values': submission_values()},
        )
    )
    return process['id']


def _alerted_processes(client):
    return [
        alert['target']['process_id']
        for alert in ok(client.get('/alerts'))['data']
    ]


@pytest.mark.asyncio
async def test_triadora_desliga_os_avisos_e_segue_vendo_as_tarefas(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'tereza')
    make_bracvam(client, 'celia')
    sign_up(client, 'pedro')

    # 1. Tereza desliga os avisos de tarefa.
    _enter(client, 'tereza')
    _switch_tasks(client, enabled=False)

    # 2. Pedro envia a primeira proposta.
    _enter(client, 'pedro')
    first = _send_proposal(client, 'Ensaio A')

    # 3. Célia vê o aviso e a tarefa.
    _enter(client, 'celia')
    assert _alerted_processes(client) == [first]
    assert 'triage_evaluation' in process_tasks(client, first)

    # 4. Tereza vê só a tarefa.
    _enter(client, 'tereza')
    assert _alerted_processes(client) == []
    assert 'triage_evaluation' in process_tasks(client, first)

    # 5. Ela religa, e o aviso perdido não aparece.
    _switch_tasks(client, enabled=True)
    assert _alerted_processes(client) == []

    # 6. Pedro envia a segunda proposta.
    _enter(client, 'pedro')
    second = _send_proposal(client, 'Ensaio B')

    # 7. Tereza recebe o aviso da segunda.
    _enter(client, 'tereza')
    assert _alerted_processes(client) == [second]
