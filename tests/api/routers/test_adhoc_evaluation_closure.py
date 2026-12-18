"""Encerramento da avaliação e leitura dos pareceres (Spec 056, US4).

Contrato em `specs/056-adhoc-evaluation/contracts/adhoc-evaluation-api.md`.
Acompanhamento pela gestão, encerramento automático (último envio,
revogação, desativação), encerramento pela gestão, leitura dos pareceres
depois do encerramento e reabertura dos resultados. "Nada gravado" compara
`evaluation_snapshot` antes e depois da chamada.
"""

import os
from http import HTTPStatus
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from pivma.infra.db.models import (
    ActivityInstance,
    AdhocOpinion,
    Alert,
    Assignment,
    BlindLabel,
    Notification,
    ProcessInstance,
    Task,
)
from tests.conftest import module_setup_session, nested_test_session
from tests.factories.adhoc_evaluation_factory import (
    ACTIVITY_KEY,
    add_evaluator,
    administrator,
    attach_pdf,
    close_evaluation,
    evaluation_process,
    evaluation_run,
    evaluation_snapshot,
    events_of,
    opinion_number,
    participants_manager,
    pdf_bytes,
    reopen_results,
    revoke,
    save_opinion,
    submit_opinion,
    url,
)
from tests.factories.bench_closure_factory import confirm_results
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.participant_factory import (
    ConflictInterestDeclarationFactory,
)
from tests.factories.sample_factory import _user

CLOSED_EVENT = 'ADHOC_EVALUATION_CLOSED'
CLOSED_ALERT = 'adhoc_evaluation_closed'

pytestmark = pytest.mark.asyncio(loop_scope='module')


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
            base = await evaluation_process(mod_session)
            await finalize()
            yield conn, base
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
    base = _module_state[1]
    return SimpleNamespace(
        **{**vars(base), 'evaluators': list(base.evaluators)}
    )


def _code(response) -> str:
    return response.json()['detail']['code']


def _send(client, ctx, user, **opinion):
    """`user` salva o parecer completo e envia."""
    authenticate(client, user)
    save_opinion(client, ctx.process_id, **opinion)
    response = submit_opinion(client, ctx.process_id)
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


def _state(client, ctx, user):
    authenticate(client, user)
    return client.get(url(ctx.process_id)).json()


async def _closed_alert_users(session, ctx) -> set:
    return set(
        await session.scalars(
            select(Alert.user_id).where(
                Alert.process_instance_id == ctx.process_id,
                Alert.kind == CLOSED_ALERT,
            )
        )
    )


async def _closed_reasons(session, ctx) -> list:
    return [
        e.context_data['reason']
        for e in await events_of(session, ctx.process_id, CLOSED_EVENT)
    ]


async def _labels(session, ctx) -> set:
    rows = await session.execute(
        select(
            BlindLabel.subject_type, BlindLabel.subject_id, BlindLabel.number
        ).where(BlindLabel.process_instance_id == ctx.process_id)
    )
    return {tuple(row) for row in rows}


async def _activity_status(session, ctx) -> str:
    return await session.scalar(
        select(ActivityInstance.status)
        .where(
            ActivityInstance.process_instance_id == ctx.process_id,
            ActivityInstance.key == ACTIVITY_KEY,
        )
        .execution_options(populate_existing=True)
    )


async def _closed(client, session, ctx):
    """Os dois pareceristas enviam; B com PDF. Devolve os dois pareceres."""
    first, second = ctx.evaluators
    mine = _send(client, ctx, first, justification='Texto de A.')
    authenticate(client, second)
    save_opinion(client, ctx.process_id, justification='Texto de B.')
    attach_pdf(client, ctx.process_id, pdf_bytes('b'), 'escolhido-por-b.pdf')
    theirs = submit_opinion(client, ctx.process_id).json()
    return mine, theirs


