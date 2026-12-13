"""Envio de e-mail e escritas do mesmo processo (Spec 057, FR-017).

O worker trava o envio e grava um evento no processo; a exclusão do
processo e a revogação de um parecerista travam o processo e cancelam o
envio. Os testes forçam a ordem: o canal falso segura a entrega até a outra
transação esperar por uma trava, vista em `pg_stat_activity`. Os dados ficam
confirmados fora da transação do teste, e todas as tabelas são esvaziadas ao
final.
"""

import asyncio
import time
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.api.routers.governance.participants import revoke_participant
from pivma.core.services.governance.participants import ASSIGNMENT_SUBJECT
from pivma.core.services.processes.processes import delete_process
from pivma.core.services.submission.return_review import RETURN_REVIEW_KEY
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    AuditEvent,
    Notification,
    ProcessInstance,
    User,
)
from pivma.infra.notifications.channels import (
    FakeEmailChannel,
    TemporaryDeliveryError,
)
from pivma.infra.notifications.outbox import enqueue_notification
from pivma.infra.notifications.renderers import (
    ASSIGNMENT_EMAIL,
    SUBMISSION_RETURNED_EMAIL,
)
from pivma.infra.notifications.worker import process_next
from tests.api.routers.test_sample_receipt_concurrency import (
    _truncate,  # noqa: PLC2701
)
from tests.conftest import email_settings
from tests.factories.adhoc_evaluation_factory import participants_manager
from tests.factories.participant_factory import grant_cargo
from tests.factories.process_retirement_factory import ProcessRetirementFactory
from tests.factories.sample_factory import _user

LOCK_WAIT_LIMIT_SECONDS = 5
WAITING_FOR_LOCK = text(
    'SELECT count(*) FROM pg_stat_activity '
    "WHERE wait_event_type = 'Lock' AND datname = current_database()"
)


class HeldChannel(FakeEmailChannel):
    """Canal falso que segura a entrega até o teste liberar."""

    def __init__(self, failures=()):
        super().__init__(failures=list(failures))
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, message):
        self.entered.set()
        await self.release.wait()
        await super().send(message)


async def _wait_until(condition) -> None:
    deadline = time.monotonic() + LOCK_WAIT_LIMIT_SECONDS
    while time.monotonic() < deadline:
        if await condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError('A condição esperada não aconteceu.')


async def _someone_waits(engine) -> None:
    async def waiting():
        async with engine.connect() as connection:
            return await connection.scalar(WAITING_FOR_LOCK)

    await _wait_until(waiting)


async def _email(session, settings, ctx, kind, subject, **payload):
    notification = await enqueue_notification(
        session,
        settings,
        kind=kind,
        channel='email',
        recipient='ana@exemplo.org',
        payload={
            'process_code': 'VAL-1',
            'process_title': 'Método',
            **payload,
        },
        actor_id=None,
        subject=subject,
        process_instance_id=ctx.process_id,
    )
    await session.commit()
    return notification.id


async def _returned_process(session, settings) -> SimpleNamespace:
    """Proposta devolvida com o e-mail da devolução na fila."""
    owner = await _user(session)
    process = await ProcessRetirementFactory(session).draft(owner)
    ctx = SimpleNamespace(process_id=process.id)
    activity_id = await session.scalar(
        select(ActivityInstance.id).where(
            ActivityInstance.process_instance_id == process.id,
            ActivityInstance.key == RETURN_REVIEW_KEY,
        )
    )
    run = ActivityRun(
        activity_instance_id=activity_id,
        run_number=1,
        status='IN_PROGRESS',
        execution_reason='TRIAGE',
    )
    session.add(run)
    await session.flush()
    ctx.notification_id = await _email(
        session,
        settings,
        ctx,
        SUBMISSION_RETURNED_EMAIL,
        (RETURN_REVIEW_KEY, run.id),
        source='TRIAGE',
        due_date=None,
    )

    async def act(other):
        await delete_process(other, process.id, owner.id)
        await other.commit()

    ctx.act = act
    return ctx


