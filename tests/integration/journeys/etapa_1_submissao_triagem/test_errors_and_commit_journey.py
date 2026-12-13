"""Jornada: o proponente erra, corrige e envia; quem não participa não vê
(Spec 059, US4).

Estado inicial: ambiente novo, com os templates padrão carregados.

Passos:

1. O proponente se cadastra, entra e cria um processo do template 1.
2. Envia a proposta sem o título do método. Recebe 422 `validation_error`,
   com uma mensagem que nomeia o campo, e a tarefa continua aberta.
3. Salva um rascunho com um campo que o formulário não tem. Recebe 422
   `invalid_form_values`, com o campo em `fields`.
4. Envia a proposta completa. A submissão é concluída.
5. Outra pessoa se cadastra e tenta abrir o processo. Recebe 404
   `not_found`.

Cada erro sai no corpo `{"detail": {"code", "message"}}`. Os desvios por
classe de erro ficam em `tests/api/routers/test_error_contract.py`.
"""

from http import HTTPStatus

import pytest

from tests.factories.submission_factory import submission_values
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    process_tasks,
    sign_up,
)
from tests.integration.journeys.sample_steps import ok


def _error(response, status):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {'detail'}
    assert body['detail']['message']
    return body['detail']


@pytest.mark.asyncio
async def test_proponente_corrige_a_proposta_e_quem_nao_participa_nao_ve(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)

    # 1. O proponente cria o processo.
    sign_up(client, 'proponente')
    log_in(client, 'proponente')
    process_id = ok(
        client.post(
            '/processes',
            json={
                'template_key': 'pre_validated_method',
                'title': 'Ensaio de irritação ocular',
            },
        ),
        HTTPStatus.CREATED,
    )['id']
    form_url = f'/processes/{process_id}/activities/proposal_submission/form'

    # 2. A proposta sem título do método é recusada e a tarefa segue aberta.
    incomplete = submission_values()
    del incomplete['method_title']
    detail = _error(
        client.post(form_url, json={'values': incomplete}),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )
    assert detail['code'] == 'validation_error'
    assert 'method_title' in detail['message']
    task = process_tasks(client, process_id)['proposal_submission']
    assert task['status'] == 'READY'

    # 3. O rascunho com campo desconhecido aponta o campo.
    detail = _error(
        client.put(
            form_url,
            json={'values': {**submission_values(), 'campo_extra': 'x'}},
        ),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )
    assert detail['code'] == 'invalid_form_values'
    assert [item['field'] for item in detail['fields']] == [
        'values.campo_extra'
    ]

    # 4. A proposta completa é aceita.
    submitted = ok(client.post(form_url, json={'values': submission_values()}))
    assert submitted['status'] == 'COMPLETED'
    log_out(client)

    # 5. Quem não participa do processo não o encontra.
    sign_up(client, 'curioso')
    log_in(client, 'curioso')
    detail = _error(
        client.get(f'/processes/{process_id}'), HTTPStatus.NOT_FOUND
    )
    assert detail['code'] == 'not_found'
