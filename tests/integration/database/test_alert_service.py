"""Gravação de alerts na sessão da operação (Spec 047, base)."""

from datetime import datetime

import pytest
from sqlalchemy import select

from pivma.core.services.notifications import alerts as alert_service
from pivma.core.services.notifications.preferences import email_recipients
from pivma.infra.db.models import (
    Alert,
    AuditEvent,
    NotificationPreference,
    User,
)
from tests.factories.alert_factory import make_process, make_user
from tests.factories.notification_preference_factory import turn_off


async def _add(  # noqa: PLR0913, PLR0917
    session,
    process,
    user_ids,
    actor_id=None,
    kind=alert_service.SUBMISSION_STATUS_CHANGED,
    wants=None,
):
    await alert_service.add_alerts(
        session,
        kind=kind,
        user_ids=user_ids,
        process_id=process.id,
        target_type=alert_service.TARGET_PROCESS,
        params={'process_code': process.code, 'status': 'approved'},
        actor_id=actor_id,
        wants=wants,
    )


async def _alerts(session, process):
    return (
        await session.scalars(
            select(Alert).where(Alert.process_instance_id == process.id)
        )
    ).all()


@pytest.mark.asyncio
async def test_same_user_twice_gets_one_alert(session):
    """FR-005."""
    process = await make_process(session)
    user = await make_user(session)

    await _add(session, process, [user.id, user.id])
    await session.commit()

    assert [a.user_id for a in await _alerts(session, process)] == [user.id]


@pytest.mark.asyncio
async def test_actor_does_not_get_alert(session):
    """FR-006."""
    process = await make_process(session)
    actor = await make_user(session)
    other = await make_user(session)

    await _add(session, process, [actor.id, other.id], actor_id=actor.id)
    await session.commit()

    assert [a.user_id for a in await _alerts(session, process)] == [other.id]


@pytest.mark.asyncio
async def test_deactivated_user_does_not_get_alert(session):
    """FR-004, research R7."""
    process = await make_process(session)
    active = await make_user(session)
    deactivated = await make_user(session)
    deactivated.deleted_at = datetime(2026, 11, 1)
    await session.commit()

    await _add(session, process, [active.id, deactivated.id])
    await session.commit()

    assert [a.user_id for a in await _alerts(session, process)] == [active.id]


@pytest.mark.asyncio
async def test_rollback_leaves_no_alert(session):
    """FR-003, SC-004: o alert vive e morre com a operação."""
    process = await make_process(session)
    user = await make_user(session)

    process_id = process.id
    await _add(session, process, [user.id])
    await session.rollback()

    remaining = await session.scalars(
        select(Alert).where(Alert.process_instance_id == process_id)
    )
    assert remaining.all() == []


@pytest.mark.asyncio
async def test_created_by_is_actor_or_null(session):
    """Research R11."""
    process = await make_process(session)
    actor = await make_user(session)
    first = await make_user(session)
    second = await make_user(session)

    await _add(session, process, [first.id], actor_id=actor.id)
    await _add(session, process, [second.id], actor_id=None)
    await session.commit()

    by_user = {
        a.user_id: a.created_by for a in await _alerts(session, process)
    }
    assert by_user == {first.id: actor.id, second.id: None}


# --- Preferências por categoria (Spec 058) ---

CATEGORY_OF_OPTIONAL_KIND = {
    'task_opened': 'tasks',
    'submission_status_changed': 'progress',
    'structure_approved': 'progress',
    'process_withdrawn': 'progress',
    'adhoc_evaluation_closed': 'progress',
    'clarification_answered': 'progress',
    'laboratory_run_completed': 'bench',
    'laboratory_run_waived': 'bench',
    'sample_nonconformity_decided': 'bench',
}


async def _recipients(session, process, users, kind):
    """Quem recebe, entre `users`, um alert do tipo."""
    await _add(session, process, [user.id for user in users], kind=kind)
    await session.commit()
    return {alert.user_id for alert in await _alerts(session, process)}


@pytest.mark.parametrize(
    ('kind', 'category'), CATEGORY_OF_OPTIONAL_KIND.items()
)
@pytest.mark.asyncio
async def test_category_off_stops_the_alert(session, kind, category):
    process = await make_process(session)
    user = await make_user(session)
    colleague = await make_user(session)
    await turn_off(session, user, category)

    received = await _recipients(session, process, [user, colleague], kind)

    assert received == {colleague.id}


@pytest.mark.parametrize(
    ('kind', 'off'),
    [
        ('task_opened', ['progress', 'bench']),
        ('structure_approved', ['tasks', 'bench']),
        ('laboratory_run_completed', ['tasks', 'progress']),
    ],
)
@pytest.mark.asyncio
async def test_other_categories_off_keep_the_alert(session, kind, off):
    process = await make_process(session)
    user = await make_user(session)
    await turn_off(session, user, *off)

    assert await _recipients(session, process, [user], kind) == {user.id}


@pytest.mark.asyncio
async def test_past_choice_keeps_the_alert(session):
    process = await make_process(session)
    user = await make_user(session)
    await turn_off(session, user, 'tasks')
    preference = await session.scalar(select(NotificationPreference))
    preference.set_deletion_audit(user.id)
    await session.commit()

    received = await _recipients(session, process, [user], 'task_opened')

    assert received == {user.id}


@pytest.mark.asyncio
async def test_everyone_off_creates_no_alert(session):
    process = await make_process(session)
    user = await make_user(session)
    await turn_off(session, user, 'tasks')

    assert await _recipients(session, process, [user], 'task_opened') == set()


@pytest.mark.asyncio
async def test_stopped_alert_records_no_timeline_event(session):
    """FR-010. Consulta o banco, porque prova uma ausência."""
    process = await make_process(session)
    user = await make_user(session)
    await turn_off(session, user, 'tasks')

    await _recipients(session, process, [user], 'task_opened')

    events = await session.scalars(
        select(AuditEvent).where(AuditEvent.process_instance_id == process.id)
    )
    assert events.all() == []


@pytest.mark.parametrize(
    'kind',
    [
        'clarification_requested',
        'final_deliberation_recorded',
        'assignment_created',
        'assignment_revoked',
        'assignment_effectiveness_changed',
    ],
)
@pytest.mark.asyncio
async def test_mandatory_alert_ignores_the_choice(session, kind):
    process = await make_process(session)
    user = await make_user(session)
    await turn_off(session, user)

    assert await _recipients(session, process, [user], kind) == {user.id}


@pytest.mark.asyncio
async def test_who_gets_only_the_alert_keeps_the_own_choice(session):
    """A escolha lida para o e-mail não decide por quem só recebe alert."""
    process = await make_process(session)
    emailed = await make_user(session)
    muted = await make_user(session)
    listening = await make_user(session)
    await turn_off(session, muted, 'tasks')
    emails, wants = await email_recipients(
        session,
        'tasks',
        select(User.id, User.email).where(User.id == emailed.id),
    )

    await _add(
        session,
        process,
        [emailed.id, muted.id, listening.id],
        kind='task_opened',
        wants=wants,
    )
    await session.commit()

    received = {alert.user_id for alert in await _alerts(session, process)}
    assert emails == [emailed.email]
    assert received == {emailed.id, listening.id}
