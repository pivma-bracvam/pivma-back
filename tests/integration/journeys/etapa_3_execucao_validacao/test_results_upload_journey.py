"""Jornada da Etapa 3: envio dos resultados da bancada (Spec 055, US1).

Fonte: issue #30 e as decisões de 2026-12 em
`specs/055-bench-closure/spec.md` (Clarifications).

Personas:

- Thiago, analista do laboratório participante A. Terminou o ensaio e tem a
  planilha da bancada aberta. Quer enviar os resultados no formato do
  template de coleta, corrigir o que estiver errado e confirmar. Não pode
  ver nada de outro laboratório nem a identidade das substâncias.
- Marina, Estatística do estudo. Quer ler os resultados de cada
  laboratório por código cego e baixar o arquivo original.

Estado inicial: ambiente com os templates padrão; um processo do template 1
percorrido pela API pública até a homologação da estrutura, com o template
de coleta vinculado pelo BraCVAM (uma coluna decimal obrigatória, mínimo de
duas réplicas), dois laboratórios e duas substâncias. Thiago registrou o
recebimento conforme de todos os frascos do laboratório A.

Os desvios (cada erro de arquivo, cada cargo negado, concorrência) ficam nos
testes focados de `tests/api/routers/test_results_upload_*`.
"""

import csv
import io
import json
from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.sample_factory import VALID_CAS, substance_payload
from tests.factories.sample_receipt_factory import receipt_payload
from tests.integration.journeys.sample_steps import (
    ORIGIN,
    approve_structure,
    complete_study_team,
    link_new_collection_template,
    my_tasks,
    ok,
    open_sample_definition,
    register_substance,
    study_team,
)

HEADER = ['codigo_amostra', 'experimento', 'replica', 'absorbancia']
COLUMN = {
    'key': 'absorbancia',
    'label': 'Absorbância',
    'type': 'decimal',
    'required': True,
}


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def _bancada_pronta(session, client, bracvam_user):
    """Estado inicial: estrutura homologada e recebimento de A concluído."""
    team = await study_team(session, lab_count=2)
    process_id = open_sample_definition(client, team, bracvam_user, link=False)
    authenticate(client, bracvam_user)
    link_new_collection_template(
        client, process_id, [COLUMN], min_replicates=2
    )
    complete_study_team(client, team, process_id, bracvam_user)
    authenticate(client, team.selector)
    team.substances = [
        register_substance(
            client,
            process_id,
            substance_payload(
                chemical_name=f'Substância secreta {index}',
                cas_number=VALID_CAS[index],
            ),
        )
        for index in range(2)
    ]
    ok(
        client.post(
            f'/processes/{process_id}/samples/complete', headers=ORIGIN
        )
    )
    approve_structure(client, process_id, bracvam_user)
    team.process_id = process_id
    team.thiago, team.marina = team.lab_users[0], team.statistician
    authenticate(client, team.thiago)
    for code in _codigos(team, 0):
        ok(
            client.post(
                f'/processes/{process_id}/sample-receipt/vials/{code}',
                json=receipt_payload(),
                headers=ORIGIN,
            ),
            HTTPStatus.CREATED,
        )
    return team


def _codigos(team, index):
    laboratory_id = str(team.laboratories[index].id)
    return sorted(
        code['code']
        for substance in team.substances
        for code in substance['blind_codes']
        if code['laboratory_id'] == laboratory_id
    )


