"""Parecer próprio do especialista ad hoc (Spec 056, US1 e US2).

Contrato em `specs/056-adhoc-evaluation/contracts/adhoc-evaluation-api.md`.
Cada teste prova um comportamento: sucesso, cada erro e o isolamento entre
os pareceristas antes do encerramento. "Nada gravado" compara
`evaluation_snapshot` antes e depois da chamada.
"""

import os
from http import HTTPStatus
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from pivma.infra.db.models import Artifact, ProcessInstance
from tests.conftest import module_setup_session, nested_test_session
from tests.factories.adhoc_evaluation_factory import (
    attach_pdf,
    evaluation_process,
    evaluation_snapshot,
    events_of,
    pdf_bytes,
    save_opinion,
    submit_opinion,
    url,
)
from tests.factories.collection_template_factory import ORIGIN, authenticate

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


def _put(client, process_id, body):
    return client.put(url(process_id, '/opinion'), json=body, headers=ORIGIN)


async def _unchanged(session, ctx, call):
    """Executa `call` e confere que nada foi gravado."""
    before = await evaluation_snapshot(session, ctx.process_id)
    response = call()
    assert await evaluation_snapshot(session, ctx.process_id) == before
    return response


# ---------------------------------------------------------------------------
# Rascunho
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_own_opinion_is_not_found_before_saving(client, ctx):
    authenticate(client, ctx.evaluators[0])

    response = client.get(url(ctx.process_id, '/opinion'))

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'


