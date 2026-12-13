"""Spec 040 — e-mail ao laboratório quando o Grupo de Seleção decide."""

from http import HTTPStatus

import pytest
from sqlalchemy import func, select

from pivma.infra.db.models import Notification, User
from pivma.infra.notifications.channels import FakeEmailChannel
from pivma.infra.notifications.worker import process_next
from tests.api.routers.test_rbac_router import authenticate
from tests.api.routers.test_sample_nonconformity_router import nc_url
from tests.api.routers.test_sample_receipt_router import (
    ORIGIN,
    lab_ready,
    register,
)
from tests.factories.alert_factory import alerts_for
from tests.factories.notification_preference_factory import (
    switch_between_channels,
    turn_off,
)
from tests.factories.sample_factory import assign_lab

DECISION_EMAIL = 'sample_receipt_decision_email'
GUIDANCE = 'Descarte o frasco antigo como resíduo químico.'
JUSTIFICATION = 'Segredo do Grupo de Seleção.'


async def _decided(
    session, client, decision='resend', muted=None, prepare=None
):
    """Lab 0 com dois analistas registra um frasco avariado; Ricardo decide.

    Com `muted`, o segundo analista desliga essa categoria de aviso.
    `prepare` recebe esse analista antes da decisão.
    """
    ctx = await lab_ready(session, client)
    assignment = await assign_lab(session, ctx.process_id, ctx.labs[0])
    ctx.second_analyst = await session.get(User, assignment.user_id)
    if muted is not None:
        await turn_off(session, ctx.second_analyst, muted)
    if prepare is not None:
        prepare(ctx.second_analyst)
    response = register(
        client, ctx.process_id, ctx.codes[0], package_state='damaged'
    )
    assert response.status_code == HTTPStatus.CREATED, response.text
    authenticate(client, ctx.selector)
    [item] = client.get(nc_url(ctx.process_id)).json()['data']
    response = client.post(
        nc_url(ctx.process_id, f'/{item["id"]}/decision'),
        json={
            'decision': decision,
            'justification': JUSTIFICATION,
            'lab_guidance': GUIDANCE,
        },
        headers=ORIGIN,
    )
    assert response.status_code == HTTPStatus.OK, response.text
    ctx.decided = response.json()
    return ctx


async def _decision_emails(session):
    return list(
        await session.scalars(
            select(Notification).where(Notification.kind == DECISION_EMAIL)
        )
    )


@pytest.mark.asyncio
async def test_one_email_per_lab_analyst_with_status_and_guidance(
    session, client, email_invite_settings
):
    ctx = await _decided(session, client)
    channel = FakeEmailChannel()

    queued = await _decision_emails(session)
    while await process_next(session, channel, email_invite_settings):
        pass

    assert {n.recipient for n in queued} == {
        ctx.lab_users[0].email,
        ctx.second_analyst.email,
    }
    analysts = {ctx.lab_users[0].email, ctx.second_analyst.email}
    sent = [m for m in channel.sent if m.to in analysts]
    assert len(sent) == 2  # noqa: PLR2004
    for body in (sent[0].text, sent[0].html):
        assert ctx.codes[0] in body
        assert ctx.labs[0].name in body
        assert 'substituído' in body
        assert GUIDANCE in body
        assert JUSTIFICATION not in body
        assert ctx.decided['replacement_code'] not in body
        for substance in ctx.substances:
            assert substance['chemical_name'] not in body
            assert substance['cas_number'] not in body
            assert substance['reference_classification'] not in body


@pytest.mark.asyncio
async def test_other_lab_and_selection_group_get_no_decision_email(
    session, client, email_invite_settings
):
    ctx = await _decided(session, client, decision='accept_with_caveat')

    recipients = {n.recipient for n in await _decision_emails(session)}

    assert ctx.lab_users[1].email not in recipients
    assert ctx.selector.email not in recipients


@pytest.mark.asyncio
async def test_without_email_channel_decision_is_saved_and_nothing_queued(
    session, client
):
    ctx = await _decided(session, client, decision='accept_with_caveat')

    queued = await session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.kind == DECISION_EMAIL)
    )

    assert queued == 0
    assert ctx.decided['status'] == 'RESOLVED'
    assert ctx.decided['lab_guidance'] == GUIDANCE


@pytest.mark.parametrize(
    ('category', 'second_receives'), [('bench', False), ('tasks', True)]
)
@pytest.mark.asyncio
async def test_decision_email_follows_bench(
    session, client, email_invite_settings, category, second_receives
):
    """Spec 058: a decisão é de bancada, e não de tarefas."""
    ctx = await _decided(session, client, muted=category)

    recipients = {n.recipient for n in await _decision_emails(session)}

    expected = {ctx.lab_users[0].email}
    if second_receives:
        expected.add(ctx.second_analyst.email)
    assert recipients == expected


@pytest.mark.parametrize(
    'starts_on', [True, False], ids=['turned_off', 'turned_on']
)
@pytest.mark.asyncio
async def test_choice_switched_midway_keeps_alert_and_email_together(
    session, client, email_invite_settings, monkeypatch, starts_on
):
    """Spec 058: a decisão usa a mesma escolha nos dois canais."""
    kind = 'sample_nonconformity_decided'

    def switch(analyst):
        switch_between_channels(
            monkeypatch,
            'alert_process',
            analyst,
            'bench',
            enabled=not starts_on,
            kind=kind,
        )

    ctx = await _decided(
        session, client, muted=None if starts_on else 'bench', prepare=switch
    )

    analyst = ctx.second_analyst
    alerted = bool(await alerts_for(session, analyst, kind))
    emailed = analyst.email in {
        n.recipient for n in await _decision_emails(session)
    }
    assert (alerted, emailed) == (starts_on, starts_on)