# ---------------------------------------------------------------------------
# Acompanhamento (T087 a T091)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_progress_shows_each_status_without_content(client, session):
    ctx = await evaluation_process(session, evaluator_count=3)
    started, sent, idle = ctx.evaluators
    authenticate(client, started)
    save_opinion(client, ctx.process_id)
    _send(client, ctx, sent)
    authenticate(client, ctx.group_manager)

    response = client.get(url(ctx.process_id, '/evaluators'))

    assert response.status_code == HTTPStatus.OK
    items = {i['evaluator']['id']: i for i in response.json()['data']}
    assert {k: v['status'] for k, v in items.items()} == {
        str(started.id): 'draft',
        str(sent.id): 'submitted',
        str(idle.id): 'not_started',
    }
    for user in ctx.evaluators:
        item = items[str(user.id)]
        assert item['evaluator'] == {
            'id': str(user.id),
            'username': user.username,
            'full_name': user.full_name,
        }
        assert item['active'] is True
        assert (item['submitted_at'] is not None) == (user is sent)
        assert set(item) == {'evaluator', 'status', 'submitted_at', 'active'}


@pytest.mark.asyncio
async def test_progress_is_ordered_by_full_name(client, session):
    ctx = await evaluation_process(session, evaluator_count=3)
    nameless, zeta, alpha = ctx.evaluators
    nameless.full_name = ''
    zeta.full_name = 'Zeta Souza'
    alpha.full_name = 'Alfa Lima'
    await session.commit()
    authenticate(client, ctx.group_manager)

    response = client.get(url(ctx.process_id, '/evaluators'))

    assert [i['evaluator']['id'] for i in response.json()['data']] == [
        str(alpha.id),
        str(zeta.id),
        str(nameless.id),
    ]


@pytest.mark.asyncio
async def test_progress_ties_on_full_name_by_username(client, session):
    ctx = await evaluation_process(session)
    first, second = ctx.evaluators
    first.full_name = second.full_name = 'Mesmo Nome'
    first.username, second.username = 'zz.parecerista', 'aa.parecerista'
    await session.commit()
    authenticate(client, ctx.group_manager)

    response = client.get(url(ctx.process_id, '/evaluators'))

    assert [i['evaluator']['id'] for i in response.json()['data']] == [
        str(second.id),
        str(first.id),
    ]


@pytest.mark.asyncio
async def test_progress_uses_the_list_envelope(client, ctx):
    authenticate(client, ctx.group_manager)

    first = client.get(
        url(ctx.process_id, '/evaluators'), params={'per_page': 1}
    )
    second = client.get(
        url(ctx.process_id, '/evaluators'), params={'per_page': 1, 'page': 2}
    )

    body = first.json()
    assert body['filters_applied'] == {}
    assert body['sort'] == {'by': 'full_name', 'order': 'asc'}
    assert body['pagination']['total_items'] == 2  # noqa: PLR2004
    assert body['pagination']['has_next'] is True
    assert len(body['data']) == len(second.json()['data']) == 1
    assert body['data'] != second.json()['data']


@pytest.mark.asyncio
async def test_revoked_evaluator_stays_only_if_submitted(client, session):
    ctx = await evaluation_process(session, evaluator_count=3)
    sent, quiet, pending = ctx.evaluators
    _send(client, ctx, sent)
    manager = await participants_manager(session)
    for user in (sent, quiet):
        response = await revoke(client, session, ctx, user, actor=manager)
        assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    authenticate(client, ctx.group_manager)

    response = client.get(url(ctx.process_id, '/evaluators'))

    items = {i['evaluator']['id']: i for i in response.json()['data']}
    assert set(items) == {str(sent.id), str(pending.id)}
    assert items[str(sent.id)]['active'] is False
    assert items[str(pending.id)]['active'] is True


@pytest.mark.parametrize('route', ['evaluators', 'close'])
@pytest.mark.asyncio
async def test_management_routes_need_an_open_run(client, session, route):
    ctx = await evaluation_process(session, open=False)
    authenticate(client, ctx.group_manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    if route == 'close':
        response = close_evaluation(client, ctx.process_id)
    else:
        response = client.get(url(ctx.process_id, '/evaluators'))

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Encerramento automático (T093 a T103)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_one_pending_keeps_the_evaluation_open(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])

    assert _state(client, ctx, ctx.group_manager)['status'] == 'open'
    assert await events_of(session, ctx.process_id, CLOSED_EVENT) == []


