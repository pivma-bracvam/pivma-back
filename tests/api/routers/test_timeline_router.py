# ruff: noqa: PLR2004, PLR0914, PLR0915

from http import HTTPStatus

import pytest

from pivma.bootstrap_process_templates import bootstrap_all_templates
from pivma.infra.notifications.channels import FakeEmailChannel
from pivma.infra.notifications.worker import process_next
from tests.api.routers.test_invites_router import create_invite
from tests.api.routers.test_participant_router import (
    _process_in_planning_phase,
    create_participant,
)
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.structure_approval_factory import runs
from tests.factories.submission_factory import submission_values
from tests.factories.user_factory import UserFactory

TRUSTED_ORIGIN = {'Origin': 'https://testserver'}


@pytest.mark.asyncio
async def test_process_timeline_events_recorded_and_ordered(
    client, session, bracvam_user
):
    await bootstrap_all_templates(session)
    proponente = UserFactory()
    triador = bracvam_user
    session.add(proponente)
    await session.commit()

    # 1. Proponente creates process
    authenticate(client, proponente)
    resp = client.post(
        '/processes',
        json={
            'template_key': 'pre_validated_method',
            'title': 'Processo para Teste de Linha do Tempo',
        },
        headers=TRUSTED_ORIGIN,
    )
    process_id = resp.json()['id']

    # 2. Save Draft
    client.put(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json={'values': submission_values('Rascunho Timeline')},
        headers=TRUSTED_ORIGIN,
    )

    # 3. Submit Form
    client.post(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json={
            'values': {
                **submission_values(),
                'method_title': 'Método Timeline',
                'endpoint_target': 'phototoxicity',
                'scientific_justification': 'Justificativa para timeline.',
                'pre_validation_evidence': (
                    'Evidências prévias de repetibilidade.'
                ),
                'study_protocol_file': 'protocolo.pdf',
            }
        },
        headers=TRUSTED_ORIGIN,
    )

    # 4. Triador evaluates and approves
    authenticate(client, triador)
    _origin = {'Origin': 'https://testserver'}
    client.post(
        f'/processes/{process_id}/triage/reviews',
        json={
            'reviews': [{'field_key': 'method_title', 'status': 'CONFORME'}]
        },
        headers=_origin,
    )
    client.post(
        f'/processes/{process_id}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Aprovado com sucesso.'},
        headers=_origin,
    )

    # 5. Query timeline
    tl_resp = client.get(f'/processes/{process_id}/timeline')
    assert tl_resp.status_code == HTTPStatus.OK
    timeline_data = tl_resp.json()
    assert len(timeline_data['data']) >= 4

    event_types = [e['event_type'] for e in timeline_data['data']]
    assert event_types == [
        'PROCESS_CREATED',
        # O BraCVAM gere participantes e vê a designação do proponente.
        'PARTICIPANT_ASSIGNED',
        'FORM_DRAFT_SAVED',
        'SUBMISSION_SUBMITTED',
        # Issue #22 (US3): desbloqueio da triagem pelo motor genérico
        # passa a registrar evento, como qualquer outra atividade
        # dependente — antes, `_unblock_triage_activity` não emitia nada.
        'ACTIVITY_UNBLOCKED',
        'FIELD_REVIEWED',
        'TRIAGE_APPROVED',
        # Spec 050: a aprovação abre as oito atribuições da Fase 2.
        *['ACTIVITY_UNBLOCKED'] * 8,
    ]


@pytest.mark.asyncio
async def test_timeline_hides_events_of_activities_without_view_after_triage(
    client, session, bracvam_user
):
    """Spec 030 (FR-021): eventos de `assign_sponsor` não chegam ao
    proponente, que não tem visão dessa atividade."""
    await bootstrap_all_templates(session)
    proponente = UserFactory()
    sponsor = UserFactory()
    session.add_all([proponente, sponsor])
    await session.commit()

    authenticate(client, proponente)
    process_id = client.post(
        '/processes',
        json={'template_key': 'pre_validated_method', 'title': 'Timeline'},
        headers=TRUSTED_ORIGIN,
    ).json()['id']
    client.post(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json={'values': submission_values('Método')},
        headers=TRUSTED_ORIGIN,
    )
    authenticate(client, bracvam_user)
    decision = client.post(
        f'/processes/{process_id}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Aprovado.'},
        headers=TRUSTED_ORIGIN,
    )
    assert decision.status_code == HTTPStatus.OK, decision.text
    designated = create_participant(client, process_id, sponsor.id, 'sponsor')
    assert designated.status_code == HTTPStatus.CREATED, designated.text

    sponsor_run_ids = {
        str(run.id)
        for run in await runs(session, process_id, 'assign_sponsor')
    }
    bracvam_events = client.get(
        f'/processes/{process_id}/timeline', params={'per_page': 100}
    ).json()['data']
    assert {e['activity_run_id'] for e in bracvam_events} & sponsor_run_ids

    authenticate(client, proponente)
    proponent_events = client.get(
        f'/processes/{process_id}/timeline', params={'per_page': 100}
    ).json()['data']
    assert not {e['activity_run_id'] for e in proponent_events} & (
        sponsor_run_ids
    )
    assert any(
        e['event_type'] == 'SUBMISSION_SUBMITTED' for e in (proponent_events)
    )


