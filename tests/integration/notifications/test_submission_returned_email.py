"""Spec 046 (US2) — e-mail ao proponente quando a submissão é devolvida."""

from datetime import UTC, datetime
from http import HTTPStatus
from uuid import UUID

import pytest
from sqlalchemy import func, select, text

from pivma.core.services.submission.return_review import open_return_review
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    AuditEvent,
    EvaluationRun,
    Notification,
    Task,
)
from pivma.infra.notifications.channels import (
    FakeEmailChannel,
    PermanentDeliveryError,
)
from pivma.infra.notifications.crypto import decrypt_payload
from pivma.infra.notifications.worker import process_next
from tests.ai_eval_helpers import NON_COMPLIANT_STATEMENT
from tests.api.routers.test_rbac_router import authenticate
from tests.api.routers.test_return_review import (
    KEY,
    ORIGIN,
    VALUES,
    _ai_return,
    _choose,
    _created_process,
    _review_runs,
    _triage_decides_return,
    _triage_return,
)
from tests.factories.alert_factory import alerts_for
from tests.factories.notification_preference_factory import (
    switch_between_channels,
    turn_off,
)
from tests.factories.participant_factory import grant_cargo
from tests.factories.user_factory import UserFactory

EMAIL_KIND = 'submission_returned_email'
SECRET_JUSTIFICATION = 'Justificativa sigilosa da triagem.'
SECRET_REVIEW = 'Parecer sigiloso do campo.'


async def _emails(session):
    return list(
        await session.scalars(
            select(Notification)
            .where(Notification.kind == EMAIL_KIND)
            .order_by(Notification.requested_at)
            .execution_options(populate_existing=True)
        )
    )


async def _deliver(session, settings, channel=None):
    channel = channel or FakeEmailChannel()
    while await process_next(session, channel, settings):
        pass
    return channel


def _retry(client, admin, run_id):
    authenticate(client, admin)
    return client.post(
        f'/admin/pre-evaluations/{run_id}/retry', headers=ORIGIN
    )


async def _events(session, pid, event_type):
    return list(
        await session.scalars(
            select(AuditEvent).where(
                AuditEvent.process_instance_id == pid,
                AuditEvent.event_type == event_type,
            )
        )
    )


async def _submitted(client, session):
    """Processo enviado, ainda sem decisão da triagem."""
    proponent, pid = await _created_process(client, session)
    response = client.post(
        f'/processes/{pid}/activities/proposal_submission/form',
        json={'values': VALUES},
        headers=ORIGIN,
    )
    assert response.status_code == HTTPStatus.OK, response.text
    return proponent, pid


async def _participant(session, pid, role_key):
    user = UserFactory()
    session.add(user)
    await session.commit()
    await grant_cargo(
        session, process_id=UUID(pid), user=user, role_key=role_key
    )
    return user


@pytest.mark.asyncio
async def test_triage_return_enqueues_one_email_with_subject_and_process(
    client, session, bracvam_user, return_email_settings
):
    del return_email_settings
    proponent, pid, _ = await _triage_return(client, session, bracvam_user)

    [email] = await _emails(session)
    [review_run] = await _review_runs(session, pid)

    assert email.status == 'PENDING'
    assert email.recipient == proponent.email
    assert email.subject_type == KEY
    assert email.subject_id == review_run.id
    assert email.process_instance_id == UUID(pid)


@pytest.mark.asyncio
async def test_negative_ai_return_enqueues_email(
    client, session, ai_eval_admin, fake_provider, return_email_settings
):
    del fake_provider, return_email_settings
    proponent, _, _ = await _ai_return(client, session, ai_eval_admin)

    [email] = await _emails(session)

    assert email.recipient == proponent.email


