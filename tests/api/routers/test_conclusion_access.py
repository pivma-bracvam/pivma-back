"""Quem acessa a conclusão do processo (Spec 057).

Um teste por regra, com uma pessoa por cargo da matriz (`cast`), uma de
fora e ninguém logado (`None`): a tabela de respostas do teste é a da
matriz de acesso. "Nada muda" compara `conclusion_snapshot`.
"""

import os
from http import HTTPStatus

import pytest
import pytest_asyncio
from sqlalchemy import select

from pivma.infra.db.models import AccessProfile, UserAccessProfile
from tests.conftest import (
    bound_test_client,
    clone_ctx,
    module_setup_session,
    nested_test_session,
)
from tests.factories.adhoc_evaluation_factory import (
    administrator,
    participants_manager,
    revoke,
)
from tests.factories.collection_template_factory import authenticate
from tests.factories.conclusion_factory import (
    DELIBERATION,
    REPORT,
    TEXTS,
    answer_clarification,
    cast,
    clarifications_url,
    conclusion_snapshot,
    consolidation_url,
    declare_conflict,
    deliberate,
    deliberation_url,
    end_process,
    error_code,
    list_clarifications,
    ok,
    publish,
    read_deliberation,
    read_panel,
    read_report,
    request_clarification,
    save_consolidation,
    status_by_cargo,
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
    open_deliberation as _factory_open_deliberation,
)
from tests.factories.conclusion_factory import (
    submitted_consolidation as _factory_submitted_consolidation,
)
from tests.factories.laboratory_run_factory import end_affiliation
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user

UNTRUSTED = {'Origin': 'https://outro-site.test'}
CONSOLIDATION_WRITES = pytest.mark.parametrize(
    'write', [save_consolidation, submit_consolidation], ids=['save', 'submit']
)

