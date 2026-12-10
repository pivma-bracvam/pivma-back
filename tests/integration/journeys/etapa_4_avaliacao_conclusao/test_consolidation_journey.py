"""Jornada da Etapa 4: consolidação técnica (Spec 057, US1).

Fonte: issue #33 e as Clarifications de
`specs/057-consolidation-deliberation/spec.md`.

Personas:

- Carla, do Grupo Gestor. Quer comparar os pareceres do Comitê ad hoc,
  escrever a síntese aos poucos e enviá-la.
- Bruno, do BraCVAM. Lê a síntese enviada para deliberar.
- Helena e Paulo, especialistas do Comitê ad hoc.

Estado inicial: o da jornada da Spec 056 (`bancada_recebida`), com os
resultados confirmados e o parecer de Helena enviado.

Os desvios (cada erro, cada cargo negado e a concorrência) ficam em
`tests/api/routers/test_consolidation.py`, `test_conclusion_access.py` e
`test_conclusion_concurrency.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.adhoc_evaluation_factory import (
    save_opinion,
    submit_opinion,
)
from tests.factories.conclusion_factory import (
    error_code,
    read_panel,
    save_consolidation,
    submit_consolidation,
)
from tests.integration.journeys.etapa_4_avaliacao_conclusao.test_adhoc_evaluation_journey import (  # noqa: E501
    bancada_recebida,
    confirmar_resultados,
)
from tests.integration.journeys.sample_steps import my_tasks, ok

SINTESE = {
    'divergences': 'Helena aceita a variabilidade; Paulo, não.',
    'limitations': 'Só dois laboratórios.',
    'complementary_requests': None,
}


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _parecer(client, team, especialista, classificacao):
    authenticate(client, especialista)
    ok(save_opinion(client, team.process_id, classificacao))
    ok(submit_opinion(client, team.process_id))


@pytest.mark.asyncio
async def test_grupo_gestor_consolida_os_pareceres_divergentes(
    session, client, bracvam_user
):
    """Carla compara os pareceres, escreve e envia a síntese.

    Passos:

    1. Paulo envia o último parecer, e a avaliação encerra.
    2. Carla entra. Espera ver: a tarefa da consolidação pronta e o aviso
       de tarefa aberta.
    3. Abre o painel. Espera ver: os dois votos com o autor, a contagem por
       classificação e a divergência.
    4. Salva o rascunho e o relê. Espera ver: o texto salvo.
    5. Bruno entra. Espera ver: o painel sem o rascunho de Carla.
    6. Carla envia. Espera ver: a síntese enviada e a tarefa concluída.
    7. Bruno lê a síntese. Espera ver: o texto de Carla.
    8. Carla tenta mudar a síntese. Espera ver: a recusa, porque já enviou.
    """
    team = await bancada_recebida(session, client, bracvam_user)
    process_id = team.process_id
    confirmar_resultados(client, team)
    _parecer(client, team, team.helena, 'favorable')

    # 1. O último parecer encerra a avaliação.
    _parecer(client, team, team.paulo, 'unfavorable')

    # 2. Carla encontra a tarefa e o aviso.
    authenticate(client, team.manager)
    tarefa = my_tasks(client, process_id)['technical_consolidation']
    assert (tarefa['status'], tarefa['title']) == (
        'READY',
        'Consolidação Técnica',
    )
    avisos = [
        aviso['params']['activity_key']
        for aviso in ok(client.get('/alerts'))['data']
        if aviso['kind'] == 'task_opened'
    ]
    assert avisos.count('technical_consolidation') == 1

    # 3. O painel mostra os votos e a divergência.
    painel = ok(read_panel(client, process_id))
    assert painel['status'] == 'open'
    assert {
        (p['evaluator']['id'], p['classification']) for p in painel['opinions']
    } == {
        (str(team.helena.id), 'favorable'),
        (str(team.paulo.id), 'unfavorable'),
    }
    assert painel['votes'] == {
        'favorable': 1,
        'unfavorable': 1,
        'needs_adjustments': 0,
    }
    assert painel['divergent'] is True

    # 4. O rascunho fica salvo.
    ok(save_consolidation(client, process_id, **SINTESE))
    rascunho = ok(read_panel(client, process_id))['consolidation']
    assert rascunho['status'] == 'draft'
    assert {campo: rascunho[campo] for campo in SINTESE} == SINTESE

    # 5. Bruno não vê o rascunho.
    authenticate(client, bracvam_user)
    assert ok(read_panel(client, process_id))['consolidation'] is None

    # 6. Carla envia, e a tarefa conclui.
    authenticate(client, team.manager)
    enviada = ok(submit_consolidation(client, process_id))
    assert enviada['status'] == 'submitted'
    assert enviada['submitted_at'] is not None
    tarefas = my_tasks(client, process_id)
    assert tarefas['technical_consolidation']['status'] == 'COMPLETED'

    # 7. Bruno lê a síntese.
    authenticate(client, bracvam_user)
    lida = ok(read_panel(client, process_id))['consolidation']
    assert {campo: lida[campo] for campo in SINTESE} == SINTESE

    # 8. A síntese enviada não muda.
    authenticate(client, team.manager)
    recusa = save_consolidation(client, process_id, divergences='Outra.')
    assert recusa.status_code == HTTPStatus.CONFLICT
    assert error_code(recusa) == 'consolidation_submitted'
