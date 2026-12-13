"""Avisos da conclusão do processo (Spec 057, research R8).

Cada aviso é conferido por quem recebe e pelo conteúdo. O e-mail fica na
fila `notifications`, com o conteúdo cifrado, que o teste abre com a chave
das `Settings` do canal falso.
"""

from collections import Counter
from datetime import datetime
from http import HTTPStatus

import pytest
from sqlalchemy import select

from pivma.infra.db.models import (
    Alert,
    Notification,
    ProcessInstance,
    RoleAssignmentInvite,
    User,
)
from pivma.infra.notifications.channels import FakeEmailChannel
from pivma.infra.notifications.crypto import decrypt_payload
from pivma.infra.notifications.renderers import get_renderer
from pivma.infra.notifications.worker import process_next
from tests.factories.adhoc_evaluation_factory import (
    participants_manager,
    revoke,
)
from tests.factories.collection_template_factory import authenticate
from tests.factories.conclusion_factory import (
    DELIBERATION,
    answer_clarification,
    cast,
    closed_evaluation,
    deliberate,
    ok,
    open_deliberation,
    request_clarification,
    timeline,
)
from tests.factories.notification_preference_factory import turn_off
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user

QUESTION = 'Qual foi o lote do reagente?'
ANSWER = 'Lote 42, sem desvio.'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest.fixture
def without_email(use_settings, no_email_channel):
    return use_settings(no_email_channel)


async def _alerts(session, ctx, kind):
    rows = await session.scalars(
        select(Alert).where(
            Alert.process_instance_id == ctx.process_id, Alert.kind == kind
        )
    )
    return rows.all()


async def _emails(session, ctx, kind):
    rows = await session.scalars(
        select(Notification).where(
            Notification.process_instance_id == ctx.process_id,
            Notification.kind == kind,
        )
    )
    return rows.all()


def _content(settings, notification) -> str:
    """Assunto e corpos do e-mail, num texto só."""
    payload = decrypt_payload(
        notification.payload_encrypted, settings.NOTIFICATION_ENCRYPTION_KEY
    )
    return '\n'.join(get_renderer(notification.kind)(payload))


# --- Deliberação ---


async def _deliberated(client, session):
    """Delibera um Grupo Gestor, com gente que não deve receber o aviso:
    um revogado, uma conta desativada e um convite pendente."""
    ctx = await open_deliberation(client, session)
    ctx.people = await cast(session, ctx)
    ctx.revoked = ctx.lab_users[1]
    await revoke(
        client,
        session,
        ctx,
        ctx.revoked,
        actor=await participants_manager(session),
        role_key='participating_laboratory',
    )
    ctx.deactivated = await _user(session)
    await grant_cargo(
        session,
        process_id=ctx.process_id,
        user=ctx.deactivated,
        role_key='sponsor',
    )
    ctx.deactivated.deleted_at = datetime(2026, 12, 10)
    ctx.invited = await _user(session)
    session.add(
        RoleAssignmentInvite(
            process_instance_id=ctx.process_id,
            role_key='collaborator',
            email=ctx.invited.email,
            token_hash='x' * 64,
            expires_at=datetime(2027, 12, 10),
            channel='link',
            status='pending',
        )
    )
    await session.commit()
    authenticate(client, ctx.group_manager)
    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)
    return ctx


def _participants(ctx) -> dict:
    """Quem deve receber: todo participante efetivo, menos quem deliberou."""
    people = {
        cargo: user
        for cargo, user in ctx.people.items()
        # Perfil global não é designação no processo.
        if cargo not in {'admin', 'bracvam', 'outsider', 'group_manager'}
    }
    others = [*ctx.evaluators, ctx.creator]
    return {user.id: user for user in [*people.values(), *others]}


