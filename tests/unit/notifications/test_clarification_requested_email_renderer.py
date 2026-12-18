"""Spec 057 (FR-007) — aviso do pedido de esclarecimento."""

import pytest

from pivma.infra.notifications.renderers import get_renderer

PAYLOAD = {'process_code': 'VAL-2026-0001', 'process_title': 'Ensaio RhCE'}


def render(**overrides):
    return get_renderer('clarification_requested_email')({
        **PAYLOAD,
        **overrides,
    })


def test_subject_names_the_process():
    subject, _text, _html = render()

    assert subject == 'Pedido de esclarecimento — VAL-2026-0001'


@pytest.mark.parametrize('body_index', [1, 2], ids=['text', 'html'])
def test_body_names_the_process(body_index):
    assert 'VAL-2026-0001 — Ensaio RhCE' in render()[body_index]


def test_html_escapes_the_title():
    _subject, _text, html = render(process_title='<b>RhCE</b>')

    assert '<b>RhCE' not in html
    assert '&lt;b&gt;RhCE' in html
