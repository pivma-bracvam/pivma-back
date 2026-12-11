"""Jornada da Etapa 4: deliberação final (Spec 057, US3).

Fonte: issue #34, RF027, RF060 e RF061.

Personas:

- Bruno, do BraCVAM. Quer registrar o resultado do estudo e encerrá-lo.
- Lia, analista do primeiro laboratório. Quer saber o resultado do estudo
  de que participou.
- Carla (Grupo Gestor), Helena e Paulo (Comitê ad hoc) e os laboratórios,
  que deixam o processo pronto para Bruno.

Estado inicial: pareceres enviados, síntese de Carla enviada e amostras
destinadas pelos dois laboratórios (`estudo_pronto`).

Os desvios ficam em `tests/api/routers/test_deliberation.py`,
`test_conclusion_access.py` e `test_conclusion_concurrency.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.adhoc_evaluation_factory import (
    save_opinion,
    submit_opinion,
)
from tests.factories.bench_closure_factory import disposal_payload
from tests.factories.conclusion_factory import (
    DELIBERATION,
    REPORT,
    deliberate,
    read_deliberation,
    read_report,
    save_consolidation,
    submit_consolidation,
)
from tests.integration.journeys.etapa_3_execucao_validacao.test_results_upload_journey import (  # noqa: E501
    _codigos,  # noqa: PLC2701
)
from tests.integration.journeys.etapa_4_avaliacao_conclusao.test_adhoc_evaluation_journey import (  # noqa: E501
    bancada_recebida,
    confirmar_resultados,
)
from tests.integration.journeys.sample_steps import ORIGIN, my_tasks, ok


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def avaliacao_encerrada(session, client, bracvam_user):
    """Resultados confirmados e os pareceres de Helena e Paulo enviados."""
    team = await bancada_recebida(session, client, bracvam_user)
    confirmar_resultados(client, team)
    for especialista in (team.helena, team.paulo):
        authenticate(client, especialista)
        ok(save_opinion(client, team.process_id))
        ok(submit_opinion(client, team.process_id))
    return team


async def estudo_pronto(session, client, bracvam_user):
    """Síntese de Carla enviada e amostras destinadas: falta deliberar."""
    team = await avaliacao_encerrada(session, client, bracvam_user)
    preparar_deliberacao(client, team)
    return team


def preparar_deliberacao(client, team):
    """A síntese e a destinação das amostras, que abrem a deliberação."""
    authenticate(client, team.manager)
    ok(save_consolidation(client, team.process_id))
    ok(submit_consolidation(client, team.process_id))
    for index, analista in enumerate(team.lab_users):
        authenticate(client, analista)
        ok(
            client.post(
                f'/processes/{team.process_id}/sample-disposal',
                json=disposal_payload(_codigos(team, index)),
                headers=ORIGIN,
            ),
            HTTPStatus.CREATED,
        )


def _avisos(client):
    return [
        aviso['params']
        for aviso in ok(client.get('/alerts'))['data']
        if aviso['kind'] == 'final_deliberation_recorded'
    ]


@pytest.mark.asyncio
async def test_bracvam_delibera_e_os_participantes_leem_o_resultado(
    session, client, bracvam_user
):
    """Bruno registra o resultado, e Lia o lê.

    Passos:

    1. Bruno entra. Espera ver: a tarefa da deliberação pronta.
    2. Envia sem o relatório. Espera ver: a recusa.
    3. Envia com o relatório. Espera ver: o resultado registrado e a tarefa
       concluída.
    4. Abre a lista de processos. Espera ver: o processo encerrado, com o
       resultado, e as fases concluídas no andamento.
    5. Abre os avisos. Espera ver: nenhum, porque foi ele quem deliberou.
    6. Lia entra. Espera ver: o aviso com o resultado.
    7. Abre a deliberação. Espera ver: o resultado, sem quem deliberou.
    8. Baixa o relatório. Espera ver: o PDF que Bruno enviou.
    """
    team = await estudo_pronto(session, client, bracvam_user)
    process_id = team.process_id

    # 1. A tarefa espera Bruno.
    authenticate(client, bracvam_user)
    tarefa = my_tasks(client, process_id)['final_deliberation']
    assert tarefa['status'] == 'READY'

    # 2. Sem o relatório, não passa.
    recusa = deliberate(client, process_id, report=None)
    assert recusa.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    # 3. Com o relatório, o resultado fica registrado.
    registro = ok(
        deliberate(client, process_id, verdict='validated_with_restrictions'),
        HTTPStatus.CREATED,
    )
    assert registro['status'] == 'closed'
    tarefas = my_tasks(client, process_id)
    assert tarefas['final_deliberation']['status'] == 'COMPLETED'

    # 4. O processo encerrou.
    [processo] = [
        item
        for item in ok(client.get('/processes'))['data']
        if item['id'] == process_id
    ]
    assert (processo['status'], processo['verdict']) == (
        'CLOSED',
        'validated_with_restrictions',
    )
    andamento = ok(client.get(f'/processes/{process_id}/progress'))
    assert {fase['status'] for fase in andamento['phases']} == {'COMPLETED'}

    # 5. Quem deliberou não é avisado.
    assert _avisos(client) == []

    # 6. Lia é avisada.
    authenticate(client, team.lab_users[0])
    [aviso] = _avisos(client)
    assert aviso['verdict'] == 'validated_with_restrictions'

    # 7. Lia lê o resultado.
    lida = ok(read_deliberation(client, process_id))['deliberation']
    assert lida['verdict'] == 'validated_with_restrictions'
    assert lida['justification'] == DELIBERATION['justification']
    assert lida['decided_by'] is None

    # 8. E baixa o relatório.
    relatorio = read_report(client, process_id)
    assert relatorio.status_code == HTTPStatus.OK
    assert relatorio.content == REPORT
