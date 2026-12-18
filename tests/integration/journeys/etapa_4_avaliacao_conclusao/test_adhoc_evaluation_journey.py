"""Jornada da Etapa 4: avaliação independente do Comitê ad hoc (Spec 056).

Fonte: issue #32 e as decisões de 2026-12 em
`specs/056-adhoc-evaluation/spec.md` (Clarifications).

Personas:

- Helena, especialista do Comitê ad hoc. Recebe a tarefa quando todos os
  laboratórios concluem o envio dos resultados. Quer ler os dados e as
  métricas sem saber de qual laboratório nem de qual substância se trata,
  escrever o parecer aos poucos e enviá-lo com o PDF assinado.
- Paulo, o outro especialista. Avalia em paralelo e não pode ver nada do
  parecer de Helena antes do encerramento.

Estado inicial: ambiente com os templates padrão; um processo do template 1
percorrido pela API pública até a homologação da estrutura, com o template
de coleta vinculado pelo BraCVAM (uma coluna decimal obrigatória, mínimo de
duas réplicas), dois laboratórios, duas substâncias e os dois especialistas
designados pelo BraCVAM. Os dois laboratórios registraram o recebimento
conforme de todos os frascos.

Os desvios (cada erro, cada cargo negado, o cegamento de cada rota e a
concorrência) ficam nos testes focados de `tests/api/routers/test_adhoc_*`.
"""

import json
from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.sample_factory import VALID_CAS, substance_payload
from tests.factories.sample_receipt_factory import receipt_payload
from tests.integration.journeys.etapa_3_execucao_validacao.test_results_upload_journey import (  # noqa: E501
    COLUMN,
    _codigos,  # noqa: PLC2701
    _enviar,  # noqa: PLC2701
    _planilha,  # noqa: PLC2701
)
from tests.integration.journeys.sample_steps import (
    ORIGIN,
    _user,  # noqa: PLC2701
    approve_structure,
    complete_study_team,
    designate,
    link_new_collection_template,
    my_tasks,
    ok,
    open_sample_definition,
    register_substance,
    study_team,
)

TITLE = 'Avaliação Independente do Comitê ad hoc'
PDF = b'%PDF-1.4 parecer assinado'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def bancada_recebida(session, client, bracvam_user):
    """Estado inicial: estrutura homologada, dois especialistas e os
    frascos recebidos pelos dois laboratórios."""
    team = await study_team(session, lab_count=2)
    process_id = open_sample_definition(client, team, bracvam_user, link=False)
    authenticate(client, bracvam_user)
    link_new_collection_template(
        client, process_id, [COLUMN], min_replicates=2
    )
    complete_study_team(client, team, process_id, bracvam_user)
    team.helena, team.paulo = team.adhoc, await _user(session)
    authenticate(client, bracvam_user)
    designate(client, process_id, team.paulo, 'adhoc_evaluator')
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
    for index, analyst in enumerate(team.lab_users):
        authenticate(client, analyst)
        for code in _codigos(team, index):
            ok(
                client.post(
                    f'/processes/{process_id}/sample-receipt/vials/{code}',
                    json=receipt_payload(),
                    headers=ORIGIN,
                ),
                HTTPStatus.CREATED,
            )
    return team


def confirmar_resultados(client, team):
    """Cada laboratório envia e confirma a planilha; devolve, por
    laboratório, o resumo do envio e as linhas enviadas."""
    enviados = []
    for index, analyst in enumerate(team.lab_users):
        authenticate(client, analyst)
        rows = [
            [code, '1', str(replica), f'0,{index}{replica}']
            for code in _codigos(team, index)
            for replica in (1, 2)
        ]
        previa = ok(_enviar(client, team.process_id, _planilha(rows)))
        resumo = ok(
            client.post(
                f'/processes/{team.process_id}/results/draft/submit',
                json={'file_id': previa['file_id']},
                headers=ORIGIN,
            )
        )
        enviados.append((resumo, rows))
    return enviados


def _cego(response, team, *, colega):
    """Nada no corpo identifica laboratório, substância ou o colega."""
    text = response.text
    for laboratory in team.laboratories:
        assert str(laboratory.id) not in text
        assert laboratory.name not in text
    for substance in team.substances:
        assert substance['id'] not in text
        assert substance['chemical_name'] not in text
        assert substance['cas_number'] not in text
        for code in substance['blind_codes']:
            assert code['code'] not in text
    assert str(colega.id) not in text
    assert json.dumps(colega.username) not in text


