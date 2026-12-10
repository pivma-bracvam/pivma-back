"""Publicação e consulta pública dos métodos (Spec 057, US4).

Quem publica fica em `test_conclusion_access.py`. Todo método publicado
aqui é lido sem sessão.
"""

from datetime import timedelta
from http import HTTPStatus

import pytest
from sqlalchemy import select

from pivma.core.database.models import FinalDeliberation, ProcessInstance
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.conclusion_factory import (
    DELIBERATION,
    REPORT,
    clarifications_url,
    concluded_process,
    conclusion_snapshot,
    consolidation_url,
    deliberation_url,
    end_process,
    error_code,
    ok,
    open_deliberation,
    publish,
    timeline,
)

METHODS = '/public/methods'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def _process(session, ctx):
    return await session.get_one(ProcessInstance, ctx.process_id)


async def _published(client, session, *, verdict='validated'):
    """Método publicado; termina sem sessão."""
    ctx = await concluded_process(
        client, session, verdict=verdict, lab_count=1, votes=('favorable',)
    )
    ctx.code = (await _process(session, ctx)).code
    authenticate(client, ctx.bracvam)
    ok(publish(client, ctx.process_id))
    client.cookies.clear()
    return ctx


def _methods(client, **params):
    return ok(client.get(METHODS, params=params))


def _codes(client, **params):
    return [item['code'] for item in _methods(client, **params)['data']]


def _report(client, code):
    return client.get(f'{METHODS}/{code}/report')


# --- Consulta ---


@pytest.mark.asyncio
async def test_method_shows_only_the_public_fields(client, session):
    ctx = await _published(client, session)
    process = await _process(session, ctx)

    response = client.get(METHODS)

    [method] = ok(response)['data']
    assert method.pop('decided_at') is not None
    assert method == {
        'code': process.code,
        'title': process.title,
        'template': {
            'key': 'adhoc_evaluation_probe',
            'name': 'Avaliação do Comitê ad hoc',
            'version': method['template']['version'],
        },
        'verdict': 'validated',
        'recommendations': DELIBERATION['recommendations'],
    }
    hidden = [
        str(ctx.process_id),
        str(ctx.group_manager.id),
        ctx.group_manager.username,
        DELIBERATION['justification'],
        ctx.labs[0].name,
        *(s['chemical_name'] for s in ctx.substances),
    ]
    assert [value for value in hidden if value in response.text] == []


@pytest.mark.asyncio
async def test_what_is_not_published_does_not_exist(client, session):
    concluded = await concluded_process(client, session)
    unfinished = await open_deliberation(client, session)
    codes = [
        (await _process(session, ctx)).code for ctx in (concluded, unfinished)
    ]
    client.cookies.clear()

    assert _codes(client) == []
    answers = [
        _report(client, code) for code in [*codes, 'VAL-0000-0000', '%00']
    ]
    assert {a.status_code for a in answers} == {HTTPStatus.NOT_FOUND}
    assert len({a.text for a in answers}) == 1


@pytest.mark.asyncio
async def test_unpublished_method_disappears(client, session):
    ctx = await _published(client, session)
    authenticate(client, ctx.bracvam)

    ok(publish(client, ctx.process_id, is_public=False))

    client.cookies.clear()
    assert _codes(client) == []
    assert _report(client, ctx.code).status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_verdict_filter(client, session):
    await _published(client, session)
    rejected = await _published(client, session, verdict='not_validated')

    body = _methods(client, verdict='not_validated')

    assert [item['code'] for item in body['data']] == [rejected.code]
    assert body['pagination']['total_items'] == 1
    assert body['filters_applied'] == {'verdict': 'not_validated'}


