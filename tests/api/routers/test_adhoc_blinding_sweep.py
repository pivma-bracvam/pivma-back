"""Nada revela o laboratório nem os outros pareceres (Spec 056, US2).

Jornada da US2: com a avaliação aberta, o especialista B já enviou o
parecer, com o PDF. O especialista A percorre tudo o que a plataforma lhe
mostra do processo: a lista e o detalhe do processo, o andamento, as
tarefas, a linha do tempo, os participantes, os alerts e as leituras da
avaliação. Em nenhuma resposta ele encontra o nome ou o id de um
laboratório, um código cego, a substância real, a SDS, o proponente, o
outro especialista ou o parecer dele.

`READ_ROUTES` lista as rotas de leitura de processo que o parecerista
alcança; uma rota nova dessas entra na lista. Cada vazamento encontrado
vira um teste de regressão com o nome da rota (T085).
"""

from http import HTTPStatus

import pytest
import pytest_asyncio

from tests.factories.adhoc_evaluation_factory import (
    assert_blind,
    attach_pdf,
    evaluation_process,
    opinion_number,
    pdf_bytes,
    save_opinion,
    submit_opinion,
)
from tests.factories.collection_template_factory import authenticate

JUSTIFICATION = 'Justificativa sigilosa do especialista B.'

# Rotas de leitura que o parecerista alcança, com os parâmetros de cada uma.
READ_ROUTES = {
    'process_list': ('/processes', {'per_page': 100}),
    'process_detail': ('/processes/{pid}', None),
    'progress': ('/processes/{pid}/progress', None),
    'tasks': ('/tasks', {'per_page': 100}),
    'tasks_of_process': ('/tasks', {'process_id': '{pid}', 'per_page': 100}),
    'timeline': ('/processes/{pid}/timeline', {'per_page': 100}),
    'participants': ('/processes/{pid}/participants', {'per_page': 100}),
    'alerts': ('/alerts', {'per_page': 100}),
    'evaluation_state': ('/processes/{pid}/adhoc-evaluation', None),
    'evaluation_structure': (
        '/processes/{pid}/adhoc-evaluation/structure',
        None,
    ),
    'evaluation_dataset': (
        '/processes/{pid}/adhoc-evaluation/dataset',
        {'per_page': 100},
    ),
    'evaluation_metrics': ('/processes/{pid}/adhoc-evaluation/metrics', None),
    'own_opinion': ('/processes/{pid}/adhoc-evaluation/opinion', None),
}


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest_asyncio.fixture
async def ctx(client, session):
    """Avaliação aberta; B enviou o parecer com PDF; A tem um rascunho."""
    ctx = await evaluation_process(session)
    viewer, other = ctx.evaluators
    authenticate(client, other)
    save_opinion(client, ctx.process_id, justification=JUSTIFICATION)
    attach_pdf(client, ctx.process_id, pdf_bytes('b'), 'parecer-de-b.pdf')
    ctx.other_opinion = submit_opinion(client, ctx.process_id).json()
    authenticate(client, viewer)
    save_opinion(client, ctx.process_id)
    return ctx


def _get(client, ctx, route):
    path, params = READ_ROUTES[route]
    params = {
        key: value.format(pid=ctx.process_id)
        if isinstance(value, str)
        else value
        for key, value in (params or {}).items()
    }
    return client.get(path.format(pid=ctx.process_id), params=params)


@pytest.mark.parametrize('route', list(READ_ROUTES))
@pytest.mark.asyncio
async def test_evaluator_reads_reveal_nothing(client, ctx, route):
    viewer = ctx.evaluators[0]
    authenticate(client, viewer)

    response = _get(client, ctx, route)

    assert response.status_code == HTTPStatus.OK, response.text
    assert_blind(ctx, response, viewer=viewer)
    for secret in (
        JUSTIFICATION,
        ctx.other_opinion['id'],
        'parecer-de-b.pdf',
    ):
        assert secret not in response.text, secret


# ---------------------------------------------------------------------------
# Depois do encerramento (T119)
# ---------------------------------------------------------------------------

CLOSED_ROUTES = {
    **READ_ROUTES,
    'opinions': ('/processes/{pid}/adhoc-evaluation/opinions', None),
    'other_pdf': (
        '/processes/{pid}/adhoc-evaluation/opinions/{other}/attachment',
        None,
    ),
}


@pytest.mark.parametrize('route', list(CLOSED_ROUTES))
@pytest.mark.asyncio
async def test_evaluator_reads_after_closure_reveal_nothing(
    client, session, ctx, route
):
    # Depois do encerramento, A lê o parecer de B sem saber quem o escreveu.
    viewer, other = ctx.evaluators
    authenticate(client, viewer)
    assert submit_opinion(client, ctx.process_id).status_code == HTTPStatus.OK
    path, params = CLOSED_ROUTES[route]
    number = await opinion_number(session, ctx.process_id, other)

    response = client.get(
        path.format(pid=ctx.process_id, other=number),
        params={
            key: value.format(pid=ctx.process_id)
            if isinstance(value, str)
            else value
            for key, value in (params or {}).items()
        },
    )

    assert response.status_code == HTTPStatus.OK, response.text
    assert_blind(ctx, response, viewer=viewer)
    assert 'parecer-de-b.pdf' not in response.text
    assert 'parecer-de-b.pdf' not in response.headers.get(
        'content-disposition', ''
    )