@pytest.mark.asyncio
async def test_especialista_avalia_os_dados_cegos_e_envia_o_parecer(  # noqa: PLR0914, PLR0915
    session, client, bracvam_user
):
    """Helena lê os dados mascarados, escreve e envia o parecer.

    Passos:

    1. Os dois laboratórios enviam e confirmam os resultados. Espera ver:
       o resumo de cada envio.
    2. Helena entra. Espera ver: a tarefa "Avaliação Independente do Comitê
       ad hoc" pronta e o aviso de tarefa aberta.
    3. Consulta o estado da avaliação. Espera ver: aberta, na execução 1.
    4. Lê a estrutura e os dados. Espera ver: a coluna do template como
       "Coluna #1", os
       laboratórios como "Laboratório Cego #1" e "#2", as substâncias
       rotuladas e os valores, sem nada que identifique um laboratório ou
       uma substância.
    5. Lê as métricas. Espera ver: uma entrada por substância da coluna
       numérica, com os laboratórios rotulados.
    6. Salva o rascunho só com a classificação e o lê de volta. Espera ver:
       o rascunho com a classificação e sem justificativa.
    7. Salva a classificação e a justificativa e anexa o PDF. Espera ver:
       o rascunho completo, com o arquivo.
    8. Envia. Espera ver: o parecer enviado, com a data do envio.
    9. Tenta mudar a justificativa. Espera ver: a recusa, porque o parecer
       já foi enviado.
    10. Paulo entra. Espera ver: a avaliação aberta e nada do parecer de
        Helena; o próprio parecer ainda não existe.
    """
    team = await bancada_recebida(session, client, bracvam_user)
    process_id = team.process_id
    base = f'/processes/{process_id}/adhoc-evaluation'

    # 1. Os dois laboratórios confirmam os resultados.
    for resumo, rows in confirmar_resultados(client, team):
        assert resumo['row_count'] == len(rows)

    # 2. Helena encontra a tarefa e o aviso.
    authenticate(client, team.helena)
    tarefa = my_tasks(client, process_id)['adhoc_evaluation']
    assert (tarefa['status'], tarefa['title']) == ('READY', TITLE)
    avisos = [
        a
        for a in ok(client.get('/alerts'))['data']
        if a['kind'] == 'task_opened'
        and a['params']['activity_key'] == 'adhoc_evaluation'
    ]
    assert len(avisos) == 1
    assert 'laboratory_name' not in avisos[0]['params']

    # 3. A avaliação está aberta.
    estado = ok(client.get(base))
    assert (estado['status'], estado['run_number']) == ('open', 1)

    # 4. Estrutura e dados com rótulos cegos.
    estrutura = client.get(f'{base}/structure')
    # A absorbância chega sem a chave e o rótulo escritos no catálogo.
    assert [(c['key'], c['label']) for c in ok(estrutura)['columns']] == [
        ('coluna_1', 'Coluna #1')
    ]
    assert 'absorbancia' not in estrutura.text
    assert estrutura.json()['laboratories'] == [
        'Laboratório Cego #1',
        'Laboratório Cego #2',
    ]
    assert estrutura.json()['substances'] == [
        'Substância #1',
        'Substância #2',
    ]
    dados = client.get(f'{base}/dataset', params={'per_page': 100})
    linhas = ok(dados)['data']
    assert len(linhas) == 8  # noqa: PLR2004 - 2 labs x 2 substâncias x 2
    assert {linha['substance'] for linha in linhas} == {
        'Substância #1',
        'Substância #2',
    }
    assert all(linha['values']['coluna_1'] for linha in linhas)
    assert all('codigo_amostra' not in linha['values'] for linha in linhas)
    _cego(estrutura, team, colega=team.paulo)
    _cego(dados, team, colega=team.paulo)

    # 5. Métricas da coluna numérica.
    metricas = client.get(f'{base}/metrics')
    entradas = ok(metricas)['entries']
    assert [(e['column'], e['substance']) for e in entradas] == [
        ('coluna_1', 'Substância #1'),
        ('coluna_1', 'Substância #2'),
    ]
    assert [lab['laboratory'] for lab in entradas[0]['laboratories']] == [
        'Laboratório Cego #1',
        'Laboratório Cego #2',
    ]
    _cego(metricas, team, colega=team.paulo)

    # 6. Rascunho só com a classificação.
    ok(
        client.put(
            f'{base}/opinion',
            json={'classification': 'favorable'},
            headers=ORIGIN,
        )
    )
    rascunho = ok(client.get(f'{base}/opinion'))
    assert rascunho['status'] == 'draft'
    assert rascunho['classification'] == 'favorable'
    assert rascunho['justification'] is None

    # 7. Classificação, justificativa e o PDF.
    ok(
        client.put(
            f'{base}/opinion',
            json={
                'classification': 'needs_adjustments',
                'justification': 'CV entre laboratórios acima do esperado.',
            },
            headers=ORIGIN,
        )
    )
    com_pdf = ok(
        client.post(
            f'{base}/opinion/attachment',
            files={'file': ('parecer.pdf', PDF, 'application/pdf')},
            headers=ORIGIN,
        )
    )
    assert com_pdf['attachment'] == {
        'filename': 'parecer.pdf',
        'size': len(PDF),
    }
    assert com_pdf['classification'] == 'needs_adjustments'

    # 8. Envio.
    enviado = ok(client.post(f'{base}/opinion/submit', headers=ORIGIN))
    assert enviado['status'] == 'submitted'
    assert enviado['submitted_at'] is not None

    # 9. O parecer enviado não muda.
    recusa = client.put(
        f'{base}/opinion', json={'justification': 'Outra.'}, headers=ORIGIN
    )
    assert recusa.status_code == HTTPStatus.CONFLICT
    assert recusa.json()['detail']['code'] == 'adhoc_opinion_submitted'

    # 10. Paulo não vê nada do parecer de Helena.
    authenticate(client, team.paulo)
    estado_paulo = client.get(base)
    assert ok(estado_paulo)['status'] == 'open'
    proprio = client.get(f'{base}/opinion')
    assert proprio.status_code == HTTPStatus.NOT_FOUND
    for resposta in (estado_paulo, proprio):
        assert 'CV entre laboratórios' not in resposta.text
        assert enviado['id'] not in resposta.text
        assert str(team.helena.id) not in resposta.text
