"""Painel, rascunho e envio da consolidação técnica (Spec 057, US1).

A jornada está em
`tests/integration/journeys/etapa_4_avaliacao_conclusao/test_consolidation_journey.py`;
quem acessa, em `test_conclusion_access.py`. "Nada muda" compara
`conclusion_snapshot`.
"""

import os
from http import HTTPStatus

import pytest
import pytest_asyncio
from sqlalchemy import select

from pivma.infra.db.models import TechnicalConsolidation
from tests.conftest import (
    bound_test_client,
    clone_ctx,
    module_setup_session,
    nested_test_session,
)
from tests.factories.adhoc_evaluation_factory import (
    close_evaluation,
    evaluation_process,
    participants_manager,
    reopen_results,
    revoke,
    save_opinion,
    submit_opinion,
    url,
)
from tests.factories.bench_closure_factory import confirm_results
from tests.factories.collection_template_factory import authenticate
from tests.factories.conclusion_factory import (
    TEXTS,
    conclusion_snapshot,
    end_process,
    error_code,
    ok,
    read_panel,
    save_consolidation,
    submit_consolidation,
    timeline,
)
from tests.factories.conclusion_factory import (
    closed_evaluation as _factory_closed_evaluation,
)
from tests.factories.conclusion_factory import (
    submitted_consolidation as _factory_submitted_consolidation,
)

TOO_LONG = 'x' * 20_001
WRITES = pytest.mark.parametrize(
    'write', [save_consolidation, submit_consolidation], ids=['save', 'submit']
)

pytestmark = pytest.mark.asyncio(loop_scope='module')
_SCENARIOS: dict[str, object] = {}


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
                _SCENARIOS['closed'] = await _factory_closed_evaluation(
                    mod_client, mod_session
                )
            await finalize()
            yield conn
    finally:
        _SCENARIOS.clear()
        if prev_attach is None:
            os.environ.pop('ATTACHMENTS_DIR', None)
        else:
            os.environ['ATTACHMENTS_DIR'] = prev_attach


@pytest_asyncio.fixture
async def session(_module_state):
    async with nested_test_session(_module_state) as test_session:
        yield test_session


async def closed_evaluation(client, session, **options):
    if not options and 'closed' in _SCENARIOS:
        return clone_ctx(_SCENARIOS['closed'])
    return await _factory_closed_evaluation(client, session, **options)


async def submitted_consolidation(client, session, **options):
    if not options and 'closed' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['closed'])
        authenticate(client, ctx.group_manager)
        ok(save_consolidation(client, ctx.process_id))
        ok(submit_consolidation(client, ctx.process_id))
        return ctx
    return await _factory_submitted_consolidation(client, session, **options)


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    del tmp_path, monkeypatch


async def _refused(session, ctx, request, status, code):
    """`request` é recusada com o código e não muda nada."""
    before = await conclusion_snapshot(session, ctx.process_id)

    response = request()

    assert response.status_code == status, response.text
    assert error_code(response) == code
    assert await conclusion_snapshot(session, ctx.process_id) == before
    return response


def _send_opinion(client, ctx, evaluator):
    authenticate(client, evaluator)
    ok(save_opinion(client, ctx.process_id))
    ok(submit_opinion(client, ctx.process_id))


# --- Painel ---


@pytest.mark.asyncio
async def test_equal_opinions_do_not_diverge(client, session):
    ctx = await closed_evaluation(
        client, session, votes=('favorable', 'favorable')
    )
    authenticate(client, ctx.group_manager)

    panel = ok(read_panel(client, ctx.process_id))

    assert panel['divergent'] is False
    assert panel['votes'] == {
        'favorable': 2,
        'unfavorable': 0,
        'needs_adjustments': 0,
    }


