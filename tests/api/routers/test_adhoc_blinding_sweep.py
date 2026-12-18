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

import os
from http import HTTPStatus

import pytest
import pytest_asyncio

from tests.conftest import (
    bound_test_client,
    module_setup_session,
    nested_test_session,
)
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
from tests.factories.conclusion_factory import (
    clarifications_url,
    closed_evaluation,
    concluded_process,
    consolidation_url,
    deliberation_url,
    ok,
    open_deliberation,
    publish,
    request_clarification,
)

JUSTIFICATION = 'Justificativa sigilosa do especialista B.'

pytestmark = pytest.mark.asyncio(loop_scope='module')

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


@pytest_asyncio.fixture(scope='module', loop_scope='module')
async def _module_state(engine, tmp_path_factory):
    prev_attach = os.environ.get('ATTACHMENTS_DIR')
    os.environ['ATTACHMENTS_DIR'] = str(tmp_path_factory.mktemp('attach'))
    try:
        async with module_setup_session(engine) as (
            conn,
            mod_session,
            finalize,
        ):
            with bound_test_client(mod_session) as mod_client:
                base_ctx = await evaluation_process(mod_session)
                viewer, other = base_ctx.evaluators
                authenticate(mod_client, other)
                save_opinion(
                    mod_client,
                    base_ctx.process_id,
                    justification=JUSTIFICATION,
                )
                attach_pdf(
                    mod_client,
                    base_ctx.process_id,
                    pdf_bytes('b'),
                    'parecer-de-b.pdf',
                )
                base_ctx.other_opinion = submit_opinion(
                    mod_client, base_ctx.process_id
                ).json()
                authenticate(mod_client, viewer)
                save_opinion(mod_client, base_ctx.process_id)

                before_ctx = await open_deliberation(mod_client, mod_session)
                after_ctx = await concluded_process(mod_client, mod_session)
                authenticate(mod_client, after_ctx.bracvam)
                ok(publish(mod_client, after_ctx.process_id))
            await finalize()
            yield conn, base_ctx, before_ctx, after_ctx
    finally:
        if prev_attach is None:
            os.environ.pop('ATTACHMENTS_DIR', None)
        else:
            os.environ['ATTACHMENTS_DIR'] = prev_attach


@pytest_asyncio.fixture
async def session(_module_state):
    async with nested_test_session(_module_state[0]) as test_session:
        yield test_session


@pytest.fixture
def ctx(_module_state):
    return _module_state[1]


@pytest.fixture
def conclusion_scenarios(_module_state):
    return {'before': _module_state[2], 'after': _module_state[3]}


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


# ---------------------------------------------------------------------------
# Na conclusão do processo (Spec 057)
# ---------------------------------------------------------------------------

CONCLUSION_ROUTES = {
    **READ_ROUTES,
    'opinions': ('/processes/{pid}/adhoc-evaluation/opinions', None),
    'consolidation': (consolidation_url('{pid}'), None),
    'clarifications': (clarifications_url('{pid}'), None),
    'deliberation': (deliberation_url('{pid}'), None),
    'report': (deliberation_url('{pid}', '/report'), None),
    'public_methods': ('/public/methods', None),
}


async def _concluded_and_public(client, session):
    ctx = await concluded_process(client, session)
    authenticate(client, ctx.bracvam)
    ok(publish(client, ctx.process_id))
    return ctx


@pytest.mark.parametrize('route', list(CONCLUSION_ROUTES))
@pytest.mark.parametrize(
    ('scenario', 'denied'),
    [
        ('before', {'consolidation', 'deliberation', 'report'}),
        ('after', {'consolidation'}),
    ],
    ids=['before', 'after'],
)
async def test_evaluator_reads_in_the_conclusion_reveal_nothing(
    client, conclusion_scenarios, scenario, denied, route
):
    ctx = conclusion_scenarios[scenario]
    viewer = ctx.evaluators[0]
    authenticate(client, viewer)
    path, params = CONCLUSION_ROUTES[route]

    response = client.get(
        path.format(pid=ctx.process_id),
        params={
            key: value.format(pid=ctx.process_id)
            if isinstance(value, str)
            else value
            for key, value in (params or {}).items()
        },
    )

    expected = HTTPStatus.NOT_FOUND if route in denied else HTTPStatus.OK
    assert response.status_code == expected, response.text
    assert_blind(ctx, response, viewer=viewer)


@pytest.mark.asyncio
async def test_evaluator_does_not_learn_of_a_clarification(client, session):
    """O pedido a um laboratório diria que ele está no estudo."""
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    asked = request_clarification(client, ctx.process_id, ctx.lab_users[0])
    assert asked.status_code == HTTPStatus.CREATED, asked.text
    viewer = ctx.evaluators[0]
    authenticate(client, viewer)

    for path in (
        clarifications_url(ctx.process_id),
        f'/processes/{ctx.process_id}/timeline',
        '/alerts',
        '/tasks',
    ):
        response = client.get(path, params={'per_page': 100})

        assert response.status_code == HTTPStatus.OK, response.text
        assert asked.json()['id'] not in response.text, path
        assert_blind(ctx, response, viewer=viewer)