@pytest.mark.asyncio
async def test_failed_ai_return_enqueues_email_with_same_origin(
    client, session, ai_eval_admin, fake_provider, return_email_settings
):
    del fake_provider
    await _ai_return(client, session, ai_eval_admin, failed=True)

    [email] = await _emails(session)
    payload = decrypt_payload(
        email.payload_encrypted,
        return_email_settings.NOTIFICATION_ENCRYPTION_KEY,
    )

    assert payload['source'] == 'AI_PRE_EVALUATION'
    assert set(payload) == {
        'process_code',
        'process_title',
        'source',
        'due_date',
    }


@pytest.mark.asyncio
async def test_each_active_proponent_gets_own_email(
    client, session, bracvam_user, return_email_settings
):
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    second = await _participant(session, pid, 'proponent')

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    recipients = [e.recipient for e in await _emails(session)]
    assert sorted(recipients) == sorted([proponent.email, second.email])


@pytest.mark.asyncio
async def test_revoked_proponent_gets_no_email(
    client, session, bracvam_user, return_email_settings
):
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    assignment = await session.scalar(
        select(Assignment).where(Assignment.process_instance_id == pid)
    )
    assignment.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    await session.commit()

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    assert await _emails(session) == []
    assert [r.status for r in await _review_runs(session, pid)] == [
        'IN_PROGRESS'
    ]


@pytest.mark.asyncio
async def test_deleted_account_gets_no_email(
    client, session, bracvam_user, return_email_settings
):
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    second = await _participant(session, pid, 'proponent')
    second.deleted_at = datetime(2026, 8, 12)
    await session.commit()

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    assert [e.recipient for e in await _emails(session)] == [proponent.email]


@pytest.mark.asyncio
async def test_other_roles_get_no_email(
    client, session, bracvam_user, return_email_settings
):
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    await _participant(session, pid, 'sponsor')

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    assert [e.recipient for e in await _emails(session)] == [proponent.email]


@pytest.mark.asyncio
async def test_delivered_email_hides_justification_reviews_and_reviewer(
    client, session, bracvam_user, return_email_settings
):
    await _triage_return(
        client,
        session,
        bracvam_user,
        justification=SECRET_JUSTIFICATION,
        reviews={'method_title': SECRET_REVIEW},
    )

    channel = await _deliver(session, return_email_settings)

    [message] = channel.sent
    for content in (message.subject, message.text, message.html):
        assert SECRET_JUSTIFICATION not in content
        assert SECRET_REVIEW not in content
        assert bracvam_user.full_name not in content


@pytest.mark.parametrize('failed', [False, True], ids=['negative', 'failure'])
@pytest.mark.asyncio
async def test_delivered_email_hides_ai_result(  # noqa: PLR0913, PLR0917
    client,
    session,
    ai_eval_admin,
    fake_provider,
    return_email_settings,
    failed,
):
    del fake_provider
    await _ai_return(client, session, ai_eval_admin, failed=failed)

    channel = await _deliver(session, return_email_settings)

    [message] = channel.sent
    for content in (message.subject, message.text, message.html):
        assert NON_COMPLIANT_STATEMENT not in content
        assert 'falha' not in content.lower()


@pytest.mark.asyncio
async def test_return_completes_without_email_channel(
    client, session, bracvam_user, no_email_channel
):
    del no_email_channel
    _, pid, decision = await _triage_return(client, session, bracvam_user)

    tasks = await session.scalars(
        select(Task.status)
        .join(ActivityRun)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == pid,
            ActivityInstance.key == KEY,
        )
    )

    assert decision['return_review_run'] == 1
    assert list(tasks) == ['READY']
    assert (
        await session.scalar(select(func.count()).select_from(Notification))
        == 0
    )


@pytest.mark.asyncio
async def test_rollback_of_return_discards_email(
    client, session, return_email_settings
):
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    user_id = proponent.id

    await open_return_review(
        session, UUID(pid), source='TRIAGE', user_id=user_id
    )
    await session.flush()
    assert len(await _emails(session)) == 1

    await session.rollback()

    assert await _emails(session) == []


