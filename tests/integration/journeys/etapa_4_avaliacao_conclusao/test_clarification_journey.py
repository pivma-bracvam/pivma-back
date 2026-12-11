"""Jornada da Etapa 4: pedido de esclarecimento (Spec 057, US2).

Fonte: issue #33 e as Clarifications de
`specs/057-consolidation-deliberation/spec.md`.

Personas:

- Carla, do Grupo Gestor. Tem uma dúvida sobre os dados de um laboratório.
- Lia, analista do primeiro laboratório. Responde.
- Raul, analista do segundo laboratório. Não pode saber do pedido.

Estado inicial: a avaliação do Comitê ad hoc encerrada.

Os desvios ficam em `tests/api/routers/test_clarifications.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.conclusion_factory import (
    answer_clarification,
    list_clarifications,
    request_clarification,
)
from tests.integration.journeys.etapa_4_avaliacao_conclusao.test_deliberation_journey import (  # noqa: E501
    avaliacao_encerrada,
)
from tests.integration.journeys.sample_steps import ok


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _avisos(client):
    return [
        aviso['kind']
        for aviso in ok(client.get('/alerts'))['data']
        if aviso['kind'].startswith('clarification')
    ]


@pytest.mark.asyncio
async def test_grupo_gestor_pede_e_o_laboratorio_esclarece(
    session, client, bracvam_user
):
    """Carla pergunta a Lia, que responde.

    Passos:

    1. Carla pede o esclarecimento a Lia.
    2. Lia entra. Espera ver: o aviso e o pedido com a pergunta.
    3. Responde. Espera ver: o pedido respondido.
    4. Carla entra. Espera ver: o aviso e a resposta de Lia.
    5. Raul entra. Espera ver: nenhum aviso e nenhum pedido.
    """
    team = await avaliacao_encerrada(session, client, bracvam_user)
    process_id = team.process_id
    lia, raul = team.lab_users

    # 1. Carla pergunta.
    authenticate(client, team.manager)
    pedido = request_clarification(client, process_id, lia, 'Qual lote?')
    ok(pedido, HTTPStatus.CREATED)

    # 2. Lia vê o aviso e a pergunta.
    authenticate(client, lia)
    assert _avisos(client) == ['clarification_requested']
    [recebido] = ok(list_clarifications(client, process_id))['data']
    assert (recebido['status'], recebido['message']) == ('open', 'Qual lote?')

    # 3. Lia responde.
    resposta = ok(
        answer_clarification(client, process_id, recebido['id'], 'Lote 42.')
    )
    assert resposta['status'] == 'answered'

    # 4. Carla lê a resposta.
    authenticate(client, team.manager)
    assert _avisos(client) == ['clarification_answered']
    [respondido] = ok(list_clarifications(client, process_id))['data']
    assert respondido['answer'] == 'Lote 42.'
    assert respondido['recipient']['id'] == str(lia.id)

    # 5. Raul não fica sabendo.
    authenticate(client, raul)
    assert _avisos(client) == []
    assert ok(list_clarifications(client, process_id))['data'] == []
