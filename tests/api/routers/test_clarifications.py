"""Pedidos de esclarecimento do Grupo Gestor (Spec 057, US2).

Quem acessa fica em `test_conclusion_access.py`; avisos, em
`test_conclusion_notifications.py`.
"""

import os
from datetime import datetime
from http import HTTPStatus
from uuid import UUID, uuid4

import pytest
import pytest_asyncio

from pivma.infra.db.models import ClarificationRequest, User
from tests.conftest import (
    bound_test_client,
    clone_ctx,
    module_setup_session,
    nested_test_session,
)
from tests.factories.adhoc_evaluation_factory import (
    evaluation_process,
    participants_manager,
    reopen_results,
    revoke,
    save_opinion,
    submit_opinion,
)
from tests.factories.bench_closure_factory import confirm_results
from tests.factories.collection_template_factory import authenticate
from tests.factories.conclusion_factory import (
    answer_clarification,
    cast,
    conclusion_snapshot,
    error_code,
    list_clarifications,
    ok,
    request_clarification,
    save_consolidation,
    submit_consolidation,
    timeline,
)
from tests.factories.conclusion_factory import (
    closed_evaluation as _factory_closed_evaluation,
)
from tests.factories.conclusion_factory import (
    concluded_process as _factory_concluded_process,
)
from tests.factories.conclusion_factory import (
    submitted_consolidation as _factory_submitted_consolidation,
)

TEXT_MAX = 20_000
BAD_TEXTS = pytest.mark.parametrize(
    'text',
    ['', '  ', 'x' * (TEXT_MAX + 1), 'a\x00b'],
    ids=['empty', 'blank', 'long', 'nul'],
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
                closed_ctx = await _factory_closed_evaluation(
                    mod_client, mod_session
                )
                _SCENARIOS['closed'] = closed_ctx

                req_ctx = await _factory_closed_evaluation(
                    mod_client, mod_session
                )
                authenticate(mod_client, req_ctx.group_manager)
                req_ctx.clarification = ok(
                    request_clarification(
                        mod_client,
                        req_ctx.process_id,
                        req_ctx.lab_users[0],
                        'Qual foi o lote?',
                    ),
                    HTTPStatus.CREATED,
                )
                _SCENARIOS['requested'] = req_ctx

                _SCENARIOS['submitted'] = (
                    await _factory_submitted_consolidation(
                        mod_client, mod_session
                    )
                )
                _SCENARIOS['concluded'] = await _factory_concluded_process(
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
    if not options and 'submitted' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['submitted'])
        authenticate(client, ctx.group_manager)
        return ctx
    return await _factory_submitted_consolidation(client, session, **options)


async def concluded_process(client, session, **options):
    if not options and 'concluded' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['concluded'])
        authenticate(client, ctx.group_manager)
        return ctx
    return await _factory_concluded_process(client, session, **options)


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    del tmp_path, monkeypatch


async def _unchanged(session, ctx, request, status, code=None):
    before = await conclusion_snapshot(session, ctx.process_id)

    response = request()

    assert response.status_code == status, response.text
    if code is not None:
        assert error_code(response) == code
    assert await conclusion_snapshot(session, ctx.process_id) == before


async def _open(client, session):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    return ctx


def _request(client, ctx, user=None, message='Qual foi o lote?'):
    return ok(
        request_clarification(
            client, ctx.process_id, user or ctx.lab_users[0], message
        ),
        HTTPStatus.CREATED,
    )


async def _requested(client, session):
    """Pedido ao laboratório 0, que fica autenticado."""
    if 'requested' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['requested'])
        authenticate(client, ctx.lab_users[0])
        return ctx
    ctx = await _open(client, session)
    ctx.clarification = _request(client, ctx)
    authenticate(client, ctx.lab_users[0])
    return ctx


def _answer(client, ctx, answer='Lote 42.'):
    return answer_clarification(
        client, ctx.process_id, ctx.clarification['id'], answer
    )


