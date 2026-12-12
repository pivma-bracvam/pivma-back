"""Jornada da Etapa 3: destinação das amostras (Spec 055, US3).

Fonte: issue #31 e as decisões de 2026-12 em
`specs/055-bench-closure/spec.md` (Clarifications).

Personas:

- Thiago, analista do laboratório participante A. Os resultados foram
  enviados; falta prestar contas dos frascos: quanto recebeu, consumiu e
  destinou, e como. Ele tem o MTR da empresa de resíduos em PDF.
- A analista do laboratório B, dispensado pela gestão antes do ensaio.
- Ricardo, do Grupo de Seleção de Amostras, que confere o destino de cada
  frasco sem saber de qual substância se trata.

Estado inicial: o da jornada de resultados (`test_results_upload_journey`),
com Thiago já tendo confirmado os resultados do laboratório A. O
laboratório B não recebeu os frascos.

Os desvios (cada erro de envio e de MTR, cada cargo negado) ficam em
`tests/api/routers/test_sample_disposal_router.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.bench_closure_factory import disposal_payload
from tests.factories.sample_receipt_factory import PHASE_3_KEY
from tests.integration.journeys.etapa_3_execucao_validacao.test_results_upload_journey import (  # noqa: E501
    _bancada_pronta,  # noqa: PLC2701
    _codigos,  # noqa: PLC2701
    _enviar,  # noqa: PLC2701
    _planilha,  # noqa: PLC2701
    _sem_identidade,  # noqa: PLC2701
)
from tests.integration.journeys.sample_steps import ORIGIN, my_tasks, ok

PDF = b'%PDF-1.4 manifesto de transporte de residuos'
TITLE = 'Devolução ou Descarte das Amostras'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def _resultados_enviados(session, client, bracvam_user):
    """Estado inicial: Thiago confirmou os resultados do laboratório A."""
    team = await _bancada_pronta(session, client, bracvam_user)
    rows = [
        [code, '1', str(replica), '0,5']
        for code in _codigos(team, 0)
        for replica in (1, 2)
    ]
    authenticate(client, team.thiago)
    previa = ok(_enviar(client, team.process_id, _planilha(rows)))
    ok(
        client.post(
            f'/processes/{team.process_id}/results/draft/submit',
            json={'file_id': previa['file_id']},
            headers=ORIGIN,
        )
    )
    return team


@pytest.mark.asyncio
async def test_laboratorios_prestam_contas_dos_frascos(  # noqa: PLR0914, PLR0915
    session, client, bracvam_user
):
    """Thiago e o laboratório dispensado fecham a bancada; Ricardo confere.

    Passos:

    1. Thiago entra. Espera ver: a tarefa "Devolução ou Descarte das
       Amostras" pronta.
    2. Consulta o inventário. Espera ver: os frascos que recebeu, por código
       cego, e o texto do termo.
    3. Anexa o MTR em PDF. Espera ver: o arquivo no inventário.
    4. Envia com um frasco cuja soma não fecha. Espera ver: a recusa
       apontando o frasco.
    5. Corrige, aceita o termo e envia. Espera ver: o registro com os
       frascos, o MTR, o termo, quem aceitou e quando.
    6. Confere as tarefas; o Grupo Gestor entra. Espera ver: a destinação
       concluída e o aviso da conclusão para o Grupo Gestor.
    7. A gestão dispensa o laboratório B, que não recebeu os frascos. A
       analista de B entra. Espera ver: a tarefa de destinação pronta e o
       inventário vazio; envia com o termo aceito e conclui.
    8. Ricardo entra. Espera ver: o registro dos dois laboratórios, sem a
       identidade das substâncias.
    """
    team = await _resultados_enviados(session, client, bracvam_user)
    process_id = team.process_id
    base = f'/processes/{process_id}/sample-disposal'
    codigos = _codigos(team, 0)
    lab_a, lab_b = team.laboratories

    # 1. Thiago encontra a tarefa de destinação.
    authenticate(client, team.thiago)
    tarefa = my_tasks(client, process_id)['sample_disposal']
    assert tarefa['status'] == 'READY'
    assert tarefa['title'] == TITLE

    # 2. O inventário traz os frascos recebidos e o termo.
    inventario = ok(client.get(f'{base}/inventory'))
    assert [v['code'] for v in inventario['vials']] == codigos
    assert inventario['term']['text']
    _sem_identidade(inventario, team)

    # 3. Anexa o MTR.
    mtr = ok(
        client.put(
            f'{base}/mtr',
            files={'file': ('mtr.pdf', PDF, 'application/pdf')},
            headers=ORIGIN,
        )
    )
    assert ok(client.get(f'{base}/inventory'))['mtr']['id'] == mtr['id']

    # 4. Um frasco não fecha a soma.
    errado = disposal_payload(codigos)
    errado['items'][0]['consumed_quantity'] = '4.0'
    recusa = client.post(base, json=errado, headers=ORIGIN)
    assert recusa.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert recusa.json()['detail']['code'] == 'mass_balance_mismatch'
    assert recusa.json()['detail']['fields'][0]['field'] == 'items.0'

    # 5. Corrige e envia com o termo aceito.
    registro = ok(
        client.post(base, json=disposal_payload(codigos), headers=ORIGIN),
        HTTPStatus.CREATED,
    )
    assert [i['code'] for i in registro['items']] == codigos
    assert registro['mtr']['id'] == mtr['id']
    assert registro['term'] == inventario['term']
    assert registro['accepted_by']['id'] == str(team.thiago.id)
    assert registro['accepted_at']

    # 6. A destinação conclui e o Grupo Gestor é avisado.
    assert my_tasks(client, process_id)['sample_disposal']['status'] == (
        'COMPLETED'
    )
    authenticate(client, team.manager)
    avisos = {
        (a['params']['activity_name'], a['params']['laboratory_name'])
        for a in ok(client.get('/alerts'))['data']
        if a['kind'] == 'laboratory_run_completed'
    }
    assert (TITLE, lab_a.name) in avisos

    # 7. A gestão dispensa B; B fecha com o inventário vazio.
    ok(
        client.post(
            f'/processes/{process_id}/phases/{PHASE_3_KEY}/laboratory-waivers',
            json={
                'laboratory_id': str(lab_b.id),
                'reason': 'Equipamento parado.',
            },
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )
    authenticate(client, team.lab_users[1])
    assert my_tasks(client, process_id)['sample_disposal']['status'] == (
        'READY'
    )
    assert ok(client.get(f'{base}/inventory'))['vials'] == []
    ok(
        client.post(base, json=disposal_payload([]), headers=ORIGIN),
        HTTPStatus.CREATED,
    )

    # 8. Ricardo lê os registros dos dois laboratórios.
    authenticate(client, team.selector)
    lista = ok(client.get(base))['data']
    assert {d['laboratory']['id'] for d in lista} == {
        str(lab_a.id),
        str(lab_b.id),
    }
    detalhe = ok(client.get(f'{base}/{lab_a.id}'))
    assert [i['code'] for i in detalhe['items']] == codigos
    _sem_identidade([lista, detalhe], team)