@pytest.mark.asyncio
async def test_timeline_event_brings_author_ref_without_email(
    client, session, bracvam_user
):
    """Spec 053, FR-001: o autor visível vem como referência resumida."""
    await bootstrap_all_templates(session)
    proponente = UserFactory()
    session.add(proponente)
    await session.commit()
    authenticate(client, proponente)
    process_id = client.post(
        '/processes',
        json={'template_key': 'pre_validated_method', 'title': 'Autor'},
        headers=TRUSTED_ORIGIN,
    ).json()['id']

    authenticate(client, bracvam_user)
    response = client.get(f'/processes/{process_id}/timeline')

    assert response.status_code == HTTPStatus.OK, response.text
    [created] = [
        e
        for e in response.json()['data']
        if e['event_type'] == 'PROCESS_CREATED'
    ]
    assert created['user'] == {
        'id': str(proponente.id),
        'username': proponente.username,
        'full_name': proponente.full_name,
    }
    assert created['user_id'] == str(proponente.id)
    assert proponente.email not in response.text


def test_timeline_user_id_is_deprecated_in_openapi():
    from pivma.app import app  # noqa: PLC0415

    props = app.openapi()['components']['schemas']['TimelineEvent'][
        'properties'
    ]

    assert props['user_id']['deprecated'] is True
    assert 'deprecated' not in props['user']


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_assignment_notifications_stay_with_participant_managers(
    client, session, bracvam_user, email_invite_settings
):
    """Spec 052, US2-11 e FR-018: os `NOTIFICATION_*` da designação e os
    eventos da conversão do convite ficam com quem gere participantes."""
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    designada, convertida = UserFactory(), UserFactory()
    session.add_all([designada, convertida])
    await session.commit()
    convertida_id = str(convertida.id)
    authenticate(client, bracvam_user)
    direct = create_participant(client, process_id, designada.id, 'sponsor')
    assert direct.status_code == HTTPStatus.CREATED, direct.text
    converted = create_invite(
        client, process_id, convertida.email, 'collaborator'
    )
    assert converted.json()['status'] == 'accepted', converted.text
    # O worker envia os dois avisos e grava `NOTIFICATION_SENT`.
    while await process_next(
        session, FakeEmailChannel(), email_invite_settings
    ):
        pass

    def visible(user):
        authenticate(client, user)
        response = client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
        assert response.status_code == HTTPStatus.OK, response.text
        return response.json()['data']

    def assignment_notifications(events):
        return sorted(
            (e['event_type'], e['context_data']['subject_id'])
            for e in events
            if e['event_type'].startswith('NOTIFICATION_')
            and e['context_data']['subject_type'] == 'participant_assignment'
        )

    def of_type(events, *event_types):
        return [e for e in events if e['event_type'] in event_types]

    managed = visible(bracvam_user)
    assert len(of_type(managed, 'INVITE_CREATED')) == 1
    [accepted] = of_type(managed, 'INVITE_ACCEPTED')
    assert accepted['context_data']['existing_account'] is True
    subjects = [direct.json()['id'], accepted['context_data']['assignment_id']]
    assert assignment_notifications(managed) == sorted(
        ('NOTIFICATION_SENT', subject) for subject in subjects
    )

    own = visible(convertida)
    assert assignment_notifications(own) == []
    assert of_type(own, 'INVITE_CREATED', 'INVITE_ACCEPTED') == []
    assert convertida_id in {
        e['context_data']['participant_user_id']
        for e in of_type(own, 'PARTICIPANT_ASSIGNED')
    }