@pytest.mark.asyncio
async def test_permanent_delivery_failure_keeps_return_open(
    client, session, bracvam_user, return_email_settings
):
    _, pid, _ = await _triage_return(client, session, bracvam_user)
    channel = FakeEmailChannel(
        failures=[PermanentDeliveryError('smtp_permanent', '550')]
    )

    await _deliver(session, return_email_settings, channel)

    [email] = await _emails(session)
    assert email.status == 'FAILED'
    assert [r.status for r in await _review_runs(session, pid)] == [
        'IN_PROGRESS'
    ]


@pytest.mark.asyncio
async def test_retry_cancels_pending_email_and_records_event(
    client, session, ai_eval_admin, fake_provider, return_email_settings
):
    del fake_provider, return_email_settings
    _, pid, run_id = await _ai_return(
        client, session, ai_eval_admin, failed=True
    )

    response = _retry(client, ai_eval_admin, run_id)

    assert response.status_code == HTTPStatus.ACCEPTED, response.text
    [email] = await _emails(session)
    assert email.status == 'CANCELLED'
    assert email.error_code == 'return_review_cancelled'
    assert email.payload_encrypted is None
    [event] = await _events(session, pid, 'NOTIFICATION_CANCELLED')
    assert event.user_id == ai_eval_admin.id


@pytest.mark.asyncio
async def test_retry_keeps_already_sent_email(
    client, session, ai_eval_admin, fake_provider, return_email_settings
):
    del fake_provider
    _, _, run_id = await _ai_return(
        client, session, ai_eval_admin, failed=True
    )
    await _deliver(session, return_email_settings)

    response = _retry(client, ai_eval_admin, run_id)

    assert response.status_code == HTTPStatus.ACCEPTED, response.text
    [email] = await _emails(session)
    assert email.status == 'SENT'


@pytest.mark.parametrize('choice', ['REVISE', 'WITHDRAW'])
@pytest.mark.asyncio
async def test_decision_keeps_pending_email(
    client, session, bracvam_user, return_email_settings, choice
):
    del return_email_settings
    _, pid, _ = await _triage_return(client, session, bracvam_user)

    assert _choose(client, pid, choice).status_code == HTTPStatus.OK

    [email] = await _emails(session)
    assert email.status == 'PENDING'


@pytest.mark.asyncio
async def test_sent_email_records_audit_event_with_subject(
    client, session, bracvam_user, return_email_settings
):
    proponent, pid, _ = await _triage_return(client, session, bracvam_user)
    recipient = proponent.email

    await _deliver(session, return_email_settings)

    [event] = await _events(session, pid, 'NOTIFICATION_SENT')
    assert event.context_data['kind'] == EMAIL_KIND
    assert event.context_data['subject_type'] == KEY
    assert recipient not in str(event.context_data)


@pytest.mark.asyncio
async def test_retry_records_cancellation_with_admin_as_author(
    client, session, ai_eval_admin, fake_provider, no_email_channel
):
    del fake_provider, no_email_channel
    _, pid, run_id = await _ai_return(
        client, session, ai_eval_admin, failed=True
    )

    response = _retry(client, ai_eval_admin, run_id)

    assert response.status_code == HTTPStatus.ACCEPTED, response.text
    [event] = await _events(session, pid, 'RETURN_REVIEW_CANCELLED')
    [review_run] = await _review_runs(session, pid)
    assert event.user_id == ai_eval_admin.id
    assert event.activity_run_id == review_run.id
    assert event.context_data == {
        'source': 'AI_PRE_EVALUATION',
        'run_number': 1,
    }


@pytest.mark.asyncio
async def test_retry_new_run_keeps_original_creator(
    client, session, ai_eval_admin, fake_provider, no_email_channel
):
    del fake_provider, no_email_channel
    proponent, _, run_id = await _ai_return(
        client, session, ai_eval_admin, failed=True
    )

    response = _retry(client, ai_eval_admin, run_id)

    new_run = await session.get(
        EvaluationRun, UUID(response.json()['new_run_id'])
    )
    assert new_run.created_by == proponent.id