def test_unknown_verdict_filter(client):
    response = client.get(METHODS, params={'verdict': 'maybe'})

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_newest_decision_first_in_pages(client, session):
    """A ordem é a da deliberação, não a da publicação."""
    first = await _published(client, session)
    second = await _published(client, session)
    await concluded_process(client, session)
    client.cookies.clear()
    deliberation = await session.scalar(
        select(FinalDeliberation).where(
            FinalDeliberation.process_instance_id == first.process_id
        )
    )
    deliberation.decided_at += timedelta(days=1)
    await session.commit()

    pages = [_methods(client, page=page, per_page=1) for page in (1, 2)]

    assert [page['data'][0]['code'] for page in pages] == [
        first.code,
        second.code,
    ]
    assert [p['pagination']['total_items'] for p in pages] == [2, 2]
    assert pages[0]['sort'] == {'by': 'decided_at', 'order': 'desc'}


@pytest.mark.asyncio
async def test_public_report_is_the_sent_one(client, session):
    ctx = await _published(client, session)

    response = _report(client, ctx.code)

    assert response.status_code == HTTPStatus.OK
    assert response.content == REPORT
    disposition = response.headers['content-disposition']
    assert f'relatorio-tecnico-final-{ctx.code}.pdf' in disposition
    assert 'laudo' not in disposition


@pytest.mark.asyncio
async def test_invalid_session_does_not_block_the_consultation(
    client, session
):
    ctx = await _published(client, session)
    client.cookies.set('access_token', 'invalido')

    assert _codes(client) == [ctx.code]
    assert _report(client, ctx.code).status_code == HTTPStatus.OK


@pytest.mark.asyncio
async def test_archived_method_stays_public(client, session):
    ctx = await _published(client, session)

    await end_process(session, ctx.process_id, 'ARCHIVED')

    assert _codes(client) == [ctx.code]
    assert _report(client, ctx.code).status_code == HTTPStatus.OK


@pytest.mark.parametrize(
    'path',
    [
        lambda pid: f'/processes/{pid}',
        lambda pid: f'/processes/{pid}/timeline',
        consolidation_url,
        clarifications_url,
        deliberation_url,
        lambda pid: deliberation_url(pid, '/report'),
    ],
    ids=[
        'process',
        'timeline',
        'consolidation',
        'clarifications',
        'deliberation',
        'report',
    ],
)
@pytest.mark.asyncio
async def test_the_rest_of_the_process_still_needs_login(
    client, session, path
):
    ctx = await _published(client, session)

    response = client.get(path(ctx.process_id))

    assert response.status_code == HTTPStatus.UNAUTHORIZED


# --- Publicação ---


@pytest.mark.asyncio
async def test_there_is_nothing_to_publish_before_the_deliberation(
    client, session
):
    ctx = await open_deliberation(client, session)
    before = await conclusion_snapshot(session, ctx.process_id)
    authenticate(client, ctx.bracvam)

    response = publish(client, ctx.process_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert error_code(response) == 'invalid_transition'
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_publication_needs_a_value(client, session):
    ctx = await concluded_process(client, session)
    before = await conclusion_snapshot(session, ctx.process_id)
    authenticate(client, ctx.bracvam)

    response = client.patch(
        deliberation_url(ctx.process_id, '/publication'),
        json={},
        headers=ORIGIN,
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert await conclusion_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_archived_process_can_be_published(client, session):
    ctx = await concluded_process(client, session)
    await end_process(session, ctx.process_id, 'ARCHIVED')
    authenticate(client, ctx.bracvam)

    ok(publish(client, ctx.process_id))

    client.cookies.clear()
    assert len(_codes(client)) == 1


@pytest.mark.asyncio
async def test_each_change_records_one_event(client, session):
    """Publicar o que já está publicado responde 200 sem evento."""
    ctx = await concluded_process(client, session)
    authenticate(client, ctx.bracvam)

    for value in (True, True, False, False):
        ok(publish(client, ctx.process_id, is_public=value))

    events = [
        event['context_data']
        for event in timeline(client, ctx.process_id)
        if event['event_type'] == 'FINAL_DELIBERATION_PUBLICATION_CHANGED'
    ]
    assert sorted(e['is_public'] for e in events) == [False, True]
    assert {key for e in events for key in e} == {'is_public'}