@pytest.mark.asyncio
async def test_last_submission_closes_in_the_same_response(
    client, session, ctx
):
    _send(client, ctx, ctx.evaluators[0])

    _send(client, ctx, ctx.evaluators[1])

    run = await evaluation_run(session, ctx.process_id)
    await session.refresh(run)
    assert await _activity_status(session, ctx) == 'COMPLETED'
    assert (run.status, run.completed_at is not None) == ('COMPLETED', True)
    task_status = await session.scalar(
        select(Task.status)
        .where(Task.activity_run_id == run.id)
        .execution_options(populate_existing=True)
    )
    assert task_status == 'COMPLETED'
    [event] = await events_of(session, ctx.process_id, CLOSED_EVENT)
    assert event.context_data == {
        'reason': 'all_submitted',
        'submitted_count': 2,
    }
    assert _state(client, ctx, ctx.evaluators[0])['status'] == 'closed'


@pytest.mark.asyncio
async def test_closure_alerts_only_the_management(client, session, ctx):
    proponent = ctx.creator

    _send(client, ctx, ctx.evaluators[0])
    _send(client, ctx, ctx.evaluators[1])

    assert await _closed_alert_users(session, ctx) == {
        ctx.group_manager.id,
        ctx.study_manager.id,
    }
    alert = await session.scalar(
        select(Alert).where(
            Alert.process_instance_id == ctx.process_id,
            Alert.kind == CLOSED_ALERT,
        )
    )
    assert alert.params['reason'] == 'all_submitted'
    assert alert.params['submitted_count'] == 2  # noqa: PLR2004
    excluded = {u.id for u in (*ctx.evaluators, *ctx.lab_users, proponent)}
    assert not excluded & await _closed_alert_users(session, ctx)


@pytest.mark.asyncio
async def test_closure_sends_no_email(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    before = await session.scalar(
        select(func.count()).select_from(Notification)
    )

    _send(client, ctx, ctx.evaluators[1])

    # O encerramento avisa só na plataforma (FR-026): nenhuma Notification.
    after = await session.scalar(
        select(func.count()).select_from(Notification)
    )
    assert after == before


@pytest.mark.asyncio
async def test_revoking_the_only_pending_closes(client, session, ctx):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent)
    # O Grupo Gestor revoga; aqui ele também gere participantes, porque o
    # template de teste não tem a atribuição da fase 2.
    manager = await participants_manager(session)
    session.add(
        Assignment(
            process_instance_id=ctx.process_id,
            user_id=manager.id,
            assigned_by=manager.id,
            role_key='group_manager',
        )
    )
    await session.commit()

    response = await revoke(client, session, ctx, pending, actor=manager)

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    assert await _closed_reasons(session, ctx) == ['all_submitted']
    recipients = await _closed_alert_users(session, ctx)
    assert manager.id not in recipients
    assert ctx.study_manager.id in recipients


@pytest.mark.asyncio
async def test_revoking_without_any_submission_keeps_it_open(
    client, session, ctx
):
    manager = await participants_manager(session)

    response = await revoke(
        client, session, ctx, ctx.evaluators[0], actor=manager
    )

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert _state(client, ctx, ctx.evaluators[1])['status'] == 'open'
    assert await events_of(session, ctx.process_id, CLOSED_EVENT) == []


@pytest.mark.asyncio
async def test_revoking_another_cargo_changes_nothing(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    collaborator = await _user(session)
    session.add(
        Assignment(
            process_instance_id=ctx.process_id,
            user_id=collaborator.id,
            assigned_by=collaborator.id,
            role_key='collaborator',
        )
    )
    await session.commit()
    manager = await participants_manager(session)
    before = await _activity_status(session, ctx)

    response = await revoke(
        client,
        session,
        ctx,
        collaborator,
        actor=manager,
        role_key='collaborator',
    )

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert await _activity_status(session, ctx) == before == 'IN_PROGRESS'
    assert await events_of(session, ctx.process_id, CLOSED_EVENT) == []


@pytest.mark.asyncio
async def test_deactivating_the_only_pending_closes(client, session, ctx):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent)
    admin = await administrator(session)
    authenticate(client, admin)

    response = client.delete(f'/users/{pending.id}', headers=ORIGIN)

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    assert await _closed_reasons(session, ctx) == ['all_submitted']