READS = pytest.mark.parametrize(
    'read', [read_deliberation, read_report], ids=['deliberation', 'report']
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
                _SCENARIOS['submitted'] = (
                    await _factory_submitted_consolidation(
                        mod_client, mod_session
                    )
                )
                _SCENARIOS['open_delib'] = await _factory_open_deliberation(
                    mod_client, mod_session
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
        return clone_ctx(_SCENARIOS['submitted'])
    return await _factory_submitted_consolidation(client, session, **options)


async def open_deliberation(client, session, **options):
    if not options and 'open_delib' in _SCENARIOS:
        return clone_ctx(_SCENARIOS['open_delib'])
    return await _factory_open_deliberation(client, session, **options)


async def concluded_process(client, session, **options):
    if not options and 'concluded' in _SCENARIOS:
        return clone_ctx(_SCENARIOS['concluded'])
    return await _factory_concluded_process(client, session, **options)


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    del tmp_path, monkeypatch


def _expected(people, special) -> dict:
    """404 a todo cargo e a quem é de fora, 401 sem login, e `special`."""
    return {
        **dict.fromkeys(people, HTTPStatus.NOT_FOUND),
        None: HTTPStatus.UNAUTHORIZED,
        **special,
    }


async def _forbidden(session, ctx, request):
    before = await conclusion_snapshot(session, ctx.process_id)

    response = request()

    assert response.status_code == HTTPStatus.FORBIDDEN, response.text
    assert await conclusion_snapshot(session, ctx.process_id) == before
    return response


async def _revoke(client, session, ctx, user, role_key):
    response = await revoke(
        client,
        session,
        ctx,
        user,
        actor=await participants_manager(session),
        role_key=role_key,
    )
    assert response.status_code == HTTPStatus.NO_CONTENT, response.text


# --- Consolidação ---


@pytest.mark.asyncio
async def test_who_reads_the_consolidation(client, session):
    ctx = await closed_evaluation(client, session)
    people = await cast(session, ctx)

    found = status_by_cargo(
        client, people, lambda: read_panel(client, ctx.process_id)
    )

    readers = ('admin', 'bracvam', 'group_manager', 'study_manager')
    assert found == _expected(people, dict.fromkeys(readers, HTTPStatus.OK))


@pytest.mark.parametrize('system_key', ['administrator', 'bracvam'])
@pytest.mark.asyncio
async def test_evaluator_with_a_global_profile_does_not_read_the_panel(
    client, session, system_key
):
    ctx = await closed_evaluation(client, session)
    await administrator(session)
    evaluator = ctx.evaluators[0]
    profile_id = await session.scalar(
        select(AccessProfile.id).where(AccessProfile.system_key == system_key)
    )
    # Direto no banco: a concessão pela API é recusada (Spec 056).
    session.add(UserAccessProfile(user_id=evaluator.id, profile_id=profile_id))
    await session.commit()
    authenticate(client, evaluator)

    response = read_panel(client, ctx.process_id)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert not any(lab.name in response.text for lab in ctx.labs)


@CONSOLIDATION_WRITES
@pytest.mark.asyncio
async def test_only_the_group_manager_writes_the_consolidation(
    client, session, write
):
    ctx = await closed_evaluation(client, session)
    people = await cast(session, ctx)
    del people['group_manager']
    before = await conclusion_snapshot(session, ctx.process_id)

    found = status_by_cargo(
        client, people, lambda: write(client, ctx.process_id)
    )

    readers = ('admin', 'bracvam', 'study_manager')
    assert found == _expected(
        people, dict.fromkeys(readers, HTTPStatus.FORBIDDEN)
    )
    assert await conclusion_snapshot(session, ctx.process_id) == before


@CONSOLIDATION_WRITES
@pytest.mark.asyncio
async def test_group_manager_in_conflict_does_not_write(
    client, session, write
):
    ctx = await closed_evaluation(client, session)
    await declare_conflict(session, ctx.process_id, ctx.group_manager)
    authenticate(client, ctx.group_manager)

    await _forbidden(session, ctx, lambda: write(client, ctx.process_id))


@CONSOLIDATION_WRITES
@pytest.mark.asyncio
async def test_revoked_group_manager_does_not_write(client, session, write):
    ctx = await closed_evaluation(client, session)
    await _revoke(client, session, ctx, ctx.group_manager, 'group_manager')
    before = await conclusion_snapshot(session, ctx.process_id)
    authenticate(client, ctx.group_manager)

    response = write(client, ctx.process_id)

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_draft_is_shared_inside_the_group_manager(client, session):
    ctx = await closed_evaluation(client, session)
    colleague = await _user(session)
    await grant_cargo(
        session,
        process_id=ctx.process_id,
        user=colleague,
        role_key='group_manager',
    )
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    authenticate(client, colleague)

    draft = ok(read_panel(client, ctx.process_id))['consolidation']

    assert draft['divergences'] == TEXTS['divergences']


@pytest.mark.parametrize('cargo', ['admin', 'bracvam', 'study_manager'])
@pytest.mark.asyncio
async def test_draft_is_hidden_from_who_only_reads(client, session, cargo):
    ctx = await closed_evaluation(client, session)
    people = await cast(session, ctx)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    authenticate(client, people[cargo])

    assert ok(read_panel(client, ctx.process_id))['consolidation'] is None


@pytest.mark.parametrize('cargo', ['admin', 'bracvam', 'study_manager'])
@pytest.mark.asyncio
async def test_submitted_consolidation_is_read_by_the_managers(
    client, session, cargo
):
    ctx = await submitted_consolidation(client, session)
    people = await cast(session, ctx)
    authenticate(client, people[cargo])

    read = ok(read_panel(client, ctx.process_id))['consolidation']

    assert read['divergences'] == TEXTS['divergences']


@pytest.mark.parametrize(
    ('method', 'path'), [('PUT', ''), ('POST', '/submit')]
)
@pytest.mark.asyncio
async def test_consolidation_write_needs_a_trusted_origin(
    client, session, method, path
):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)

    response = await _forbidden(
        session,
        ctx,
        lambda: client.request(
            method,
            consolidation_url(ctx.process_id, path),
            json=TEXTS,
            headers=UNTRUSTED,
        ),
    )

    assert error_code(response) == 'invalid_origin'


# --- Deliberação ---


@pytest.mark.asyncio
async def test_who_records_the_deliberation(client, session):
    ctx = await open_deliberation(client, session)
    people = await cast(session, ctx)
    del people['bracvam'], people['group_manager']
    before = await conclusion_snapshot(session, ctx.process_id)

    found = status_by_cargo(
        client, people, lambda: deliberate(client, ctx.process_id)
    )

    readers = ('admin', 'study_manager')
    assert found == _expected(
        people, dict.fromkeys(readers, HTTPStatus.FORBIDDEN)
    )
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.parametrize(
    ('cargo', 'role_key'),
    [('bracvam', 'collaborator'), ('group_manager', None)],
)
@pytest.mark.asyncio
async def test_deliberation_is_refused_in_conflict(
    client, session, cargo, role_key
):
    ctx = await open_deliberation(client, session)
    user = getattr(ctx, cargo)
    await declare_conflict(session, ctx.process_id, user, role_key)
    authenticate(client, user)

    await _forbidden(session, ctx, lambda: deliberate(client, ctx.process_id))


@pytest.mark.asyncio
async def test_deliberation_needs_a_trusted_origin(client, session):
    ctx = await open_deliberation(client, session)
    authenticate(client, ctx.group_manager)

    response = await _forbidden(
        session,
        ctx,
        lambda: client.post(
            deliberation_url(ctx.process_id),
            data=DELIBERATION,
            files={'report': ('laudo.pdf', REPORT, 'application/pdf')},
            headers=UNTRUSTED,
        ),
    )

    assert error_code(response) == 'invalid_origin'


@pytest.mark.asyncio
async def test_who_reads_the_deliberation_before_it_exists(client, session):
    ctx = await open_deliberation(client, session)
    people = await cast(session, ctx)

    found = status_by_cargo(
        client, people, lambda: read_deliberation(client, ctx.process_id)
    )

    readers = ('admin', 'bracvam', 'group_manager', 'study_manager')
    assert found == _expected(people, dict.fromkeys(readers, HTTPStatus.OK))


@pytest.mark.asyncio
async def test_there_is_no_report_before_the_deliberation(client, session):
    ctx = await open_deliberation(client, session)
    people = await cast(session, ctx)

    found = status_by_cargo(
        client, people, lambda: read_report(client, ctx.process_id)
    )

    assert found == _expected(people, {})


@READS
@pytest.mark.asyncio
async def test_every_participant_reads_the_deliberation(client, session, read):
    ctx = await concluded_process(client, session)
    people = await cast(session, ctx)
    outsider = {'outsider': people.pop('outsider')}

    found = status_by_cargo(
        client, people, lambda: read(client, ctx.process_id)
    )
    denied = status_by_cargo(
        client, outsider, lambda: read(client, ctx.process_id)
    )

    assert found == {
        **dict.fromkeys(people, HTTPStatus.OK),
        None: HTTPStatus.UNAUTHORIZED,
    }
    assert denied['outsider'] == HTTPStatus.NOT_FOUND


@READS
@pytest.mark.parametrize('reason', ['revoked', 'without_laboratory'])
@pytest.mark.asyncio
async def test_who_left_the_process_does_not_read(
    client, session, read, reason
):
    ctx = await open_deliberation(client, session)
    user = ctx.lab_users[0]
    if reason == 'revoked':
        await _revoke(client, session, ctx, user, 'participating_laboratory')
    else:
        await end_affiliation(session, user)
    authenticate(client, ctx.group_manager)
    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)
    authenticate(client, user)

    response = read(client, ctx.process_id)

    assert response.status_code == HTTPStatus.NOT_FOUND


