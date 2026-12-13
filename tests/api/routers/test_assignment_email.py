"""Spec 052, US2 — e-mail da designação direta.

O envio é um efeito que a pessoa designada não observa pela API: os testes
conferem o `Notification` no banco e decifram o conteúdo com a chave das
`Settings` em uso.
"""

from http import HTTPStatus
from uuid import UUID

import pytest
from sqlalchemy import select

from pivma.infra.db.models import Alert, AuditEvent, Notification
from pivma.infra.notifications.crypto import decrypt_payload
from tests.api.routers.test_participant_router import (
    ORIGIN,
    authenticate,
    create_active_laboratory_affiliation,
    create_participant,
    create_process,
    grant_participants_management,
    revoke_participant,
)
from tests.conftest import email_settings
from tests.factories.notification_preference_factory import turn_off
from tests.factories.user_factory import UserFactory


async def assignment_emails(session, process_id):
    return (
        await session.scalars(
            select(Notification).where(
                Notification.process_instance_id == process_id,
                Notification.kind == 'assignment_email',
            )
        )
    ).all()


async def assignment_alerts(session, process_id, user_id):
    return (
        await session.scalars(
            select(Alert).where(
                Alert.process_instance_id == process_id,
                Alert.user_id == user_id,
                Alert.kind == 'assignment_created',
            )
        )
    ).all()


async def _manager_and_process(session, client, user):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    return process


@pytest.mark.asyncio
async def test_direct_designation_queues_email_and_alert(
    session, client, user, other_user, use_settings
):
    settings = use_settings(email_settings())
    process = await _manager_and_process(session, client, user)
    process_id, code, title = process.id, process.code, process.title

    created = create_participant(client, process_id, other_user.id, 'sponsor')

    assert created.status_code == HTTPStatus.CREATED, created.text
    [email] = await assignment_emails(session, process_id)
    assert email.recipient == other_user.email
    assert email.subject_type == 'participant_assignment'
    assert email.subject_id == UUID(created.json()['id'])
    assert decrypt_payload(
        email.payload_encrypted, settings.NOTIFICATION_ENCRYPTION_KEY
    ) == {
        'role_key': 'sponsor',
        'process_code': code,
        'process_title': title,
        'laboratory_name': None,
    }
    assert (
        len(await assignment_alerts(session, process_id, other_user.id)) == 1
    )


@pytest.mark.asyncio
async def test_laboratory_designation_email_names_the_laboratory(
    session, client, user, other_user, use_settings
):
    settings = use_settings(email_settings())
    process = await _manager_and_process(session, client, user)
    laboratory, _ = await create_active_laboratory_affiliation(
        session, other_user
    )
    lab_name = laboratory.name

    create_participant(
        client, process.id, other_user.id, 'lead_laboratory', laboratory.id
    )

    [email] = await assignment_emails(session, process.id)
    payload = decrypt_payload(
        email.payload_encrypted, settings.NOTIFICATION_ENCRYPTION_KEY
    )
    assert payload['laboratory_name'] == lab_name


@pytest.mark.asyncio
async def test_without_email_configuration_designation_only_alerts(
    session, client, user, other_user
):
    """FR-016: a API sem `use_settings` não tem e-mail configurado."""
    process = await _manager_and_process(session, client, user)

    created = create_participant(client, process.id, other_user.id, 'sponsor')

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert await assignment_emails(session, process.id) == []
    assert (
        len(await assignment_alerts(session, process.id, other_user.id)) == 1
    )


@pytest.mark.asyncio
async def test_self_designation_sends_neither_email_nor_alert(
    session, client, user, use_settings
):
    use_settings(email_settings())
    process = await _manager_and_process(session, client, user)

    created = create_participant(client, process.id, user.id, 'sponsor')

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert await assignment_emails(session, process.id) == []
    assert await assignment_alerts(session, process.id, user.id) == []


@pytest.mark.asyncio
async def test_process_creation_does_not_email_the_proponent(
    session, client, use_settings
):
    from pivma.bootstrap_process_templates import (  # noqa: PLC0415
        bootstrap_all_templates,
    )

    use_settings(email_settings())
    await bootstrap_all_templates(session)
    proponent = UserFactory()
    session.add(proponent)
    await session.commit()
    authenticate(client, proponent)

    created = client.post(
        '/processes',
        json={'template_key': 'pre_validated_method', 'title': 'Método'},
        headers=ORIGIN,
    )

    assert created.status_code == HTTPStatus.CREATED, created.text
    process_id = UUID(created.json()['id'])
    assert await assignment_emails(session, process_id) == []


@pytest.mark.asyncio
async def test_revocation_cancels_pending_assignment_email(
    session, client, user, other_user, use_settings
):
    use_settings(email_settings())
    process = await _manager_and_process(session, client, user)
    process_id = process.id
    created = create_participant(client, process_id, other_user.id, 'sponsor')

    revoked = revoke_participant(client, process_id, created.json()['id'])

    assert revoked.status_code == HTTPStatus.NO_CONTENT
    [email] = await assignment_emails(session, process_id)
    assert email.status == 'cancelled'
    assert email.error_code == 'cancelled_revoked'
    [event] = await session.scalars(
        select(AuditEvent).where(
            AuditEvent.process_instance_id == process_id,
            AuditEvent.event_type == 'NOTIFICATION_CANCELLED',
        )
    )
    assert event.context_data['subject_type'] == 'participant_assignment'
    assert event.context_data['subject_id'] == created.json()['id']


@pytest.mark.asyncio
async def test_revocation_without_email_records_no_cancellation(
    session, client, user, other_user
):
    process = await _manager_and_process(session, client, user)
    process_id = process.id
    created = create_participant(client, process_id, other_user.id, 'sponsor')

    revoked = revoke_participant(client, process_id, created.json()['id'])

    assert revoked.status_code == HTTPStatus.NO_CONTENT
    cancelled = await session.scalar(
        select(AuditEvent.id).where(
            AuditEvent.process_instance_id == process_id,
            AuditEvent.event_type == 'NOTIFICATION_CANCELLED',
        )
    )
    assert cancelled is None


@pytest.mark.asyncio
async def test_designation_ignores_the_notification_choice(
    session, client, user, other_user, use_settings
):
    """Spec 058: designação é aviso obrigatório."""
    use_settings(email_settings())
    process = await _manager_and_process(session, client, user)
    await turn_off(session, other_user)

    created = create_participant(client, process.id, other_user.id, 'sponsor')

    assert created.status_code == HTTPStatus.CREATED, created.text
    [email] = await assignment_emails(session, process.id)
    assert email.recipient == other_user.email
    assert (
        len(await assignment_alerts(session, process.id, other_user.id)) == 1
    )