@pytest.mark.asyncio
async def test_process_deletion_cancels_pending_email(
    client, session, bracvam_user, return_email_settings
):
    _, pid, _ = await _triage_return(client, session, bracvam_user)

    response = client.delete(f'/processes/{pid}', headers=ORIGIN)

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    [email] = await _emails(session)
    assert email.status == 'CANCELLED'
    assert email.error_code == 'return_review_cancelled'
    assert len(await _events(session, pid, 'NOTIFICATION_CANCELLED')) == 1
    channel = await _deliver(session, return_email_settings)
    assert channel.sent == []


@pytest.mark.asyncio
async def test_process_deletion_cancels_email_of_decided_return(
    client, session, bracvam_user, return_email_settings
):
    del return_email_settings
    _, pid, _ = await _triage_return(client, session, bracvam_user)
    assert _choose(client, pid, 'REVISE').status_code == HTTPStatus.OK

    response = client.delete(f'/processes/{pid}', headers=ORIGIN)

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    [email] = await _emails(session)
    assert email.status == 'CANCELLED'


@pytest.mark.asyncio
async def test_proponent_with_tasks_off_gets_no_email(
    client, session, bracvam_user, return_email_settings
):
    """Spec 058."""
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    second = await _participant(session, pid, 'proponent')
    await turn_off(session, second, 'tasks')

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    assert [e.recipient for e in await _emails(session)] == [proponent.email]


@pytest.mark.asyncio
async def test_queued_email_goes_out_after_tasks_is_turned_off(
    client, session, bracvam_user, return_email_settings
):
    """Spec 058: a escolha vale para os acontecimentos seguintes."""
    proponent, _, _ = await _triage_return(client, session, bracvam_user)
    await turn_off(session, proponent, 'tasks')

    channel = await _deliver(session, return_email_settings)

    assert [message.to for message in channel.sent] == [proponent.email]


@pytest.mark.parametrize(
    'starts_on', [True, False], ids=['turned_off', 'turned_on']
)
@pytest.mark.asyncio
async def test_choice_switched_midway_keeps_alert_and_email_together(  # noqa: PLR0913, PLR0917
    client,
    session,
    bracvam_user,
    return_email_settings,
    monkeypatch,
    starts_on,
):
    """Spec 058: a devolução usa a mesma escolha nos dois canais."""
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    second = await _participant(session, pid, 'proponent')
    if not starts_on:
        await turn_off(session, second, 'tasks')
    before = len(await alerts_for(session, second))
    switch_between_channels(
        monkeypatch,
        'alert_task_opened',
        second,
        'tasks',
        enabled=not starts_on,
        kind='task_opened',
    )

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    alerted = len(await alerts_for(session, second)) > before
    emailed = second.email in {e.recipient for e in await _emails(session)}
    assert (alerted, emailed) == (starts_on, starts_on)


@pytest.mark.asyncio
async def test_return_ignores_how_many_outsiders_turned_tasks_off(
    client, session, bracvam_user, return_email_settings
):
    """Spec 058: mais contas alheias do que os 65.535 parâmetros que uma
    consulta do PostgreSQL aceita."""
    del return_email_settings
    proponent, pid = await _submitted(client, session)
    # Em modo réplica a chave estrangeira não exige que as contas existam.
    await session.execute(text("SET session_replication_role = 'replica'"))
    await session.execute(
        text(
            'INSERT INTO notification_preferences '
            '(id, user_id, category, enabled) '
            "SELECT gen_random_uuid(), gen_random_uuid(), 'tasks', false "
            'FROM generate_series(1, 70000)'
        )
    )
    await session.execute(text("SET session_replication_role = 'origin'"))
    await session.commit()

    _triage_decides_return(client, pid, proponent, bracvam_user, None, {})

    assert [e.recipient for e in await _emails(session)] == [proponent.email]
