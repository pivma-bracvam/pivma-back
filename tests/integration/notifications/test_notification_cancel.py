"""Spec 036 — cancelamento de envios pendentes por objeto (research R6)."""

from uuid import uuid4

import pytest

from pivma.infra.notifications.channels import PermanentDeliveryError
from pivma.infra.notifications.outbox import (
    cancel_pending_notifications,
    cancel_process_notifications,
    enqueue_notification,
)
from pivma.infra.notifications.worker import process_next
from tests.factories.process_retirement_factory import (
    ProcessRetirementFactory,
)
from tests.factories.sample_factory import _user


async def _enqueue(session, settings, kind, subject, process_id=None):
    notification = await enqueue_notification(
        session,
        settings,
        kind=kind,
        channel='email',
        recipient='ana@exemplo.org',
        payload={'subject': 'Olá', 'body': 'x'},
        actor_id=None,
        subject=subject,
        process_instance_id=process_id,
    )
    await session.commit()
    return notification


@pytest.mark.asyncio
async def test_cancel_only_affects_pending_notifications_of_the_subject(
    session, notification_settings, fake_email_channel, echo_kind
):
    target = ('role_assignment_invite', uuid4())
    other = ('role_assignment_invite', uuid4())
    finished = await _enqueue(
        session, notification_settings, echo_kind, target
    )
    fake_email_channel.failures.append(
        PermanentDeliveryError('smtp_permanent', '550')
    )
    await process_next(session, fake_email_channel, notification_settings)
    pending = await _enqueue(session, notification_settings, echo_kind, target)
    untouched = await _enqueue(
        session, notification_settings, echo_kind, other
    )

    cancelled = await cancel_pending_notifications(
        session, subject=target, reason='cancelled_resent', actor_id=None
    )
    await session.commit()

    assert cancelled == 1
    for item in (finished, pending, untouched):
        await session.refresh(item)
    assert pending.status == 'CANCELLED'
    assert pending.error_code == 'cancelled_resent'
    assert pending.payload_encrypted is None
    assert pending.finished_at is not None
    assert finished.status == 'FAILED'
    assert finished.error_code == 'smtp_permanent'
    assert untouched.status == 'PENDING'
    assert untouched.payload_encrypted is not None


@pytest.mark.asyncio
async def test_cancel_of_a_process_reaches_every_subject_of_it_only(
    session, notification_settings, echo_kind
):
    factory = ProcessRetirementFactory(session)
    deleted = await factory.draft(await _user(session))
    other = await factory.draft(await _user(session))
    designation, invite, elsewhere = [
        await _enqueue(
            session,
            notification_settings,
            echo_kind,
            (subject, uuid4()),
            process.id,
        )
        for subject, process in (
            ('participant_assignment', deleted),
            ('role_assignment_invite', deleted),
            ('participant_assignment', other),
        )
    ]

    cancelled = await cancel_process_notifications(
        session,
        process_id=deleted.id,
        reason='process_deleted',
        actor_id=None,
    )
    await session.commit()

    assert cancelled == len([designation, invite])
    for item in (designation, invite, elsewhere):
        await session.refresh(item)
    for item in (designation, invite):
        assert (item.status, item.error_code) == (
            'CANCELLED',
            'process_deleted',
        )
        assert item.payload_encrypted is None
    assert elsewhere.status == 'PENDING'