@pytest.mark.asyncio
async def test_one_opinion_of_three_reaches_the_quorum(client, session):
    ctx = await evaluation_process(session, evaluator_count=3)
    _send_opinion(client, ctx, ctx.evaluators[0])
    authenticate(client, ctx.group_manager)
    ok(close_evaluation(client, ctx.process_id))

    panel = ok(read_panel(client, ctx.process_id))

    assert panel['quorum'] == {
        'reached': True,
        'submitted_count': 1,
        'evaluator_count': 3,
    }
    ok(save_consolidation(client, ctx.process_id))


@pytest.mark.asyncio
async def test_evaluator_who_sent_and_left_still_counts(client, session):
    ctx = await evaluation_process(session)
    sender, other = ctx.evaluators
    _send_opinion(client, ctx, sender)
    revoked = await revoke(
        client,
        session,
        ctx,
        sender,
        actor=await participants_manager(session),
    )
    assert revoked.status_code == HTTPStatus.NO_CONTENT
    _send_opinion(client, ctx, other)
    authenticate(client, ctx.group_manager)

    panel = ok(read_panel(client, ctx.process_id))

    assert panel['quorum'] == {
        'reached': True,
        'submitted_count': 2,
        'evaluator_count': 2,
    }


@pytest.mark.asyncio
async def test_panel_before_the_quorum_hides_the_opinions(client, session):
    ctx = await evaluation_process(session)
    _send_opinion(client, ctx, ctx.evaluators[0])
    ok(client.get(url(ctx.process_id, '/structure')))
    authenticate(client, ctx.group_manager)

    panel = ok(read_panel(client, ctx.process_id))

    assert panel['status'] == 'blocked'
    assert panel['quorum'] == {
        'reached': False,
        'submitted_count': 1,
        'evaluator_count': 2,
    }
    assert panel['opinions'] == []
    assert panel['blind_laboratories'] == []


@pytest.mark.asyncio
async def test_panel_reveals_laboratories_and_not_substances(client, session):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)

    response = read_panel(client, ctx.process_id)

    laboratories = ok(response)['blind_laboratories']
    assert [lab['label'] for lab in laboratories] == [
        'Laboratório Cego #1',
        'Laboratório Cego #2',
    ]
    assert {lab['laboratory']['id'] for lab in laboratories} == {
        str(lab.id) for lab in ctx.labs
    }
    hidden = [code for codes in ctx.codes for code in codes]
    for substance in ctx.substances:
        hidden += [
            str(substance['id']),
            substance['chemical_name'],
            substance['cas_number'],
        ]
    assert [value for value in hidden if value in response.text] == []


# --- Rascunho e envio ---


@WRITES
@pytest.mark.asyncio
async def test_write_before_the_quorum_is_refused(client, session, write):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.group_manager)

    await _refused(
        session,
        ctx,
        lambda: write(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'quorum_not_reached',
    )


@pytest.mark.asyncio
async def test_saving_again_replaces_the_whole_draft(client, session):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))

    ok(save_consolidation(client, ctx.process_id, limitations='Outra.'))

    draft = ok(read_panel(client, ctx.process_id))['consolidation']
    assert {field: draft[field] for field in TEXTS} == {
        'divergences': None,
        'limitations': 'Outra.',
        'complementary_requests': None,
    }
    rows = await session.scalars(select(TechnicalConsolidation))
    assert len(rows.all()) == 1


@pytest.mark.parametrize(
    ('texts', 'missing'),
    [
        ({'limitations': 'L.'}, ['divergences']),
        ({'divergences': 'D.'}, ['limitations']),
        ({'complementary_requests': 'C.'}, ['divergences', 'limitations']),
        ({'divergences': '  \n', 'limitations': 'L.'}, ['divergences']),
        ({'divergences': 'D.', 'limitations': ' \t '}, ['limitations']),
    ],
)
@pytest.mark.asyncio
async def test_incomplete_draft_is_not_submitted(
    client, session, texts, missing
):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id, **texts))

    response = await _refused(
        session,
        ctx,
        lambda: submit_consolidation(client, ctx.process_id),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        'validation_error',
    )

    fields = response.json()['detail']['fields']
    assert [field['field'] for field in fields] == missing