@pytest.mark.asyncio
async def test_partial_draft_is_saved_with_an_event(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    response = _put(client, ctx.process_id, {'classification': 'favorable'})

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert (body['status'], body['evaluator_number']) == ('draft', None)
    assert body['classification'] == 'favorable'
    assert body['justification'] is None
    [event] = await events_of(
        session, ctx.process_id, 'ADHOC_OPINION_DRAFT_SAVED'
    )
    assert event.context_data == {'opinion_id': body['id']}


@pytest.mark.asyncio
async def test_each_save_replaces_the_whole_draft(client, session, ctx):
    authenticate(client, ctx.evaluators[0])
    save_opinion(client, ctx.process_id)

    only_text = _put(client, ctx.process_id, {'justification': 'Revisto.'})
    explicit_null = _put(
        client,
        ctx.process_id,
        {'classification': 'unfavorable', 'justification': None},
    )

    assert only_text.json()['classification'] is None
    assert only_text.json()['justification'] == 'Revisto.'
    assert explicit_null.json()['justification'] is None
    events = await events_of(
        session, ctx.process_id, 'ADHOC_OPINION_DRAFT_SAVED'
    )
    assert len(events) == 3  # noqa: PLR2004


@pytest.mark.asyncio
async def test_own_opinion_carries_its_audit(client, ctx):
    evaluator = ctx.evaluators[0]
    authenticate(client, evaluator)
    me = {
        'id': str(evaluator.id),
        'username': evaluator.username,
        'full_name': evaluator.full_name,
    }

    responses = [
        save_opinion(client, ctx.process_id),
        attach_pdf(client, ctx.process_id),
        client.get(url(ctx.process_id, '/opinion')),
        submit_opinion(client, ctx.process_id),
    ]

    for response in responses:
        assert response.status_code == HTTPStatus.OK, response.text
        body = response.json()
        assert body['created_by'] == body['updated_by'] == me
        assert body['id']
        assert body['created_at']
        assert body['updated_at']


@pytest.mark.asyncio
async def test_unknown_field_is_rejected(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    response = await _unchanged(
        session,
        ctx,
        lambda: _put(client, ctx.process_id, {'grade': 'A'}),
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'validation_error'


@pytest.mark.asyncio
async def test_number_stays_hidden_after_the_other_started(client, ctx):
    """Um número no rascunho diria ao segundo que o primeiro começou."""
    first, second = ctx.evaluators
    authenticate(client, first)
    save_opinion(client, ctx.process_id)
    submit_opinion(client, ctx.process_id)
    authenticate(client, second)

    saved = save_opinion(client, ctx.process_id)

    assert saved.json()['evaluator_number'] is None
    own = client.get(url(ctx.process_id, '/opinion'))
    assert own.json()['evaluator_number'] is None


@pytest.mark.asyncio
async def test_classification_outside_the_list_is_rejected(
    client, session, ctx
):
    authenticate(client, ctx.evaluators[0])

    response = await _unchanged(
        session,
        ctx,
        lambda: _put(client, ctx.process_id, {'classification': 'neutral'}),
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'validation_error'


@pytest.mark.asyncio
async def test_justification_limit_is_20000_characters(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    too_long = await _unchanged(
        session,
        ctx,
        lambda: _put(client, ctx.process_id, {'justification': 'x' * 20_001}),
    )
    at_limit = _put(client, ctx.process_id, {'justification': 'x' * 20_000})

    assert too_long.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(too_long) == 'validation_error'
    assert at_limit.status_code == HTTPStatus.OK


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pdf_is_attached_with_an_event(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    response = attach_pdf(client, ctx.process_id)

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body['attachment'] == {
        'filename': 'parecer.pdf',
        'size': len(pdf_bytes()),
    }
    artifact = await session.scalar(
        select(Artifact).where(
            Artifact.process_instance_id == ctx.process_id,
            Artifact.key == 'adhoc_opinion_pdf',
        )
    )
    # O artefato é da execução, que todo o comitê vê: nada de usuário.
    assert str(ctx.evaluators[0].id) not in str(artifact.metadata_payload)
    [event] = await events_of(
        session, ctx.process_id, 'ADHOC_OPINION_PDF_ATTACHED'
    )
    assert event.context_data == {
        'opinion_id': body['id'],
        'artifact_id': str(artifact.id),
    }


@pytest.mark.asyncio
async def test_second_pdf_supersedes_the_first(client, session, ctx):
    authenticate(client, ctx.evaluators[0])
    attach_pdf(client, ctx.process_id, filename='v1.pdf')

    response = attach_pdf(client, ctx.process_id, filename='v2.pdf')

    assert response.json()['attachment']['filename'] == 'v2.pdf'
    artifacts = {
        a.name: a.status
        for a in await session.scalars(
            select(Artifact).where(
                Artifact.process_instance_id == ctx.process_id,
                Artifact.key == 'adhoc_opinion_pdf',
            )
        )
    }
    assert artifacts['v1.pdf'] == 'SUPERSEDED'
    assert artifacts['v2.pdf'] != 'SUPERSEDED'


@pytest.mark.asyncio
async def test_pdf_without_draft_creates_an_empty_draft(client, ctx):
    authenticate(client, ctx.evaluators[0])

    body = attach_pdf(client, ctx.process_id).json()

    assert body['status'] == 'draft'
    assert body['classification'] is None
    assert body['justification'] is None


@pytest.mark.asyncio
async def test_pdf_with_other_extension_is_rejected(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    response = await _unchanged(
        session,
        ctx,
        lambda: attach_pdf(client, ctx.process_id, filename='parecer.docx'),
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'extension_not_allowed'


@pytest.mark.asyncio
async def test_pdf_without_signature_is_rejected_and_removed(
    client, session, ctx, tmp_path
):
    authenticate(client, ctx.evaluators[0])

    response = await _unchanged(
        session,
        ctx,
        lambda: attach_pdf(client, ctx.process_id, content=b'not a pdf'),
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'invalid_opinion_file'
    stored = tmp_path / 'attach'
    assert not stored.exists() or not any(stored.rglob('*.pdf'))


@pytest.mark.asyncio
async def test_pdf_over_the_limit_is_rejected(
    client, session, ctx, monkeypatch
):
    monkeypatch.setenv('ATTACHMENT_MAX_SIZE_MB', '1')
    authenticate(client, ctx.evaluators[0])
    big = pdf_bytes('x' * (1024 * 1024 + 1))

    response = await _unchanged(
        session, ctx, lambda: attach_pdf(client, ctx.process_id, content=big)
    )

    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert _code(response) == 'file_too_large'


@pytest.mark.asyncio
async def test_empty_pdf_is_rejected(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    response = await _unchanged(
        session,
        ctx,
        lambda: client.post(
            url(ctx.process_id, '/opinion/attachment'),
            files={'file': ('parecer.pdf', b'', 'application/pdf')},
            headers=ORIGIN,
        ),
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert _code(response) == 'empty_file'


@pytest.mark.asyncio
async def test_own_pdf_downloads_with_the_original_name(client, ctx):
    authenticate(client, ctx.evaluators[0])
    missing_opinion = client.get(url(ctx.process_id, '/opinion/attachment'))
    save_opinion(client, ctx.process_id)
    missing_pdf = client.get(url(ctx.process_id, '/opinion/attachment'))
    attach_pdf(client, ctx.process_id, pdf_bytes('meu'), 'meu-parecer.pdf')

    response = client.get(url(ctx.process_id, '/opinion/attachment'))

    assert response.status_code == HTTPStatus.OK
    assert response.headers['content-type'] == 'application/pdf'
    assert response.content == pdf_bytes('meu')
    assert 'meu-parecer.pdf' in response.headers['content-disposition']
    for refused in (missing_opinion, missing_pdf):
        assert refused.status_code == HTTPStatus.NOT_FOUND
        assert _code(refused) == 'not_found'


# ---------------------------------------------------------------------------
# Envio
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_complete_draft_is_submitted_with_an_event(client, session, ctx):
    authenticate(client, ctx.evaluators[0])
    save_opinion(client, ctx.process_id)

    response = submit_opinion(client, ctx.process_id)

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body['status'] == 'submitted'
    assert body['submitted_at'] is not None
    [event] = await events_of(
        session, ctx.process_id, 'ADHOC_OPINION_SUBMITTED'
    )
    assert event.context_data == {'opinion_id': body['id']}
    # O outro parecerista ainda não enviou.
    assert client.get(url(ctx.process_id)).json()['status'] == 'open'


@pytest.mark.asyncio
async def test_submit_without_draft_is_not_found(client, session, ctx):
    authenticate(client, ctx.evaluators[0])

    response = await _unchanged(
        session, ctx, lambda: submit_opinion(client, ctx.process_id)
    )

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'


@pytest.mark.parametrize(
    ('draft', 'field'),
    [
        ({'justification': 'Completo.'}, 'classification'),
        ({'classification': 'favorable'}, 'justification'),
        (
            {'classification': 'favorable', 'justification': '   '},
            'justification',
        ),
    ],
    ids=['sem-classificacao', 'sem-justificativa', 'so-espacos'],
)
@pytest.mark.asyncio
async def test_submit_requires_classification_and_justification(  # noqa: PLR0913, PLR0917
    client, session, ctx, draft, field
):
    authenticate(client, ctx.evaluators[0])
    _put(client, ctx.process_id, draft)

    response = await _unchanged(
        session, ctx, lambda: submit_opinion(client, ctx.process_id)
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    detail = response.json()['detail']
    assert detail['code'] == 'validation_error'
    assert [f['field'] for f in detail['fields']] == [field]


@pytest.mark.parametrize('route', ['save', 'attach', 'submit'])
@pytest.mark.asyncio
async def test_submitted_opinion_does_not_change(client, session, ctx, route):
    authenticate(client, ctx.evaluators[0])
    save_opinion(client, ctx.process_id)
    submit_opinion(client, ctx.process_id)
    call = {
        'save': lambda: save_opinion(client, ctx.process_id),
        'attach': lambda: attach_pdf(client, ctx.process_id),
        'submit': lambda: submit_opinion(client, ctx.process_id),
    }[route]

    response = await _unchanged(session, ctx, call)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'adhoc_opinion_submitted'


@pytest.mark.parametrize('route', ['save', 'attach', 'submit'])
@pytest.mark.asyncio
async def test_writes_without_trusted_origin_are_refused(
    client, session, ctx, route
):
    authenticate(client, ctx.evaluators[0])
    call = {
        'save': lambda: client.put(
            url(ctx.process_id, '/opinion'),
            json={'classification': 'favorable'},
        ),
        'attach': lambda: client.post(
            url(ctx.process_id, '/opinion/attachment'),
            files={'file': ('p.pdf', pdf_bytes(), 'application/pdf')},
        ),
        'submit': lambda: client.post(url(ctx.process_id, '/opinion/submit')),
    }[route]

    response = await _unchanged(session, ctx, call)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert _code(response) == 'invalid_origin'


@pytest.mark.parametrize('route', ['save', 'attach', 'submit'])
@pytest.mark.asyncio
async def test_writes_on_archived_process_are_refused(
    client, session, ctx, route
):
    authenticate(client, ctx.evaluators[0])
    save_opinion(client, ctx.process_id)
    # O arquivamento tem testes próprios; o status é gravado direto.
    process = await session.get(ProcessInstance, ctx.process_id)
    process.status = 'ARCHIVED'
    await session.commit()
    call = {
        'save': lambda: save_opinion(client, ctx.process_id),
        'attach': lambda: attach_pdf(client, ctx.process_id),
        'submit': lambda: submit_opinion(client, ctx.process_id),
    }[route]

    response = await _unchanged(session, ctx, call)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'


# ---------------------------------------------------------------------------
# Isolamento entre os pareceristas antes do encerramento (US2)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_other_submission_changes_nothing_for_the_evaluator(client, ctx):
    first, second = ctx.evaluators
    authenticate(client, first)
    save_opinion(client, ctx.process_id)
    state_before = client.get(url(ctx.process_id)).content
    opinion_before = client.get(url(ctx.process_id, '/opinion')).json()
    authenticate(client, second)
    save_opinion(client, ctx.process_id, justification='Texto de B.')
    other = submit_opinion(client, ctx.process_id).json()

    authenticate(client, first)
    state_after = client.get(url(ctx.process_id))
    opinion_after = client.get(url(ctx.process_id, '/opinion'))

    assert state_after.content == state_before
    assert opinion_after.json() == opinion_before
    for secret in (other['id'], 'Texto de B.', str(second.id)):
        assert secret not in opinion_after.text


@pytest.mark.asyncio
async def test_task_opened_alert_names_no_laboratory(client, ctx):
    names = [lab.name for lab in ctx.labs]

    for evaluator in ctx.evaluators:
        authenticate(client, evaluator)
        [alert] = [
            a
            for a in client.get('/alerts').json()['data']
            if a['kind'] == 'task_opened'
            and a['params']['activity_key'] == 'adhoc_evaluation'
        ]
        assert 'laboratory_name' not in alert['params']
        for name in names:
            assert name not in str(alert['params'])


@pytest.mark.asyncio
async def test_task_stays_ready_after_the_other_submission(client, ctx):
    first, second = ctx.evaluators

    def task_of(user):
        authenticate(client, user)
        [task] = [
            t
            for t in client.get(
                '/tasks', params={'process_id': str(ctx.process_id)}
            ).json()['data']
            if t['activity_key'] == 'adhoc_evaluation'
        ]
        return task

    before = {user.id: task_of(user) for user in ctx.evaluators}
    authenticate(client, second)
    save_opinion(client, ctx.process_id)
    submit_opinion(client, ctx.process_id)

    for user in (first, second):
        after = task_of(user)
        assert after['status'] == 'READY'
        assert after == before[user.id]