@READS
@pytest.mark.asyncio
async def test_participant_reads_an_archived_process(client, session, read):
    ctx = await concluded_process(client, session)
    await end_process(session, ctx.process_id, 'ARCHIVED')
    authenticate(client, ctx.lab_users[0])

    assert read(client, ctx.process_id).status_code == HTTPStatus.OK


@pytest.mark.asyncio
async def test_only_who_sees_the_activity_knows_who_decided(client, session):
    ctx = await concluded_process(client, session)
    people = await cast(session, ctx)
    del people['outsider']
    author = str(ctx.group_manager.id)

    found = {}
    for cargo, user in people.items():
        authenticate(client, user)
        read = ok(read_deliberation(client, ctx.process_id))['deliberation']
        events = [
            event
            for event in timeline(client, ctx.process_id)
            if event['event_type'] == 'FINAL_DELIBERATION_RECORDED'
        ]
        found[cargo] = (
            read['decided_by'] and read['decided_by']['id'],
            len(events),
        )

    readers = ('admin', 'bracvam', 'group_manager', 'study_manager')
    assert found == {
        **dict.fromkeys(people, (None, 0)),
        **dict.fromkeys(readers, (author, 1)),
    }


# --- Pedidos de esclarecimento ---


@pytest.mark.asyncio
async def test_only_the_group_manager_requests(client, session):
    ctx = await closed_evaluation(client, session)
    people = await cast(session, ctx)
    del people['group_manager']
    before = await conclusion_snapshot(session, ctx.process_id)

    found = status_by_cargo(
        client,
        people,
        lambda: request_clarification(
            client, ctx.process_id, ctx.lab_users[1]
        ),
    )

    readers = ('admin', 'bracvam', 'study_manager')
    assert found == _expected(
        people, dict.fromkeys(readers, HTTPStatus.FORBIDDEN)
    )
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_group_manager_in_conflict_does_not_request(client, session):
    ctx = await closed_evaluation(client, session)
    await declare_conflict(session, ctx.process_id, ctx.group_manager)
    authenticate(client, ctx.group_manager)

    await _forbidden(
        session,
        ctx,
        lambda: request_clarification(
            client, ctx.process_id, ctx.lab_users[0]
        ),
    )


