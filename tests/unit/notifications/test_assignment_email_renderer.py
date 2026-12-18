"""Spec 052 (FR-014) — aviso da designação à pessoa designada."""

import pytest

from pivma.infra.notifications.renderers import get_renderer

PAYLOAD = {
    'role_key': 'statistician',
    'process_code': 'VAL-2026-0001',
    'process_title': 'Ensaio RhCE',
    'laboratory_name': None,
}


def render(payload=PAYLOAD):
    return get_renderer('assignment_email')(payload)


def test_subject_names_designation_and_process():
    subject, _text, _html = render()

    assert subject == 'Designação no processo VAL-2026-0001 na pi*VMA'


@pytest.mark.parametrize('body_index', [1, 2], ids=['text', 'html'])
def test_body_has_process_and_role_label_without_laboratory(body_index):
    body = render()[body_index]

    assert 'VAL-2026-0001 — Ensaio RhCE' in body
    assert 'Estatístico' in body
    assert 'Laboratório' not in body
    assert 'Acesse a pi*VMA' in body


@pytest.mark.parametrize('body_index', [1, 2], ids=['text', 'html'])
def test_body_names_laboratory_of_laboratory_role(body_index):
    payload = {
        **PAYLOAD,
        'role_key': 'participating_laboratory',
        'laboratory_name': 'Laboratório Alfa',
    }

    body = render(payload)[body_index]

    assert 'Laboratório Participante' in body
    assert 'Laboratório Alfa' in body


@pytest.mark.parametrize('body_index', [1, 2], ids=['text', 'html'])
def test_body_has_no_link(body_index):
    assert 'http' not in render()[body_index]


def test_html_escapes_values():
    payload = {
        **PAYLOAD,
        'process_title': '<script>alert(1)</script>',
        'laboratory_name': 'P&D',
    }

    _subject, _text, html = render(payload)

    assert '<script>' not in html
    assert '&lt;script&gt;' in html
    assert 'P&amp;D' in html
