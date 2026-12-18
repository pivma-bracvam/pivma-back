"""Jornada da Etapa 4: encerramento da avaliação do Comitê ad hoc
(Spec 056, US4).

Fonte: issue #32 e as decisões de 2026-12 em
`specs/056-adhoc-evaluation/spec.md` (Clarifications).

Personas:

- Helena e Paulo, especialistas do Comitê ad hoc, como na jornada da US1.
- Carla, do Grupo Gestor. Acompanha quem já enviou sem ler o conteúdo e,
  quando a avaliação encerra, lê os pareceres com o nome de cada
  especialista.

Estado inicial: o da jornada da US1 (`test_adhoc_evaluation_journey`), com
os resultados dos dois laboratórios confirmados e a avaliação aberta.

Os desvios (encerramento pela gestão, revogação, desativação, reabertura
dos resultados e concorrência) ficam em
`tests/api/routers/test_adhoc_evaluation_closure.py` e
`tests/api/routers/test_adhoc_evaluation_concurrency.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.integration.journeys.etapa_4_avaliacao_conclusao.test_adhoc_evaluation_journey import (  # noqa: E501
    bancada_recebida,
    confirmar_resultados,
)
from tests.integration.journeys.sample_steps import ORIGIN, ok

PDF_PAULO = b'%PDF-1.4 parecer de Paulo'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _envia(client, base, classification, justification, pdf=None):
    ok(
        client.put(
            f'{base}/opinion',
            json={
                'classification': classification,
                'justification': justification,
            },
            headers=ORIGIN,
        )
    )
    if pdf:
        ok(
            client.post(
                f'{base}/opinion/attachment',
                files={'file': ('parecer-paulo.pdf', pdf, 'application/pdf')},
                headers=ORIGIN,
            )
        )
    return ok(client.post(f'{base}/opinion/submit', headers=ORIGIN))


@pytest.mark.asyncio
async def test_avaliacao_encerra_e_os_pareceres_ficam_disponiveis(  # noqa: PLR0914, PLR0915
    session, client, bracvam_user
):
    """Os dois especialistas enviam; Carla acompanha e lê os pareceres.

    Passos:

    1. Helena envia o parecer. Espera ver: o parecer enviado.
    2. Carla consulta o acompanhamento. Espera ver: Helena com o parecer
       enviado e Paulo sem começar, sem classificação nem justificativa.
    3. Carla tenta ler os pareceres. Espera ver: a recusa, porque a
       avaliação ainda está em andamento.
    4. Paulo salva, anexa o PDF e envia. Espera ver: o parecer enviado.
    5. Carla entra. Espera ver: o aviso de que a avaliação encerrou, o
       estado encerrado e o encerramento na linha do tempo.
    6. Carla lê os pareceres e baixa o PDF de Paulo. Espera ver: os dois
       pareceres com o nome de cada especialista e o arquivo enviado.
    7. Helena entra e lê os pareceres. Espera ver: o próprio, marcado como
       seu, e o de Paulo como "Parecerista #2", sem nome.
    8. Helena tenta mudar o parecer. Espera ver: a recusa, porque a
       avaliação encerrou.
    """
    team = await bancada_recebida(session, client, bracvam_user)
    confirmar_resultados(client, team)
    process_id = team.process_id
    base = f'/processes/{process_id}/adhoc-evaluation'
    carla, helena, paulo = team.manager, team.helena, team.paulo

    # 1. Helena envia.
    authenticate(client, helena)
    de_helena = _envia(
        client, base, 'favorable', 'Dados consistentes nos dois laboratórios.'
    )
    assert de_helena['status'] == 'submitted'

    # 2. Carla acompanha sem ver conteúdo.
    authenticate(client, carla)
    andamento = ok(client.get(f'{base}/evaluators'))['data']
    assert {item['evaluator']['id']: item['status'] for item in andamento} == {
        str(helena.id): 'submitted',
        str(paulo.id): 'not_started',
    }
    for item in andamento:
        assert not {'classification', 'justification', 'attachment'} & set(
            item
        )

    # 3. Os pareceres ainda não estão disponíveis.
    cedo = client.get(f'{base}/opinions')
    assert cedo.status_code == HTTPStatus.CONFLICT
    assert cedo.json()['detail']['code'] == 'adhoc_evaluation_in_progress'

    # 4. Paulo envia com o PDF.
    authenticate(client, paulo)
    de_paulo = _envia(
        client,
        base,
        'needs_adjustments',
        'Uma réplica destoa no Laboratório Cego #2.',
        PDF_PAULO,
    )
    assert de_paulo['status'] == 'submitted'

    # 5. Carla vê o aviso, o estado e a linha do tempo.
    authenticate(client, carla)
    [aviso] = [
        a
        for a in ok(client.get('/alerts'))['data']
        if a['kind'] == 'adhoc_evaluation_closed'
    ]
    assert aviso['params']['reason'] == 'all_submitted'
    assert aviso['params']['submitted_count'] == 2  # noqa: PLR2004
    assert ok(client.get(base))['status'] == 'closed'
    linha = ok(
        client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
    )['data']
    assert 'ADHOC_EVALUATION_CLOSED' in {e['event_type'] for e in linha}

    # 6. Carla lê os pareceres com os nomes e baixa o PDF de Paulo. O
    # encerramento sorteia os números; a lista vem na ordem deles.
    pareceres = ok(client.get(f'{base}/opinions'))['data']
    assert [p['evaluator_number'] for p in pareceres] == [1, 2]
    numero = {p['evaluator']['id']: p['evaluator_number'] for p in pareceres}
    assert {p['evaluator']['id']: p['classification'] for p in pareceres} == {
        str(helena.id): 'favorable',
        str(paulo.id): 'needs_adjustments',
    }
    pdf = client.get(f'{base}/opinions/{numero[str(paulo.id)]}/attachment')
    assert pdf.status_code == HTTPStatus.OK
    assert pdf.content == PDF_PAULO

    # 7. Helena lê o próprio parecer e o de Paulo sem o nome dele.
    authenticate(client, helena)
    vistos = client.get(f'{base}/opinions')
    itens = ok(vistos)['data']
    assert {(p['evaluator_number'], p['is_mine']) for p in itens} == {
        (numero[str(helena.id)], True),
        (numero[str(paulo.id)], False),
    }
    [de_outro] = [p for p in itens if not p['is_mine']]
    assert de_outro['attachment']['filename'] == (
        f'parecer-{numero[str(paulo.id)]}.pdf'
    )
    assert all('evaluator' not in p for p in itens)
    assert str(paulo.id) not in vistos.text
    assert paulo.username not in vistos.text

    # 8. A avaliação encerrada não aceita mudança.
    recusa = client.put(
        f'{base}/opinion', json={'justification': 'Outra.'}, headers=ORIGIN
    )
    assert recusa.status_code == HTTPStatus.CONFLICT
    assert recusa.json()['detail']['code'] == 'adhoc_evaluation_closed'