@pytest.mark.parametrize(
    'texts',
    [{field: TOO_LONG} for field in TEXTS]
    + [{field: 'a\x00b'} for field in TEXTS]
    + [{'verdict': 'validated'}],
    ids=[*TEXTS, *(f'{field}_nul' for field in TEXTS), 'unknown_field'],
)
@pytest.mark.asyncio
async def test_invalid_draft_is_refused(client, session, texts):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)

    await _refused(
        session,
        ctx,
        lambda: save_consolidation(client, ctx.process_id, **texts),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        'validation_error',
    )


@pytest.mark.asyncio
async def test_complementary_requests_are_optional(client, session):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    ok(
        save_consolidation(
            client, ctx.process_id, divergences='D.', limitations='L.'
        )
    )

    submitted = ok(submit_consolidation(client, ctx.process_id))

    assert submitted['status'] == 'submitted'
    assert submitted['complementary_requests'] is None


@pytest.mark.asyncio
async def test_submission_without_a_draft_is_refused(client, session):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)

    await _refused(
        session,
        ctx,
        lambda: submit_consolidation(client, ctx.process_id),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        'validation_error',
    )


@WRITES
@pytest.mark.asyncio
async def test_submitted_consolidation_never_changes(client, session, write):
    ctx = await submitted_consolidation(client, session)

    await _refused(
        session,
        ctx,
        lambda: write(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'consolidation_submitted',
    )


@WRITES
@pytest.mark.parametrize('status', ['ARCHIVED', 'CANCELLED'])
@pytest.mark.asyncio
async def test_ended_process_refuses_the_writes(
    client, session, write, status
):
    ctx = await closed_evaluation(client, session)
    await end_process(session, ctx.process_id, status)
    authenticate(client, ctx.group_manager)

    await _refused(
        session,
        ctx,
        lambda: write(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )


# --- Reabertura e linha do tempo ---


@pytest.mark.asyncio
async def test_reopening_results_starts_a_new_consolidation(client, session):
    ctx = await submitted_consolidation(client, session)

    ok(reopen_results(client, ctx), HTTPStatus.CREATED)

    assert ok(read_panel(client, ctx.process_id))['status'] == 'blocked'
    await confirm_results(session, ctx, 0)
    for evaluator in ctx.evaluators:
        _send_opinion(client, ctx, evaluator)
    authenticate(client, ctx.group_manager)
    panel = ok(read_panel(client, ctx.process_id))
    assert (panel['status'], panel['run_number']) == ('open', 2)
    assert panel['consolidation'] is None
    # A síntese antiga não tem rota de leitura depois da reabertura.
    [old] = await session.scalars(select(TechnicalConsolidation))
    assert (old.status, old.divergences) == ('SUBMITTED', TEXTS['divergences'])


@pytest.mark.asyncio
async def test_consolidation_events_carry_no_text(client, session):
    ctx = await submitted_consolidation(client, session)
    authenticate(client, ctx.study_manager)

    events = [
        (event['event_type'], event['user_id'], event['context_data'])
        for event in timeline(client, ctx.process_id)
        if event['event_type'].startswith('CONSOLIDATION_')
    ]

    manager = str(ctx.group_manager.id)
    assert events == [
        ('CONSOLIDATION_DRAFT_SAVED', manager, {}),
        ('CONSOLIDATION_SUBMITTED', manager, {}),
    ]


@pytest.mark.asyncio
async def test_laboratory_does_not_see_the_consolidation_events(
    client, session
):
    ctx = await submitted_consolidation(client, session)
    authenticate(client, ctx.lab_users[0])

    events = timeline(client, ctx.process_id)

    assert not any(
        event['event_type'].startswith('CONSOLIDATION_') for event in events
    )
