"""Spec 057 (FR-011) — aviso da deliberação final aos participantes."""

import pytest

from pivma.infra.notifications.renderers import get_renderer

PAYLOAD = {
    'process_code': 'VAL-2026-0001',
    'process_title': 'Ensaio RhCE',
    'verdict': 'validated',
}


def render(**overrides):
    return get_renderer('final_deliberation_email')({**PAYLOAD, **overrides})


def test_subject_names_the_process():
    subject, _text, _html = render()

    assert subject == 'Deliberação final — VAL-2026-0001'


@pytest.mark.parametrize('body_index', [1, 2], ids=['text', 'html'])
@pytest.mark.parametrize(
    ('verdict', 'label'),
    [
        ('validated', 'Validado'),
        ('validated_with_restrictions', 'Validado com restrições'),
        ('not_validated', 'Não validado'),
    ],
)
def test_body_has_process_and_verdict_in_words(verdict, label, body_index):
    body = render(verdict=verdict)[body_index]

    assert 'VAL-2026-0001 — Ensaio RhCE' in body
    ending = '</li>' if body_index == 2 else '\n'  # noqa: PLR2004
    assert f' {label}{ending}' in body
    assert verdict not in body


def test_html_escapes_the_title():
    _subject, _text, html = render(process_title='<b>RhCE</b>')

    assert '<b>RhCE' not in html
    assert '&lt;b&gt;RhCE' in html