@pytest.mark.asyncio
async def test_deliberation_warns_each_participant_once(
    client, session, email_invite_settings
):
    ctx = await _deliberated(client, session)

    alerts = await _alerts(session, ctx, 'final_deliberation_recorded')
    emails = await _emails(session, ctx, 'final_deliberation_email')

    expected = _participants(ctx)
    assert Counter(a.user_id for a in alerts) == Counter(expected.keys())
    assert Counter(e.recipient for e in emails) == Counter(
        user.email for user in expected.values()
    )


@pytest.mark.usefixtures('without_email')
@pytest.mark.asyncio
async def test_deliberation_without_email_sends_only_alerts(client, session):
    ctx = await open_deliberation(client, session)
    authenticate(client, ctx.group_manager)

    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)

    assert await _alerts(session, ctx, 'final_deliberation_recorded')
    assert await _emails(session, ctx, 'final_deliberation_email') == []


@pytest.mark.asyncio
async def test_deliberation_warnings_bring_only_the_verdict(
    client, session, email_invite_settings
):
    ctx = await open_deliberation(client, session)
    process = await session.get_one(ProcessInstance, ctx.process_id)
    authenticate(client, ctx.group_manager)
    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)

    alerts = await _alerts(session, ctx, 'final_deliberation_recorded')
    emails = await _emails(session, ctx, 'final_deliberation_email')

    expected = {
        'process_code': process.code,
        'process_title': process.title,
        'verdict': 'validated',
    }
    assert [a.params for a in alerts] == [expected] * len(alerts)
    for email in emails:
        content = _content(email_invite_settings, email)
        assert process.code in content
        assert 'Validado' in content
        for hidden in (
            DELIBERATION['justification'],
            DELIBERATION['recommendations'],
            ctx.group_manager.username,
            ctx.group_manager.full_name,
            'laudo.pdf',
        ):
            assert hidden not in content


# --- Pedidos de esclarecimento ---


async def _requested(client, session):
    ctx = await closed_evaluation(client, session)
    authenticate(client, ctx.group_manager)
    ctx.clarification = ok(
        request_clarification(
            client, ctx.process_id, ctx.lab_users[0], QUESTION
        ),
        HTTPStatus.CREATED,
    )
    return ctx


@pytest.mark.asyncio
async def test_request_warns_only_the_recipient(
    client, session, email_invite_settings
):
    ctx = await _requested(client, session)
    recipient = ctx.lab_users[0]

    alerts = await _alerts(session, ctx, 'clarification_requested')
    emails = await _emails(session, ctx, 'clarification_requested_email')

    assert [a.user_id for a in alerts] == [recipient.id]
    assert [e.recipient for e in emails] == [recipient.email]


@pytest.mark.usefixtures('without_email')
@pytest.mark.asyncio
async def test_request_without_email_sends_only_the_alert(client, session):
    ctx = await _requested(client, session)

    assert len(await _alerts(session, ctx, 'clarification_requested')) == 1
    assert await _emails(session, ctx, 'clarification_requested_email') == []


async def _answered(client, session, *, muted=False):
    """O Grupo Gestor tem duas pessoas; responde o laboratório 0.

    Com `muted`, o gestor que pediu desligou o andamento.
    """
    ctx = await _requested(client, session)
    ctx.colleague = await _user(session)
    await grant_cargo(
        session,
        process_id=ctx.process_id,
        user=ctx.colleague,
        role_key='group_manager',
    )
    if muted:
        await turn_off(session, ctx.group_manager, 'progress')
    authenticate(client, ctx.lab_users[0])
    ok(
        answer_clarification(
            client, ctx.process_id, ctx.clarification['id'], ANSWER
        )
    )
    return ctx


@pytest.mark.asyncio
async def test_answer_warns_the_group_manager(
    client, session, email_invite_settings
):
    ctx = await _answered(client, session)

    alerts = await _alerts(session, ctx, 'clarification_answered')
    emails = await _emails(session, ctx, 'clarification_requested_email')

    assert sorted(a.user_id for a in alerts) == sorted([
        ctx.group_manager.id,
        ctx.colleague.id,
    ])
    # Só o do pedido: a resposta não manda e-mail.
    assert [e.recipient for e in emails] == [ctx.lab_users[0].email]