def _planilha(rows) -> bytes:
    """CSV como o Excel em português salva: `;` e vírgula decimal."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=';')
    writer.writerow(HEADER)
    writer.writerows(rows)
    return buffer.getvalue().encode('utf-8-sig')


def _enviar(client, process_id, content):
    return client.put(
        f'/processes/{process_id}/results/draft',
        files={'file': ('bancada.csv', content, 'text/csv')},
        headers=ORIGIN,
    )


def _sem_identidade(blob, team):
    text = json.dumps(blob, ensure_ascii=False)
    for substance in team.substances:
        assert substance['chemical_name'] not in text
        assert substance['cas_number'] not in text


@pytest.mark.asyncio
async def test_laboratorio_envia_resultados_e_estatistica_consulta(  # noqa: PLR0914, PLR0915
    session, client, bracvam_user
):
    """Thiago envia a planilha da bancada e Marina lê os resultados.

    Passos:

    1. Thiago entra depois de concluir o recebimento. Espera ver: a tarefa
       "Envio dos Resultados Obtidos" pronta.
    2. Consulta as colunas do template e baixa o arquivo-modelo em CSV.
       Espera ver: as colunas reservadas, a absorbância obrigatória, o
       mínimo de duas réplicas e o cabeçalho no arquivo.
    3. Envia a planilha com `;` e vírgula decimal, faltando uma réplica.
       Espera ver: na prévia, o aviso de réplicas abaixo do mínimo.
    4. Corrige e envia de novo. Espera ver: nenhum erro e as linhas lidas,
       com a absorbância normalizada.
    5. Confirma. Espera ver: o resumo do envio, com a quantidade de linhas.
    6. Confere as tarefas. Espera ver: o envio concluído e a tarefa
       "Devolução ou Descarte das Amostras" pronta.
    7. O Grupo Gestor entra. Espera ver: o aviso de que o laboratório A
       concluiu o envio dos resultados.
    8. Marina entra. Espera ver: o envio do laboratório A na lista, as
       linhas por código cego e o arquivo original para baixar.
    9. O analista do laboratório B entra. Espera ver: nada dos resultados
       de A.
    """
    team = await _bancada_pronta(session, client, bracvam_user)
    process_id = team.process_id
    base = f'/processes/{process_id}/results'
    codigos = _codigos(team, 0)
    completo = [
        [code, '1', str(replica), f'0,{replica}5']
        for code in codigos
        for replica in (1, 2)
    ]

    # 1. Thiago encontra a tarefa de envio.
    authenticate(client, team.thiago)
    tarefa = my_tasks(client, process_id)['results_upload']
    assert tarefa['status'] == 'READY'
    assert tarefa['title'] == 'Envio dos Resultados Obtidos'

    # 2. Colunas do template e arquivo-modelo.
    template = ok(client.get(f'{base}/template'))
    assert template['reserved_columns'] == HEADER[:3]
    assert [c['key'] for c in template['columns']] == ['absorbancia']
    assert template['columns'][0]['required'] is True
    assert template['min_replicates'] == 2  # noqa: PLR2004
    modelo = client.get(f'{base}/template/file', params={'format': 'csv'})
    assert modelo.status_code == HTTPStatus.OK
    assert modelo.content == _planilha([])

    # 3. Falta uma réplica: a prévia avisa.
    previa = ok(_enviar(client, process_id, _planilha(completo[:-1])))
    assert [e['code'] for e in previa['errors']] == ['below_min_replicates']
    assert codigos[-1] in previa['errors'][0]['message']

    # 4. Corrige e envia de novo.
    previa = ok(_enviar(client, process_id, _planilha(completo)))
    assert (previa['error_count'], previa['row_count']) == (0, len(completo))
    linhas = ok(
        client.get(f'{base}/draft/rows', params={'file_id': previa['file_id']})
    )['data']
    assert [linha['values']['codigo_amostra'] for linha in linhas] == [
        row[0] for row in completo
    ]
    assert linhas[0]['values']['absorbancia'] == '0.15'

    # 5. Confirma e vê o resumo.
    resumo = ok(
        client.post(
            f'{base}/draft/submit',
            json={'file_id': previa['file_id']},
            headers=ORIGIN,
        )
    )
    assert resumo['row_count'] == len(completo)
    assert resumo['laboratory']['id'] == str(team.laboratories[0].id)
    _sem_identidade(resumo, team)

    # 6. O envio conclui e a destinação abre.
    tarefas = my_tasks(client, process_id)
    assert tarefas['results_upload']['status'] == 'COMPLETED'
    destino = tarefas['sample_disposal']
    assert destino['status'] == 'READY'
    assert destino['title'] == 'Devolução ou Descarte das Amostras'

    # 7. O Grupo Gestor recebe o aviso da conclusão.
    authenticate(client, team.manager)
    avisos = {
        (a['params']['activity_name'], a['params']['laboratory_name'])
        for a in ok(client.get('/alerts'))['data']
        if a['kind'] == 'laboratory_run_completed'
    }
    assert (
        'Envio dos Resultados Obtidos',
        team.laboratories[0].name,
    ) in avisos

    # 8. Marina lê os resultados de A por código cego.
    authenticate(client, team.marina)
    lista = ok(client.get(base))['data']
    assert [s['laboratory']['id'] for s in lista] == [
        str(team.laboratories[0].id)
    ]
    lab_a = team.laboratories[0].id
    lidas = ok(client.get(f'{base}/{lab_a}/rows'))['data']
    assert {linha['values']['codigo_amostra'] for linha in lidas} == set(
        codigos
    )
    arquivo = client.get(f'{base}/{lab_a}/file')
    assert arquivo.status_code == HTTPStatus.OK
    assert arquivo.content == _planilha(completo)
    _sem_identidade([lista, lidas], team)

    # 9. O laboratório B não vê os resultados de A.
    authenticate(client, team.lab_users[1])
    negado = client.get(f'{base}/{lab_a}')
    assert negado.status_code == HTTPStatus.NOT_FOUND
    assert str(lab_a) not in negado.text
