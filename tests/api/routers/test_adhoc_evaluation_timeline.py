"""Eventos da avaliação na linha do tempo (Spec 056, US2, research R10).

Os eventos de rascunho, anexo e envio de um parecer aparecem a quem o
escreveu e à gestão, e nunca a outro parecerista antes ou depois do
encerramento. O sorteio dos rótulos aparece a todos os que leem a
avaliação, sem revelar ao parecerista quem abriu os dados primeiro.
"""

import pytest
import pytest_asyncio

from tests.factories.adhoc_evaluation_factory import (
    attach_pdf,
    evaluation_process,
    save_opinion,
    submit_opinion,
    url,
)
from tests.factories.collection_template_factory import authenticate

OPINION_EVENTS = {
    'ADHOC_OPINION_DRAFT_SAVED',
    'ADHOC_OPINION_PDF_ATTACHED',
    'ADHOC_OPINION_SUBMITTED',
}
CLASSIFICATION = 'needs_adjustments'
JUSTIFICATION = 'Variabilidade entre os laboratórios cegos.'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _manager(ctx, cargo, admin):
    return {
        'admin': admin,
        'bracvam': ctx.bracvam,
        'group_manager': ctx.group_manager,
        'study_manager': ctx.study_manager,
    }[cargo]


@pytest_asyncio.fixture
async def ctx(client, session):
    """B abre os dados primeiro (sorteio) e A e B salvam, anexam e enviam
    (A só salva e anexa, para a avaliação continuar aberta)."""
    ctx = await evaluation_process(session)
    first, second = ctx.evaluators
    authenticate(client, second)
    client.get(url(ctx.process_id, '/structure'))
    save_opinion(client, ctx.process_id, CLASSIFICATION, JUSTIFICATION)
    attach_pdf(client, ctx.process_id)
    submit_opinion(client, ctx.process_id)
    authenticate(client, first)
    save_opinion(client, ctx.process_id, CLASSIFICATION, JUSTIFICATION)
    attach_pdf(client, ctx.process_id)
    return ctx


def _timeline(client, ctx):
    response = client.get(
        f'/processes/{ctx.process_id}/timeline', params={'per_page': 100}
    )
    assert response.status_code == 200, response.text  # noqa: PLR2004
    return response.json()['data']


def _opinion_authors(events):
    return {
        (e['event_type'], e['user']['id'] if e['user'] else None)
        for e in events
        if e['event_type'] in OPINION_EVENTS
    }


@pytest.mark.asyncio
async def test_evaluator_does_not_see_the_other_opinion_events(client, ctx):
    first, second = ctx.evaluators
    authenticate(client, first)

    events = _timeline(client, ctx)

    assert all(
        e['user_id'] != str(second.id)
        for e in events
        if e['event_type'] in OPINION_EVENTS
    )
    assert 'ADHOC_OPINION_SUBMITTED' not in {e['event_type'] for e in events}


@pytest.mark.asyncio
async def test_evaluator_sees_own_opinion_events(client, ctx):
    first, second = ctx.evaluators
    authenticate(client, second)

    events = _timeline(client, ctx)

    assert _opinion_authors(events) == {
        (event_type, str(second.id)) for event_type in OPINION_EVENTS
    }


@pytest.mark.parametrize(
    'cargo', ['admin', 'bracvam', 'group_manager', 'study_manager']
)
@pytest.mark.asyncio
async def test_management_sees_every_opinion_event(
    client, ctx, cargo, ai_eval_admin
):
    first, second = ctx.evaluators
    authenticate(client, _manager(ctx, cargo, ai_eval_admin))

    events = _timeline(client, ctx)

    seen = {
        (e['event_type'], e['user_id'])
        for e in events
        if e['event_type'] in OPINION_EVENTS
    }
    assert seen == {
        *((t, str(second.id)) for t in OPINION_EVENTS),
        ('ADHOC_OPINION_DRAFT_SAVED', str(first.id)),
        ('ADHOC_OPINION_PDF_ATTACHED', str(first.id)),
    }


@pytest.mark.asyncio
async def test_opinion_event_context_carries_no_content(client, ctx):
    authenticate(client, ctx.group_manager)
    labels = [lab.name for lab in ctx.labs] + [str(lab.id) for lab in ctx.labs]
    substances = [s['chemical_name'] for s in ctx.substances]

    events = [
        e for e in _timeline(client, ctx) if e['event_type'] in OPINION_EVENTS
    ]

    assert events
    for event in events:
        context = str(event['context_data'])
        for secret in (CLASSIFICATION, JUSTIFICATION, *labels, *substances):
            assert secret not in context, (event['event_type'], secret)
        assert set(event['context_data']) <= {
            'opinion_id',
            'evaluator_number',
            'artifact_id',
        }


@pytest.mark.asyncio
async def test_label_draw_is_seen_without_revealing_who_opened_first(
    client, ctx
):
    first, second = ctx.evaluators

    authenticate(client, first)
    [to_first] = [
        e
        for e in _timeline(client, ctx)
        if e['event_type'] == 'ADHOC_LABELS_DRAWN'
    ]
    authenticate(client, second)
    [to_second] = [
        e
        for e in _timeline(client, ctx)
        if e['event_type'] == 'ADHOC_LABELS_DRAWN'
    ]
    authenticate(client, ctx.group_manager)
    [to_manager] = [
        e
        for e in _timeline(client, ctx)
        if e['event_type'] == 'ADHOC_LABELS_DRAWN'
    ]

    # B abriu os dados primeiro: A vê o sorteio sem o autor.
    assert (to_first['user'], to_first['user_id']) == (None, None)
    assert to_second['user']['id'] == str(second.id)
    assert to_manager['user']['id'] == str(second.id)
    for event in (to_first, to_second, to_manager):
        assert event['context_data'] == {
            'laboratory_count': 2,
            'substance_count': 2,
        }