def _only(client, ctx):
    """O único pedido do processo, como o Grupo Gestor o lê."""
    authenticate(client, ctx.group_manager)
    [item] = ok(list_clarifications(client, ctx.process_id))['data']
    return item


# --- Pedir ---


@pytest.mark.asyncio
async def test_request_is_open_and_names_both_people(client, session):
    ctx = await _open(client, session)
    recipient = ctx.lab_users[0]

    created = _request(client, ctx)

    assert (created['status'], created['message']) == (
        'open',
        'Qual foi o lote?',
    )
    assert (created['answer'], created['answered_at']) == (None, None)
    assert created['requested_at'] is not None
    for field, user in (
        ('recipient', recipient),
        ('requested_by', ctx.group_manager),
    ):
        assert created[field] == {
            'id': str(user.id),
            'username': user.username,
            'full_name': user.full_name,
        }


@pytest.mark.parametrize(
    'who',
    [
        'adhoc_evaluator',
        'peer_reviewer',
        'group_manager',
        'bracvam',
        'outsider',
        'revoked',
        'unknown',
    ],
)
@pytest.mark.asyncio
async def test_invalid_recipient(client, session, who):
    """`bracvam` é de perfil global: sem designação, não participa."""
    ctx = await closed_evaluation(client, session)
    people = await cast(session, ctx)
    people['unknown'] = User(
        username='x', email='x@x.test', password_hash='x', full_name='X'
    )
    people['unknown'].id = uuid4()
    people['revoked'] = ctx.lab_users[1]
    await revoke(
        client,
        session,
        ctx,
        ctx.lab_users[1],
        actor=await participants_manager(session),
        role_key='participating_laboratory',
    )
    authenticate(client, ctx.group_manager)

    await _unchanged(
        session,
        ctx,
        lambda: request_clarification(client, ctx.process_id, people[who]),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        'invalid_recipient',
    )


@BAD_TEXTS
@pytest.mark.asyncio
async def test_message_out_of_bounds(client, session, text):
    ctx = await _open(client, session)

    await _unchanged(
        session,
        ctx,
        lambda: request_clarification(
            client, ctx.process_id, ctx.lab_users[0], text
        ),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )


@pytest.mark.asyncio
async def test_request_before_the_quorum(client, session):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.group_manager)

    await _unchanged(
        session,
        ctx,
        lambda: request_clarification(
            client, ctx.process_id, ctx.lab_users[0]
        ),
        HTTPStatus.CONFLICT,
        'quorum_not_reached',
    )


@pytest.mark.asyncio
async def test_request_after_the_submission(client, session):
    ctx = await submitted_consolidation(client, session)

    await _unchanged(
        session,
        ctx,
        lambda: request_clarification(
            client, ctx.process_id, ctx.lab_users[0]
        ),
        HTTPStatus.CONFLICT,
        'consolidation_submitted',
    )


@pytest.mark.asyncio
async def test_request_after_the_deliberation(client, session):
    ctx = await concluded_process(client, session)

    await _unchanged(
        session,
        ctx,
        lambda: request_clarification(
            client, ctx.process_id, ctx.lab_users[0]
        ),
        HTTPStatus.CONFLICT,
    )


# --- Responder ---


@pytest.mark.asyncio
async def test_answer_is_recorded(client, session):
    ctx = await _requested(client, session)

    answered = ok(_answer(client, ctx))

    assert (answered['status'], answered['answer']) == ('answered', 'Lote 42.')
    assert answered['answered_at'] is not None
    assert answered['requested_by'] is None
    read = _only(client, ctx)
    assert read['requested_by']['id'] == str(ctx.group_manager.id)
    assert {**read, 'requested_by': None} == answered


@BAD_TEXTS
@pytest.mark.asyncio
async def test_answer_out_of_bounds(client, session, text):
    ctx = await _requested(client, session)

    await _unchanged(
        session,
        ctx,
        lambda: _answer(client, ctx, text),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )


@pytest.mark.asyncio
async def test_second_answer_is_rejected(client, session):
    ctx = await _requested(client, session)
    ok(_answer(client, ctx))

    await _unchanged(
        session,
        ctx,
        lambda: _answer(client, ctx, 'Outro lote.'),
        HTTPStatus.CONFLICT,
        'clarification_answered',
    )


@pytest.mark.asyncio
async def test_pending_request_does_not_hold_the_submission(client, session):
    ctx = await _requested(client, session)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))

    ok(submit_consolidation(client, ctx.process_id))

    assert _only(client, ctx)['status'] == 'closed'


@pytest.mark.asyncio
async def test_closed_request_takes_no_answer(client, session):
    ctx = await _requested(client, session)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    ok(submit_consolidation(client, ctx.process_id))
    authenticate(client, ctx.lab_users[0])

    await _unchanged(
        session,
        ctx,
        lambda: _answer(client, ctx),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )


async def _reopened(client, session, ctx):
    """Resultados reabertos, e a consolidação aberta de novo."""
    ok(reopen_results(client, ctx), HTTPStatus.CREATED)
    await confirm_results(session, ctx, 0)
    for evaluator in ctx.evaluators:
        authenticate(client, evaluator)
        ok(save_opinion(client, ctx.process_id))
        ok(submit_opinion(client, ctx.process_id))


@pytest.mark.asyncio
async def test_reopening_closes_the_old_request(client, session):
    ctx = await _requested(client, session)
    await _reopened(client, session, ctx)

    assert _only(client, ctx)['status'] == 'closed'
    authenticate(client, ctx.lab_users[0])
    await _unchanged(
        session,
        ctx,
        lambda: _answer(client, ctx),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )


@pytest.mark.asyncio
async def test_reopening_keeps_the_answered_request(client, session):
    ctx = await _requested(client, session)
    ok(_answer(client, ctx))

    await _reopened(client, session, ctx)

    assert _only(client, ctx)['status'] == 'answered'


@pytest.mark.asyncio
async def test_request_of_another_process_is_not_found(client, session):
    ctx = await _requested(client, session)
    other = await evaluation_process(session, evaluator_count=1)
    authenticate(client, ctx.lab_users[0])

    response = answer_clarification(
        client, other.process_id, ctx.clarification['id']
    )

    assert response.status_code == HTTPStatus.NOT_FOUND


# --- Listar e linha do tempo ---


@pytest.mark.asyncio
async def test_list_is_paginated_from_the_newest(client, session):
    ctx = await _open(client, session)
    ids = [
        _request(client, ctx, message=f'Pergunta {index}?')['id']
        for index in range(3)
    ]
    # A transação do teste dá a mesma hora aos três.
    for index, id_ in enumerate(ids):
        item = await session.get_one(ClarificationRequest, UUID(id_))
        item.created_at = datetime(2026, 12, 10, index)
    await session.commit()

    pages = [
        ok(list_clarifications(client, ctx.process_id, page=page, per_page=2))
        for page in (1, 2)
    ]

    assert [item['id'] for page in pages for item in page['data']] == ids[::-1]
    assert [page['pagination']['total_items'] for page in pages] == [3, 3]
    assert pages[0]['sort'] == {'by': 'requested_at', 'order': 'desc'}


@pytest.mark.asyncio
async def test_events_are_seen_by_who_sees_the_consolidation(client, session):
    ctx = await _requested(client, session)
    ok(_answer(client, ctx))

    def events(user):
        authenticate(client, user)
        return [
            (event['event_type'], event['context_data'])
            for event in timeline(client, ctx.process_id)
            if event['event_type'].startswith('CLARIFICATION')
        ]

    context = {'clarification_id': ctx.clarification['id']}
    for user in (ctx.group_manager, ctx.study_manager, ctx.bracvam):
        assert sorted(events(user)) == [
            ('CLARIFICATION_ANSWERED', context),
            ('CLARIFICATION_REQUESTED', context),
        ]
    for user in (*ctx.lab_users, ctx.evaluators[0], ctx.selector):
        assert events(user) == []