async def _requested(client, session):
    """Um pedido a cada laboratório; devolve também os ids."""
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    ids = [
        ok(
            request_clarification(client, ctx.process_id, user),
            HTTPStatus.CREATED,
        )['id']
        for user in ctx.lab_users
    ]
    return ctx, ids


@pytest.mark.asyncio
async def test_who_lists_the_clarifications(client, session):
    """Quem vê a consolidação lê todos e sabe quem pediu; cada participante
    lê os dele, sem quem pediu; quem é de fora não lê."""
    ctx, ids = await _requested(client, session)
    people = await cast(session, ctx)

    found = {}
    for cargo, user in people.items():
        authenticate(client, user)
        response = list_clarifications(client, ctx.process_id)
        found[cargo] = response.status_code
        if response.status_code == HTTPStatus.OK:
            data = response.json()['data']
            found[cargo] = (
                {item['id'] for item in data},
                any(item['requested_by'] for item in data),
            )

    readers = ('admin', 'bracvam', 'group_manager', 'study_manager')
    assert found == {
        **dict.fromkeys(people, (set(), False)),
        **dict.fromkeys(readers, (set(ids), True)),
        'participating_laboratory': ({ids[0]}, False),
        'outsider': HTTPStatus.NOT_FOUND,
    }
    client.cookies.clear()
    assert (
        list_clarifications(client, ctx.process_id).status_code
        == HTTPStatus.UNAUTHORIZED
    )


@pytest.mark.parametrize(
    'cargo',
    ['admin', 'bracvam', 'group_manager', 'lead_laboratory', 'outsider'],
)
@pytest.mark.asyncio
async def test_only_the_recipient_answers(client, session, cargo):
    ctx, ids = await _requested(client, session)
    people = await cast(session, ctx)
    before = await conclusion_snapshot(session, ctx.process_id)
    authenticate(client, people[cargo])

    response = answer_clarification(client, ctx.process_id, ids[0])

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_revoked_recipient_does_not_answer(client, session):
    ctx, ids = await _requested(client, session)
    user = ctx.lab_users[0]
    await _revoke(client, session, ctx, user, 'participating_laboratory')
    before = await conclusion_snapshot(session, ctx.process_id)
    authenticate(client, user)

    response = answer_clarification(client, ctx.process_id, ids[0])

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.parametrize('path', ['', '/{id}/answer'])
@pytest.mark.asyncio
async def test_clarification_write_needs_a_trusted_origin(
    client, session, path
):
    ctx, ids = await _requested(client, session)
    body = (
        {'answer': 'Sim.'}
        if path
        else {'recipient_id': str(ctx.lab_users[0].id), 'message': 'Oi?'}
    )
    authenticate(client, ctx.lab_users[0] if path else ctx.group_manager)

    response = await _forbidden(
        session,
        ctx,
        lambda: client.post(
            clarifications_url(ctx.process_id, path.format(id=ids[0])),
            json=body,
            headers=UNTRUSTED,
        ),
    )

    assert error_code(response) == 'invalid_origin'


# --- Publicação ---


@pytest.mark.asyncio
async def test_only_bracvam_publishes(client, session):
    ctx = await concluded_process(client, session)
    people = await cast(session, ctx)
    bracvam = people.pop('bracvam')
    before = await conclusion_snapshot(session, ctx.process_id)

    found = status_by_cargo(
        client, people, lambda: publish(client, ctx.process_id)
    )

    readers = ('admin', 'group_manager', 'study_manager')
    assert found == _expected(
        people, dict.fromkeys(readers, HTTPStatus.FORBIDDEN)
    )
    assert await conclusion_snapshot(session, ctx.process_id) == before
    authenticate(client, bracvam)
    published = ok(publish(client, ctx.process_id))
    assert published['deliberation']['is_public'] is True


@pytest.mark.asyncio
async def test_bracvam_in_conflict_does_not_publish(client, session):
    ctx = await concluded_process(client, session)
    await declare_conflict(
        session, ctx.process_id, ctx.bracvam, 'collaborator'
    )
    authenticate(client, ctx.bracvam)

    await _forbidden(session, ctx, lambda: publish(client, ctx.process_id))


@pytest.mark.asyncio
async def test_publication_needs_a_trusted_origin(client, session):
    ctx = await concluded_process(client, session)
    authenticate(client, ctx.bracvam)

    response = await _forbidden(
        session,
        ctx,
        lambda: client.patch(
            deliberation_url(ctx.process_id, '/publication'),
            json={'is_public': True},
            headers=UNTRUSTED,
        ),
    )

    assert error_code(response) == 'invalid_origin'