@pytest.mark.asyncio
async def test_clarification_warnings_bring_only_the_process(
    client, session, email_invite_settings
):
    ctx = await _answered(client, session)
    process = await session.get_one(ProcessInstance, ctx.process_id)

    alerts = [
        *await _alerts(session, ctx, 'clarification_requested'),
        *await _alerts(session, ctx, 'clarification_answered'),
    ]
    [email] = await _emails(session, ctx, 'clarification_requested_email')

    expected = {'process_code': process.code, 'process_title': process.title}
    assert [a.params for a in alerts] == [expected] * len(alerts)
    content = _content(email_invite_settings, email)
    assert process.code in content
    for hidden in (
        QUESTION,
        ANSWER,
        ctx.group_manager.username,
        ctx.group_manager.full_name,
    ):
        assert hidden not in content


@pytest.mark.asyncio
async def test_email_event_hides_who_was_asked(
    client, session, email_invite_settings
):
    """O envio do e-mail do pedido não aparece na linha do tempo de quem não
    gere participantes: revelaria que houve um pedido."""
    ctx = await _requested(client, session)
    channel = FakeEmailChannel()
    while await process_next(session, channel, email_invite_settings):
        pass
    assert len(channel.sent) == 1

    for user in (*ctx.lab_users, ctx.evaluators[0], ctx.selector):
        authenticate(client, await session.get_one(User, user.id))
        types = {
            event['event_type'] for event in timeline(client, ctx.process_id)
        }
        assert 'NOTIFICATION_SENT' not in types


@pytest.mark.asyncio
async def test_email_is_not_sent_after_the_process_is_deleted(
    client, session, email_invite_settings
):
    """O e-mail traria código e título de um processo que a pessoa já não
    consegue abrir."""
    ctx = await _requested(client, session)
    authenticate(client, ctx.bracvam)
    deleted = client.delete(
        f'/processes/{ctx.process_id}',
        headers={'Origin': 'https://testserver'},
    )
    assert deleted.status_code == HTTPStatus.NO_CONTENT, deleted.text

    channel = FakeEmailChannel()
    while await process_next(session, channel, email_invite_settings):
        pass

    assert channel.sent == []
    [email] = await _emails(session, ctx, 'clarification_requested_email')
    assert (email.status, email.error_code) == (
        'cancelled',
        'process_deleted',
    )


# --- Preferências por categoria (Spec 058) ---


@pytest.mark.asyncio
async def test_request_email_ignores_the_choice(
    client, session, email_invite_settings
):
    ctx = await closed_evaluation(client, session)
    recipient = ctx.lab_users[0]
    await turn_off(session, recipient)
    authenticate(client, ctx.group_manager)

    ok(
        request_clarification(client, ctx.process_id, recipient),
        HTTPStatus.CREATED,
    )

    [email] = await _emails(session, ctx, 'clarification_requested_email')
    assert email.recipient == recipient.email


@pytest.mark.asyncio
async def test_deliberation_email_ignores_the_choice(
    client, session, email_invite_settings
):
    ctx = await open_deliberation(client, session)
    await turn_off(session, ctx.lab_users[0])
    authenticate(client, ctx.group_manager)

    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)

    emails = await _emails(session, ctx, 'final_deliberation_email')
    recipients = [email.recipient for email in emails]
    assert recipients.count(ctx.lab_users[0].email) == 1


@pytest.mark.asyncio
async def test_answer_follows_progress(client, session):
    ctx = await _answered(client, session, muted=True)

    alerts = await _alerts(session, ctx, 'clarification_answered')

    assert [alert.user_id for alert in alerts] == [ctx.colleague.id]