@pytest.mark.asyncio
async def test_deactivating_someone_else_changes_nothing(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    bystander = await _user(session)
    admin = await administrator(session)
    authenticate(client, admin)

    response = client.delete(f'/users/{bystander.id}', headers=ORIGIN)

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert await _activity_status(session, ctx) == 'IN_PROGRESS'
    assert await events_of(session, ctx.process_id, CLOSED_EVENT) == []


@pytest.mark.asyncio
async def test_new_evaluator_joins_an_open_evaluation(client, session, ctx):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent)
    newcomer = await add_evaluator(session, ctx)
    authenticate(client, newcomer)
    [task] = [
        t
        for t in client.get(
            '/tasks', params={'process_id': str(ctx.process_id)}
        ).json()['data']
        if t['activity_key'] == ACTIVITY_KEY
    ]
    saved = save_opinion(client, ctx.process_id)

    _send(client, ctx, pending)

    assert task['status'] == 'READY'
    assert saved.status_code == HTTPStatus.OK
    assert _state(client, ctx, newcomer)['status'] == 'open'


@pytest.mark.asyncio
async def test_no_effective_evaluator_and_no_opinion_stays_open(
    client, session, ctx
):
    manager = await participants_manager(session)

    for user in ctx.evaluators:
        response = await revoke(client, session, ctx, user, actor=manager)
        assert response.status_code == HTTPStatus.NO_CONTENT

    assert await _activity_status(session, ctx) == 'IN_PROGRESS'
    assert await events_of(session, ctx.process_id, CLOSED_EVENT) == []


# ---------------------------------------------------------------------------
# Encerramento pela gestão (T104 a T112)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_group_manager_closes_with_one_opinion(client, session, ctx):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent)
    authenticate(client, pending)
    draft = save_opinion(client, ctx.process_id).json()
    authenticate(client, ctx.group_manager)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.OK
    assert response.json()['status'] == 'closed'
    [event] = await events_of(session, ctx.process_id, CLOSED_EVENT)
    assert event.context_data == {
        'reason': 'closed_by_manager',
        'submitted_count': 1,
    }
    assert event.user_id == ctx.group_manager.id
    opinion = await session.get(AdhocOpinion, draft['id'])
    await session.refresh(opinion)
    assert opinion.status == 'DRAFT'
    recipients = await _closed_alert_users(session, ctx)
    assert ctx.study_manager.id in recipients
    assert ctx.group_manager.id not in recipients


@pytest.mark.parametrize('cargo', ['admin', 'bracvam'])
@pytest.mark.asyncio
async def test_admin_and_bracvam_close(client, ctx, cargo, ai_eval_admin):
    _send(client, ctx, ctx.evaluators[0])
    authenticate(
        client, {'admin': ai_eval_admin, 'bracvam': ctx.bracvam}[cargo]
    )

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()['status'] == 'closed'