async def _designated_evaluator(session, settings) -> SimpleNamespace:
    """Parecerista designado com o e-mail da designação na fila."""
    process = await ProcessRetirementFactory(session).draft(
        await _user(session)
    )
    ctx = SimpleNamespace(process_id=process.id)
    assignment = await grant_cargo(
        session,
        process_id=process.id,
        user=await _user(session),
        role_key='adhoc_evaluator',
    )
    manager = await participants_manager(session)
    ctx.notification_id = await _email(
        session,
        settings,
        ctx,
        ASSIGNMENT_EMAIL,
        (ASSIGNMENT_SUBJECT, assignment.id),
        role_key='adhoc_evaluator',
        laboratory_name=None,
    )

    async def act(other):
        await revoke_participant(
            process.id,
            assignment.id,
            other,
            await other.get(User, manager.id),
            None,
        )

    ctx.act = act
    return ctx


CASES = pytest.mark.parametrize(
    'prepare',
    [_returned_process, _designated_evaluator],
    ids=['process_deletion', 'evaluator_revocation'],
)


@pytest.fixture
def settings():
    return email_settings()


@pytest_asyncio.fixture
async def committed(engine):
    """Sessão que confirma de verdade; esvazia as tabelas ao final."""
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await _truncate(engine)


async def _send(engine, channel, settings):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return await process_next(session, channel, settings)


async def _act(engine, ctx):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await ctx.act(session)


async def _send_while_acting(engine, ctx, channel, settings):
    """O worker segura a entrega, a ação espera a trava e o canal libera."""
    worker = asyncio.create_task(_send(engine, channel, settings))
    await channel.entered.wait()
    action = asyncio.create_task(_act(engine, ctx))
    await _someone_waits(engine)
    channel.release.set()
    return await asyncio.gather(worker, action, return_exceptions=True)


async def _status(engine, ctx) -> str:
    async with AsyncSession(engine) as session:
        return await session.scalar(
            select(Notification.status).where(
                Notification.id == ctx.notification_id
            )
        )


async def _events(engine, ctx, event_type) -> list:
    async with AsyncSession(engine) as session:
        return list(
            await session.scalars(
                select(AuditEvent)
                .where(
                    AuditEvent.process_instance_id == ctx.process_id,
                    AuditEvent.event_type == event_type,
                )
                .execution_options(skip_soft_delete_filter=True)
            )
        )


@CASES
@pytest.mark.asyncio
async def test_action_during_the_delivery_never_deadlocks(
    engine, committed, settings, prepare
):
    """A entrega já começou: o e-mail sai, e a ação conclui depois dela."""
    ctx = await prepare(committed, settings)

    results = await _send_while_acting(engine, ctx, HeldChannel(), settings)

    assert [r for r in results if isinstance(r, BaseException)] == []
    assert await _status(engine, ctx) == 'SENT'
    assert len(await _events(engine, ctx, 'NOTIFICATION_SENT')) == 1


@CASES
@pytest.mark.asyncio
async def test_action_before_the_delivery_cancels_the_email(
    engine, committed, settings, prepare
):
    ctx = await prepare(committed, settings)
    channel = FakeEmailChannel()

    await _act(engine, ctx)

    assert await _status(engine, ctx) == 'CANCELLED'
    assert await _send(engine, channel, settings) is False
    assert channel.sent == []


@CASES
@pytest.mark.asyncio
async def test_temporary_failure_during_the_action_leaves_nothing_pending(
    engine, committed, settings, prepare
):
    ctx = await prepare(committed, settings)
    channel = HeldChannel([TemporaryDeliveryError('connection', 'refused')])

    results = await _send_while_acting(engine, ctx, channel, settings)

    assert [r for r in results if isinstance(r, BaseException)] == []
    assert await _status(engine, ctx) == 'CANCELLED'


@pytest.mark.asyncio
async def test_email_is_sent_without_waiting_for_the_process(
    engine, committed, settings
):
    """Outra transação segura o processo: o envio fica `sent` na hora, e o
    evento entra quando ela termina."""
    ctx = await _designated_evaluator(committed, settings)

    async def sent():
        return await _status(engine, ctx) == 'SENT'

    async with AsyncSession(engine) as holder:
        await holder.execute(
            select(ProcessInstance.id)
            .where(ProcessInstance.id == ctx.process_id)
            .with_for_update()
        )
        worker = asyncio.create_task(
            _send(engine, FakeEmailChannel(), settings)
        )
        await _wait_until(sent)
        assert await _events(engine, ctx, 'NOTIFICATION_SENT') == []
        await holder.rollback()
    await worker

    assert len(await _events(engine, ctx, 'NOTIFICATION_SENT')) == 1