@pytest.mark.asyncio
async def test_closing_without_any_submission_is_refused(client, session, ctx):
    authenticate(client, ctx.evaluators[0])
    save_opinion(client, ctx.process_id)
    authenticate(client, ctx.group_manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'adhoc_opinion_missing'
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_group_manager_in_conflict_cannot_close(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    assignment = await session.scalar(
        select(Assignment).where(
            Assignment.process_instance_id == ctx.process_id,
            Assignment.user_id == ctx.group_manager.id,
        )
    )
    session.add(
        ConflictInterestDeclarationFactory(
            assignment=assignment, has_conflict=True
        )
    )
    await session.commit()
    authenticate(client, ctx.group_manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert _code(response) == 'forbidden'
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_study_manager_cannot_close(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    authenticate(client, ctx.study_manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert _code(response) == 'forbidden'
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_closing_twice_is_refused(client, ctx):
    _send(client, ctx, ctx.evaluators[0])
    authenticate(client, ctx.group_manager)
    close_evaluation(client, ctx.process_id)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'adhoc_evaluation_closed'


@pytest.mark.asyncio
async def test_closing_without_trusted_origin_is_refused(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    authenticate(client, ctx.group_manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = client.post(url(ctx.process_id, '/close'))

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert _code(response) == 'invalid_origin'
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_closing_an_archived_process_is_refused(client, session, ctx):
    _send(client, ctx, ctx.evaluators[0])
    # O arquivamento tem testes próprios; o status é gravado direto.
    process = await session.get(ProcessInstance, ctx.process_id)
    process.status = 'ARCHIVED'
    await session.commit()
    authenticate(client, ctx.group_manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_archived_close_hides_from_outsiders_first(client, session, ctx):
    collaborator = await _user(session)
    session.add(
        Assignment(
            process_instance_id=ctx.process_id,
            user_id=collaborator.id,
            assigned_by=collaborator.id,
            role_key='collaborator',
        )
    )
    process = await session.get(ProcessInstance, ctx.process_id)
    process.status = 'ARCHIVED'
    await session.commit()
    authenticate(client, collaborator)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = close_evaluation(client, ctx.process_id)

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.parametrize('route', ['save', 'attach', 'submit'])
@pytest.mark.asyncio
async def test_pending_evaluator_is_refused_after_closure(
    client, session, ctx, route
):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent)
    authenticate(client, pending)
    save_opinion(client, ctx.process_id)
    authenticate(client, ctx.group_manager)
    close_evaluation(client, ctx.process_id)
    authenticate(client, pending)
    before = await evaluation_snapshot(session, ctx.process_id)
    call = {
        'save': lambda: save_opinion(client, ctx.process_id),
        'attach': lambda: attach_pdf(client, ctx.process_id),
        'submit': lambda: submit_opinion(client, ctx.process_id),
    }[route]

    response = call()

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'adhoc_evaluation_closed'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Leitura dos pareceres (T113 a T118, T120)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('reader', ['group_manager', 'evaluator'])
@pytest.mark.asyncio
async def test_opinions_wait_for_the_closure(client, ctx, reader):
    _send(client, ctx, ctx.evaluators[0])
    authenticate(
        client,
        ctx.group_manager if reader == 'group_manager' else ctx.evaluators[0],
    )

    listing = client.get(url(ctx.process_id, '/opinions'))
    download = client.get(url(ctx.process_id, '/opinions/1/attachment'))

    for response in (listing, download):
        assert response.status_code == HTTPStatus.CONFLICT
        assert _code(response) == 'adhoc_evaluation_in_progress'


@pytest.mark.asyncio
async def test_management_reads_the_submitted_opinions(client, session, ctx):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent, classification='unfavorable')
    authenticate(client, pending)
    save_opinion(client, ctx.process_id, justification='Rascunho de B.')
    authenticate(client, ctx.group_manager)
    close_evaluation(client, ctx.process_id)

    response = client.get(url(ctx.process_id, '/opinions'))

    assert response.status_code == HTTPStatus.OK
    [item] = response.json()['data']
    assert item['evaluator_number'] == 1
    assert item['evaluator'] == {
        'id': str(sent.id),
        'username': sent.username,
        'full_name': sent.full_name,
    }
    assert item['classification'] == 'unfavorable'
    assert item['justification'] == 'Os dados sustentam a validação.'
    assert item['attachment'] is None
    assert item['submitted_at'] is not None
    for audit in ('created_at', 'updated_at', 'created_by', 'updated_by'):
        assert audit not in item
    assert 'Rascunho de B.' not in response.text


@pytest.mark.asyncio
async def test_evaluator_reads_the_opinions_without_identity(
    client, session, ctx
):
    first, second = ctx.evaluators
    authenticate(client, first)
    attach_pdf(client, ctx.process_id, filename='meu-parecer.pdf')
    await _closed(client, session, ctx)
    authenticate(client, first)

    reads = [client.get(url(ctx.process_id, '/opinions')) for _ in range(2)]

    assert reads[0].json() == reads[1].json()
    items = reads[0].json()['data']
    mine = await opinion_number(session, ctx.process_id, first)
    theirs = await opinion_number(session, ctx.process_id, second)
    assert {mine, theirs} == {1, 2}
    assert [(i['evaluator_number'], i['is_mine']) for i in items] == sorted([
        (mine, True),
        (theirs, False),
    ])
    for item in items:
        assert 'evaluator' not in item
        assert 'id' not in item
    by_number = {i['evaluator_number']: i for i in items}
    assert by_number[mine]['attachment']['filename'] == 'meu-parecer.pdf'
    assert by_number[theirs]['attachment']['filename'] == (
        f'parecer-{theirs}.pdf'
    )
    assert str(second.id) not in reads[0].text
    assert 'escolhido-por-b.pdf' not in reads[0].text


@pytest.mark.asyncio
async def test_closure_numbers_only_the_submitted_opinions(client, ctx):
    sent, pending = ctx.evaluators
    _send(client, ctx, sent)
    authenticate(client, pending)
    save_opinion(client, ctx.process_id)
    authenticate(client, ctx.group_manager)
    close_evaluation(client, ctx.process_id)

    authenticate(client, sent)
    sent_own = client.get(url(ctx.process_id, '/opinion')).json()
    authenticate(client, pending)
    pending_own = client.get(url(ctx.process_id, '/opinion')).json()

    assert sent_own['evaluator_number'] == 1
    assert pending_own['evaluator_number'] is None


@pytest.mark.asyncio
async def test_opinions_use_the_list_envelope(client, session, ctx):
    await _closed(client, session, ctx)
    authenticate(client, ctx.group_manager)

    first = client.get(
        url(ctx.process_id, '/opinions'), params={'per_page': 1}
    )
    second = client.get(
        url(ctx.process_id, '/opinions'), params={'per_page': 1, 'page': 2}
    )

    body = first.json()
    assert body['filters_applied'] == {}
    assert body['sort'] == {'by': 'evaluator_number', 'order': 'asc'}
    assert body['pagination']['total_items'] == 2  # noqa: PLR2004
    assert [i['evaluator_number'] for i in body['data']] == [1]
    assert [i['evaluator_number'] for i in second.json()['data']] == [2]


@pytest.mark.asyncio
async def test_other_pdf_downloads_by_number(client, session, ctx):
    await _closed(client, session, ctx)
    number = await opinion_number(session, ctx.process_id, ctx.evaluators[1])
    authenticate(client, ctx.evaluators[0])

    response = client.get(
        url(ctx.process_id, f'/opinions/{number}/attachment')
    )

    assert response.status_code == HTTPStatus.OK
    assert response.content == pdf_bytes('b')
    assert f'parecer-{number}.pdf' in response.headers['content-disposition']
    assert 'escolhido-por-b.pdf' not in response.headers['content-disposition']


@pytest.mark.parametrize('case', ['without_pdf', 'unknown'])
@pytest.mark.asyncio
async def test_missing_pdf_or_number_is_not_found(client, session, ctx, case):
    # O parecer de A não tem PDF; o número 9 não existe.
    await _closed(client, session, ctx)
    number = (
        await opinion_number(session, ctx.process_id, ctx.evaluators[0])
        if case == 'without_pdf'
        else 9
    )
    authenticate(client, ctx.group_manager)

    response = client.get(
        url(ctx.process_id, f'/opinions/{number}/attachment')
    )

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'


@pytest.mark.asyncio
async def test_evaluator_designated_after_closure_only_reads(
    client, session, ctx
):
    await _closed(client, session, ctx)
    newcomer = await add_evaluator(session, ctx)
    authenticate(client, newcomer)

    dataset = client.get(url(ctx.process_id, '/dataset'))
    opinions = client.get(url(ctx.process_id, '/opinions'))
    saved = save_opinion(client, ctx.process_id)

    assert dataset.status_code == HTTPStatus.OK
    assert dataset.json()['data']
    assert opinions.status_code == HTTPStatus.OK
    assert all(i['is_mine'] is False for i in opinions.json()['data'])
    assert saved.status_code == HTTPStatus.CONFLICT
    assert _code(saved) == 'adhoc_evaluation_closed'


@pytest.mark.parametrize('reader', ['evaluator', 'group_manager'])
@pytest.mark.asyncio
async def test_closure_event_is_on_the_timeline(client, session, ctx, reader):
    await _closed(client, session, ctx)
    authenticate(
        client,
        ctx.evaluators[0] if reader == 'evaluator' else ctx.group_manager,
    )

    events = client.get(
        f'/processes/{ctx.process_id}/timeline', params={'per_page': 100}
    ).json()['data']

    [closed] = [e for e in events if e['event_type'] == CLOSED_EVENT]
    assert closed['context_data'] == {
        'reason': 'all_submitted',
        'submitted_count': 2,
    }
    for lab in ctx.labs:
        assert lab.name not in str(closed)
    assert 'Texto de' not in str(closed)


# ---------------------------------------------------------------------------
# Reabertura dos resultados (T121 a T125)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reopening_results_blocks_an_open_evaluation(
    client, session, ctx
):
    _send(client, ctx, ctx.evaluators[0])
    run = await evaluation_run(session, ctx.process_id)

    response = reopen_results(client, ctx)

    assert response.status_code == HTTPStatus.CREATED, response.text
    await session.refresh(run)
    assert await _activity_status(session, ctx) == 'BLOCKED'
    assert run.status == 'CANCELLED'
    assert _state(client, ctx, ctx.evaluators[0])['status'] == 'blocked'


@pytest.mark.asyncio
async def test_new_confirmation_opens_run_two_with_the_same_labels(
    client, session, ctx
):
    evaluator = ctx.evaluators[0]
    authenticate(client, evaluator)
    client.get(url(ctx.process_id, '/structure'))
    labels = await _labels(session, ctx)
    assert labels
    first = _send(client, ctx, evaluator)
    reopen_results(client, ctx)

    await confirm_results(session, ctx, 0)

    authenticate(client, evaluator)
    own = client.get(url(ctx.process_id, '/opinion'))
    assert own.status_code == HTTPStatus.NOT_FOUND
    client.get(url(ctx.process_id, '/structure'))
    assert await _labels(session, ctx) == labels
    # O parecer da execução 1 continua no banco.
    kept = await session.get(AdhocOpinion, first['id'])
    await session.refresh(kept)
    assert (kept.status, kept.deleted_at) == ('SUBMITTED', None)


@pytest.mark.asyncio
async def test_reopening_after_closure_keeps_the_closed_run(
    client, session, ctx
):
    await _closed(client, session, ctx)
    run = await evaluation_run(session, ctx.process_id)

    response = reopen_results(client, ctx)

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert await _activity_status(session, ctx) == 'BLOCKED'
    state = _state(client, ctx, ctx.evaluators[0])
    assert (state['status'], state['run_number']) == ('blocked', None)
    # A execução encerrada e os pareceres continuam no banco.
    await session.refresh(run)
    assert run.status == 'COMPLETED'
    opinions = await session.scalar(
        select(func.count())
        .select_from(AdhocOpinion)
        .where(
            AdhocOpinion.activity_run_id == run.id,
            AdhocOpinion.status == 'SUBMITTED',
        )
    )
    assert opinions == 2  # noqa: PLR2004


@pytest.mark.parametrize('route', ['/opinions', '/evaluators', '/opinion'])
@pytest.mark.asyncio
async def test_reopened_evaluation_has_no_current_run(
    client, session, ctx, route
):
    await _closed(client, session, ctx)
    reopen_results(client, ctx)
    reader = ctx.evaluators[0] if route == '/opinion' else ctx.group_manager
    authenticate(client, reader)

    response = client.get(url(ctx.process_id, route))

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'


@pytest.mark.asyncio
async def test_reconfirmation_after_closure_opens_run_two(
    client, session, ctx
):
    authenticate(client, ctx.evaluators[0])
    client.get(url(ctx.process_id, '/structure'))
    await _closed(client, session, ctx)
    labels = await _labels(session, ctx)
    assert labels
    reopen_results(client, ctx)

    await confirm_results(session, ctx, 0)

    state = _state(client, ctx, ctx.evaluators[0])
    assert (state['status'], state['run_number']) == ('open', 2)
    own = client.get(url(ctx.process_id, '/opinion'))
    assert own.status_code == HTTPStatus.NOT_FOUND
    client.get(url(ctx.process_id, '/structure'))
    assert await _labels(session, ctx) == labels
