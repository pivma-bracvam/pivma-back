# ruff: noqa: PLR2004

"""Spec 028 — gestão de convite (criar, listar, reenviar, revogar).

Reaproveita os fixtures de processo já usados pelos testes de participantes
(Spec 006), inclusive `_process_in_planning_phase` (processo real na Fase 2
via API, Spec 017/028).
"""

from datetime import datetime
from http import HTTPStatus
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from pivma.infra.db.models import (
    Alert,
    Assignment,
    AuditEvent,
    Notification,
    ProcessInstance,
    User,
)
from tests.api.routers.test_participant_router import (
    ORIGIN,
    _process_in_planning_phase,
    authenticate,
    create_participant,
    create_process,
    grant_participants_management,
    process_records,
)
from tests.factories.institutional_factory import (
    InstitutionFactory,
    LaboratoryFactory,
)
from tests.factories.notification_preference_factory import turn_off
from tests.factories.user_factory import UserFactory


def create_invite(  # noqa: PLR0913, PLR0917
    client, process_id, email, role_key, laboratory_id=None, channel=None
):
    payload = {'email': email, 'role_key': role_key}
    if laboratory_id is not None:
        payload['laboratory_id'] = str(laboratory_id)
    if channel is not None:
        payload['channel'] = channel
    return client.post(
        f'/processes/{process_id}/participants/invites',
        headers=ORIGIN,
        json=payload,
    )


def list_invites(client, process_id):
    return client.get(f'/processes/{process_id}/participants/invites')


def resend_invite_req(client, process_id, invite_id):
    return client.post(
        f'/processes/{process_id}/participants/invites/{invite_id}/resend',
        headers=ORIGIN,
    )


def revoke_invite_req(client, process_id, invite_id):
    return client.post(
        f'/processes/{process_id}/participants/invites/{invite_id}/revoke',
        headers=ORIGIN,
    )


# --- U-I: já cobertos em tests/unit/schemas/test_invite_schemas.py ---
# --- A-I: criação/listagem ---


@pytest.mark.asyncio
async def test_authorized_person_creates_invite_and_receives_token(
    client, session, bracvam_user
):
    """A-I01: cria convite e recebe 201 com token bruto só nesta resposta."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    resp = create_invite(
        client, process_id, 'patrocinador@exemplo.org', 'sponsor'
    )
    assert resp.status_code == HTTPStatus.CREATED
    body = resp.json()
    assert 'token' in body
    assert len(body['token']) >= 32
    assert body['status'] == 'PENDING'
    assert body['email'] == 'patrocinador@exemplo.org'

    list_resp = list_invites(client, process_id)
    for item in list_resp.json()['data']:
        assert 'token' not in item


@pytest.mark.asyncio
async def test_unauthorized_person_denied_creating_invite(
    client, session, bracvam_user
):
    """A-I02: sem autorização para o papel, 403 ao criar."""
    process_id, _proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    stranger = UserFactory()
    session.add(stranger)
    await session.commit()
    authenticate(client, stranger)

    resp = create_invite(client, process_id, 'x@exemplo.org', 'statistician')
    assert resp.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_second_pending_invite_same_target_is_rejected(
    client, session, bracvam_user
):
    """A-I03: segundo convite pendente para (processo, papel, e-mail) → 409."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    first = create_invite(client, process_id, 'dup@exemplo.org', 'sponsor')
    assert first.status_code == HTTPStatus.CREATED
    second = create_invite(client, process_id, 'dup@exemplo.org', 'sponsor')
    assert second.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_laboratory_role_invite_without_laboratory_id_is_422(
    client, session, bracvam_user
):
    """A-I04: convite de papel laboratorial sem laboratory_id → 422."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    resp = create_invite(
        client, process_id, 'lab@exemplo.org', 'lead_laboratory'
    )
    assert resp.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_invite_with_display_name_in_email_is_422(
    client, session, bracvam_user
):
    """Spec 052, R12: o convite não grava um e-mail que nunca bateria com a
    conta, e nada fica registrado."""
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    before = await process_records(session, process_id)

    resp = create_invite(
        client, process_id, 'Maria Silva <maria@exemplo.org>', 'sponsor'
    )

    assert resp.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert [f['field'] for f in resp.json()['detail']['fields']] == ['email']
    assert await process_records(session, process_id) == before


@pytest.mark.asyncio
async def test_create_invite_on_deleted_process_is_conflict(client, session):
    """A-I05: processo excluído logicamente rejeita criação de convite."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    await grant_participants_management(session, user)
    process = await create_process(session)
    process.deleted_at = datetime.utcnow()
    await session.commit()
    authenticate(client, user)

    resp = create_invite(client, process.id, 'a@exemplo.org', 'statistician')
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_listing_filters_by_per_role_authorization(
    client, session, bracvam_user
):
    """A-I06: listagem retorna só convites que o usuário gere."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    create_invite(client, process_id, 'a@exemplo.org', 'sponsor')
    create_invite(client, process_id, 'b@exemplo.org', 'adhoc_evaluator')

    # O Proponente não gere cargos e não vê convite nenhum.
    authenticate(client, proponente)
    resp = list_invites(client, process_id)
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()['data'] == []

    # BraCVAM (autorização global) enxerga os dois.
    authenticate(client, bracvam_user)
    resp = list_invites(client, process_id)
    roles_seen = {item['role_key'] for item in resp.json()['data']}
    assert roles_seen == {'sponsor', 'adhoc_evaluator'}


# --- A-N: reenvio/revogação (User Story 3) ---


@pytest.mark.asyncio
async def test_resend_generates_new_token_and_expiry(
    client, session, bracvam_user
):
    """A-N01: reenvio gera novo token, novo prazo, 200."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'r@exemplo.org', 'sponsor')
    invite_id = created.json()['id']
    original_token = created.json()['token']

    resp = resend_invite_req(client, process_id, invite_id)
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()['token'] != original_token


@pytest.mark.asyncio
async def test_previous_token_returns_404_after_resend(
    client, session, bracvam_user
):
    """A-N02: token anterior ao reenvio deixa de funcionar."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'r2@exemplo.org', 'sponsor')
    invite_id = created.json()['id']
    original_token = created.json()['token']

    resend_invite_req(client, process_id, invite_id)

    resp = client.get(f'/invites/{original_token}')
    assert resp.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_resend_of_accepted_invite_is_conflict(
    client, session, bracvam_user
):
    """A-N03: reenvio de convite já aceito → 409."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'r3@exemplo.org', 'sponsor')
    invite_id = created.json()['id']
    token = created.json()['token']

    accepted_user = UserFactory(email='r3@exemplo.org')
    session.add(accepted_user)
    await session.commit()
    authenticate(client, accepted_user)
    client.post(f'/invites/{token}/accept', headers=ORIGIN)

    authenticate(client, bracvam_user)
    resp = resend_invite_req(client, process_id, invite_id)
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_resend_after_activity_closed_is_conflict(
    client, session, bracvam_user
):
    """A-N04: reenvio depois que a etapa já se encerrou → 409.

    Cenário alcançável: a etapa fecha por designação direta *antes* de
    qualquer convite existir (FR-016, zero convites pendentes); um convite
    "tardio" criado depois para o mesmo papel (sem titularidade única,
    FR-019, ainda é aceito na criação) fica `pending` mesmo com a etapa já
    `COMPLETED` — reenviá-lo é que passa a ser rejeitado (FR-012).
    """
    from tests.api.routers.test_participant_router import (  # noqa: PLC0415
        create_participant,
    )

    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    other_target = UserFactory()
    session.add(other_target)
    await session.commit()
    designate_resp = create_participant(
        client, process_id, other_target.id, 'sponsor'
    )
    assert designate_resp.status_code == HTTPStatus.CREATED

    created = create_invite(client, process_id, 'r4@exemplo.org', 'sponsor')
    assert created.status_code == HTTPStatus.CREATED
    invite_id = created.json()['id']

    resp = resend_invite_req(client, process_id, invite_id)
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_revoke_marks_invite_revoked(client, session, bracvam_user):
    """A-N05: revogação marca status='REVOKED' e recebe 200."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'r5@exemplo.org', 'sponsor')
    invite_id = created.json()['id']

    resp = revoke_invite_req(client, process_id, invite_id)
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()['status'] == 'REVOKED'


@pytest.mark.asyncio
async def test_accept_and_revoke_pending_sibling_closes_activity(
    client, session, bracvam_user
):
    """A-N06: aceitar um convite e revogar o outro pendente fecha a etapa.

    `adhoc_evaluator` (linhas 7-8 da matriz) só desbloqueia depois que
    `group_manager` fecha (Sequência de Preenchimento) — designa isso
    primeiro.
    """
    from tests.api.routers.test_participant_router import (  # noqa: PLC0415
        create_participant,
    )

    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )

    gestor = UserFactory()
    session.add(gestor)
    await session.commit()
    authenticate(client, bracvam_user)
    gestor_resp = create_participant(
        client, process_id, gestor.id, 'group_manager'
    )
    assert gestor_resp.status_code == HTTPStatus.CREATED

    authenticate(client, bracvam_user)
    first = create_invite(
        client, process_id, 'sib1@exemplo.org', 'adhoc_evaluator'
    )
    second = create_invite(
        client, process_id, 'sib2@exemplo.org', 'adhoc_evaluator'
    )
    assert first.status_code == HTTPStatus.CREATED
    assert second.status_code == HTTPStatus.CREATED

    accepted_user = UserFactory(email='sib1@exemplo.org')
    session.add(accepted_user)
    await session.commit()
    authenticate(client, accepted_user)
    accept_resp = client.post(
        f'/invites/{first.json()["token"]}/accept', headers=ORIGIN
    )
    assert accept_resp.status_code == HTTPStatus.OK

    # Spec 030: a atividade é do cargo `bracvam`; o convidado não a vê.
    authenticate(client, bracvam_user)
    tasks_before = client.get(
        '/tasks', params={'process_id': process_id}
    ).json()['data']
    title = 'Definir Especialistas Temáticos (Comitê ADHOC)'
    before = [t for t in tasks_before if t['title'] == title]
    assert before
    assert before[0]['status'] != 'COMPLETED'

    revoke_resp = revoke_invite_req(client, process_id, second.json()['id'])
    assert revoke_resp.status_code == HTTPStatus.OK

    tasks_after = client.get(
        '/tasks', params={'process_id': process_id}
    ).json()['data']
    after = [t for t in tasks_after if t['title'] == title]
    assert after
    assert after[0]['status'] == 'COMPLETED'


@pytest.mark.asyncio
async def test_unauthorized_person_denied_resend_and_revoke(
    client, session, bracvam_user
):
    """A-N07: sem autorização para o papel, 403 ao reenviar/revogar."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'n7@exemplo.org', 'sponsor')
    invite_id = created.json()['id']

    stranger = UserFactory()
    session.add(stranger)
    await session.commit()
    authenticate(client, stranger)

    assert (
        resend_invite_req(client, process_id, invite_id).status_code
        == HTTPStatus.FORBIDDEN
    )
    assert (
        revoke_invite_req(client, process_id, invite_id).status_code
        == HTTPStatus.FORBIDDEN
    )


@pytest.mark.asyncio
async def test_resend_and_revoke_without_trusted_origin_are_forbidden(
    client, session, bracvam_user
):
    """A-N08: sem Origin confiável, 403 ao reenviar/revogar."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'n8@exemplo.org', 'sponsor')
    invite_id = created.json()['id']

    resend_resp = client.post(
        f'/processes/{process_id}/participants/invites/{invite_id}/resend'
    )
    revoke_resp = client.post(
        f'/processes/{process_id}/participants/invites/{invite_id}/revoke'
    )
    assert resend_resp.status_code == HTTPStatus.FORBIDDEN
    assert revoke_resp.status_code == HTTPStatus.FORBIDDEN


# --- Spec 036: convite por e-mail (US1) ---


async def _notifications_of(session, invite_id):
    from sqlalchemy import select  # noqa: PLC0415

    from pivma.infra.db.models import Notification  # noqa: PLC0415

    return (
        await session.scalars(
            select(Notification)
            .where(Notification.subject_id == invite_id)
            .order_by(Notification.requested_at)
        )
    ).all()


@pytest.mark.asyncio
async def test_email_invite_returns_token_and_pending_delivery(
    client, session, bracvam_user, email_invite_settings
):
    """US1-1 / FR-012, FR-016: 201 com token e envio pendente."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    resp = create_invite(
        client, process_id, 'mail@exemplo.org', 'sponsor', channel='email'
    )

    assert resp.status_code == HTTPStatus.CREATED
    body = resp.json()
    assert body['channel'] == 'email'
    assert len(body['token']) >= 32
    assert body['delivery'] == {
        'status': 'PENDING',
        'attempts': 0,
        'last_attempt_at': None,
        'sent_at': None,
        'error_code': None,
    }


@pytest.mark.asyncio
async def test_resend_email_invite_cancels_previous_and_queues_new(
    client, session, bracvam_user, email_invite_settings
):
    """US1-2 / FR-013: reenvio cancela o envio anterior e registra outro."""
    from uuid import UUID  # noqa: PLC0415

    from pivma.infra.notifications.channels import (  # noqa: PLC0415
        FakeEmailChannel,
    )
    from pivma.infra.notifications.worker import process_next  # noqa: PLC0415

    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 're@exemplo.org', 'sponsor', channel='email'
    )
    invite_id = created.json()['id']
    old_token = created.json()['token']

    resp = resend_invite_req(client, process_id, invite_id)

    assert resp.status_code == HTTPStatus.OK
    new_token = resp.json()['token']
    assert resp.json()['delivery']['status'] == 'PENDING'
    old, new = await _notifications_of(session, UUID(invite_id))
    assert old.status == 'CANCELLED'
    assert old.error_code == 'cancelled_resent'
    assert new.status == 'PENDING'
    channel = FakeEmailChannel()
    await process_next(session, channel, email_invite_settings)
    [message] = channel.sent
    assert f'/convites/{new_token}' in message.text
    assert old_token not in message.text
    assert client.get(f'/invites/{old_token}').status_code == (
        HTTPStatus.NOT_FOUND
    )


@pytest.mark.asyncio
@pytest.mark.parametrize('channel', [None, 'link'])
async def test_link_invite_has_no_delivery_and_queues_nothing(
    client, session, bracvam_user, email_invite_settings, channel
):
    """US1-4 / SC-007: canal `link` continua igual, sem envio."""
    from uuid import UUID  # noqa: PLC0415

    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    created = create_invite(
        client, process_id, 'link@exemplo.org', 'sponsor', channel=channel
    )
    invite_id = created.json()['id']
    resent = resend_invite_req(client, process_id, invite_id)
    listed = list_invites(client, process_id).json()['data']

    assert created.json()['channel'] == 'link'
    assert created.json()['delivery'] is None
    assert resent.json()['delivery'] is None
    assert [i['delivery'] for i in listed if i['id'] == invite_id] == [None]
    assert await _notifications_of(session, UUID(invite_id)) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'overrides',
    [
        {'NOTIFICATION_EMAIL_BACKEND': None},
        {'INVITE_URL_TEMPLATE': None},
    ],
    ids=['no-backend', 'no-url-template'],
)
async def test_email_invite_without_configuration_is_conflict(  # noqa: PLR0913, PLR0917
    client, session, bracvam_user, use_settings, overrides
):
    """FR-019: canal ou modelo de link ausente → 409, convite não criado."""
    from tests.conftest import email_settings  # noqa: PLC0415

    use_settings(email_settings(**overrides))
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    resp = create_invite(
        client, process_id, 'off@exemplo.org', 'sponsor', channel='email'
    )

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'channel_unavailable'
    emails = [
        i['email'] for i in list_invites(client, process_id).json()['data']
    ]
    assert 'off@exemplo.org' not in emails


@pytest.mark.asyncio
async def test_resend_email_invite_after_channel_removed_is_conflict(
    client, session, bracvam_user, use_settings
):
    """FR-019 no reenvio: 409 e convite com token e prazo inalterados."""
    from tests.conftest import email_settings  # noqa: PLC0415

    use_settings(email_settings())
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'gone@exemplo.org', 'sponsor', channel='email'
    )
    invite_id = created.json()['id']
    token = created.json()['token']
    use_settings(email_settings(NOTIFICATION_EMAIL_BACKEND=None))

    resp = resend_invite_req(client, process_id, invite_id)

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'channel_unavailable'
    [item] = [
        i
        for i in list_invites(client, process_id).json()['data']
        if i['id'] == invite_id
    ]
    assert item['expires_at'] == created.json()['expires_at']
    assert client.get(f'/invites/{token}').status_code == HTTPStatus.OK


@pytest.mark.asyncio
async def test_unauthorized_person_denied_creating_email_invite(
    client, session, bracvam_user, email_invite_settings
):
    """FR-020: autorização da Spec 028 inalterada para o canal e-mail."""
    process_id, _proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    stranger = UserFactory()
    session.add(stranger)
    await session.commit()
    authenticate(client, stranger)

    resp = create_invite(
        client, process_id, 'x@exemplo.org', 'statistician', channel='email'
    )

    assert resp.status_code == HTTPStatus.FORBIDDEN


# --- Spec 036: falha e cancelamento do envio (US2) ---


@pytest.mark.asyncio
async def test_revoke_email_invite_cancels_pending_delivery(
    client, session, bracvam_user, email_invite_settings
):
    """US2-5 / FR-014: revogar cancela o envio; nada sai depois."""
    from pivma.infra.notifications.channels import (  # noqa: PLC0415
        FakeEmailChannel,
    )
    from pivma.infra.notifications.worker import process_next  # noqa: PLC0415

    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'rev@exemplo.org', 'sponsor', channel='email'
    )

    resp = revoke_invite_req(client, process_id, created.json()['id'])

    assert resp.status_code == HTTPStatus.OK
    assert resp.json()['delivery']['status'] == 'CANCELLED'
    assert resp.json()['delivery']['error_code'] == 'cancelled_revoked'
    channel = FakeEmailChannel()
    assert await process_next(session, channel, email_invite_settings) is False
    assert channel.sent == []


@pytest.mark.asyncio
async def test_listing_shows_delivery_only_for_visible_invites(
    client, session, bracvam_user, email_invite_settings
):
    """FR-017: `delivery` segue o filtro por cargo da Spec 028."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    create_invite(
        client, process_id, 'a@exemplo.org', 'sponsor', channel='email'
    )

    authenticate(client, proponente)
    assert list_invites(client, process_id).json()['data'] == []
    authenticate(client, bracvam_user)
    items = list_invites(client, process_id).json()['data']

    assert [(i['role_key'], i['delivery']['status']) for i in items] == [
        ('sponsor', 'PENDING')
    ]


@pytest.mark.asyncio
async def test_revoking_the_only_invite_keeps_empty_role_open(
    client, session, bracvam_user
):
    """Spec 042, research R8: revogar o único convite pendente de um cargo
    sem designação não conclui a atribuição com o cargo vazio."""
    from tests.api.routers.test_participant_router import (  # noqa: PLC0415
        create_participant,
    )

    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    gestor = UserFactory()
    session.add(gestor)
    await session.commit()
    authenticate(client, bracvam_user)
    assert (
        create_participant(client, process_id, gestor.id, 'group_manager')
    ).status_code == HTTPStatus.CREATED
    authenticate(client, bracvam_user)
    invite = create_invite(
        client, process_id, 'unico@exemplo.org', 'adhoc_evaluator'
    )
    assert invite.status_code == HTTPStatus.CREATED

    revoked = revoke_invite_req(client, process_id, invite.json()['id'])

    assert revoked.status_code == HTTPStatus.OK
    tasks = client.get(
        '/tasks',
        params={
            'process_id': process_id,
            'activity_key': 'assign_adhoc_evaluator',
        },
    ).json()['data']
    assert [task['status'] for task in tasks] == ['READY']


# --- Spec 052: convite para o e-mail de uma conta ativa (US2) ---
#
# A designação imediata depende de a conta comprovar a posse do e-mail
# (`contact_verification`, research R11). Hoje nenhuma comprova: os dois
# primeiros testes cobrem esse estado. Os demais simulam um canal de
# verificação adotado com `verified_email_ownership`.


async def _account(session, email):
    account = UserFactory(email=email)
    session.add(account)
    await session.commit()
    return account.id


async def _laboratory(session, *, deleted_at=None):
    institution = InstitutionFactory()
    session.add(institution)
    await session.flush()
    laboratory = LaboratoryFactory(institution=institution)
    session.add(laboratory)
    await session.commit()
    laboratory_id = laboratory.id
    if deleted_at is not None:
        # Depois do insert, como em `test_inactive_target_returns_409`.
        laboratory.deleted_at = deleted_at
        await session.commit()
    return laboratory_id


async def _active_roles(session, process_id, user_id):
    return list(
        await session.scalars(
            select(Assignment.role_key).where(
                Assignment.process_instance_id == process_id,
                Assignment.user_id == user_id,
                Assignment.revoked_at.is_(None),
            )
        )
    )


async def _kinds_queued(session, process_id):
    return sorted(
        await session.scalars(
            select(Notification.kind).where(
                Notification.process_instance_id == process_id
            )
        )
    )


async def _assignment_alerts(session, process_id, user_id):
    return await session.scalar(
        select(func.count())
        .select_from(Alert)
        .where(
            Alert.process_instance_id == process_id,
            Alert.user_id == user_id,
            Alert.kind == 'assignment_created',
        )
    )


async def _planning_process_with_account(client, session, bracvam_user, email):
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    account_id = await _account(session, email)
    authenticate(client, bracvam_user)
    return process_id, account_id


@pytest.mark.asyncio
@pytest.mark.parametrize('channel', ['link', 'email'])
async def test_invite_to_account_without_proven_email_stays_pending(
    client, session, bracvam_user, email_invite_settings, channel
):
    """R11: quem cadastrou o e-mail não ganha o cargo sem o token do convite.

    O cadastro não comprova a posse do e-mail, então a conta pode ser de
    outra pessoa. O convite segue o caminho de quem não tem conta.
    """
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'conta@exemplo.org'
    )

    resp = create_invite(
        client, process_id, 'conta@exemplo.org', 'sponsor', channel=channel
    )

    assert resp.status_code == HTTPStatus.CREATED, resp.text
    assert resp.json()['status'] == 'PENDING'
    assert resp.json()['accepted_by'] is None
    assert await _active_roles(session, process_id, account_id) == []
    assert await _assignment_alerts(session, process_id, account_id) == 0
    assert await _kinds_queued(session, process_id) == (
        ['invite_email'] if channel == 'email' else []
    )


@pytest.mark.asyncio
async def test_invite_to_account_with_a_role_does_not_reveal_it(
    client, session, bracvam_user
):
    """R11: sem a posse comprovada, a criação não busca o cargo da conta;
    o `409 role_already_held` fica para o aceite."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'ocupada@exemplo.org'
    )
    create_participant(client, process_id, account_id, 'sponsor')

    resp = create_invite(
        client, process_id, 'ocupada@exemplo.org', 'group_manager'
    )

    assert resp.status_code == HTTPStatus.CREATED, resp.text
    assert resp.json()['status'] == 'PENDING'
    assert await _active_roles(session, process_id, account_id) == ['sponsor']


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
@pytest.mark.parametrize('channel', ['link', 'email'])
async def test_invite_to_existing_account_designates_it(
    client, session, bracvam_user, email_invite_settings, channel
):
    """US2-5, FR-019, FR-020: o convite volta `accepted` e já designa."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'conta@exemplo.org'
    )

    resp = create_invite(
        client, process_id, 'conta@exemplo.org', 'sponsor', channel=channel
    )

    assert resp.status_code == HTTPStatus.CREATED, resp.text
    body = resp.json()
    assert body['status'] == 'ACCEPTED'
    assert body['accepted_by'] == str(account_id)
    assert body['accepted_at'] is not None
    assert body['token']
    assert body['delivery'] is None
    assert await _active_roles(session, process_id, account_id) == ['sponsor']
    assert await _assignment_alerts(session, process_id, account_id) == 1
    assert await _kinds_queued(session, process_id) == ['assignment_email']


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_matches_account_email_ignoring_case(
    client, session, bracvam_user
):
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'Maria.Silva@exemplo.org'
    )

    resp = create_invite(
        client, process_id, 'MARIA.SILVA@EXEMPLO.ORG', 'sponsor'
    )

    assert resp.json()['status'] == 'ACCEPTED'
    assert resp.json()['accepted_by'] == str(account_id)


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_conversion_without_email_configuration_only_alerts(
    client, session, bracvam_user
):
    """FR-013, FR-016: sem e-mail configurado, só o alert."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'sem-email@exemplo.org'
    )

    resp = create_invite(
        client, process_id, 'sem-email@exemplo.org', 'sponsor'
    )

    assert resp.status_code == HTTPStatus.CREATED, resp.text
    assert resp.json()['status'] == 'ACCEPTED'
    assert await _assignment_alerts(session, process_id, account_id) == 1
    assert await _kinds_queued(session, process_id) == []


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_conversion_records_assignment_creation_and_acceptance(
    client, session, bracvam_user
):
    """FR-021: três eventos, nesta ordem, com quem convidou como autor."""
    process_id, _ = await _planning_process_with_account(
        client, session, bracvam_user, 'eventos@exemplo.org'
    )
    bracvam_id = bracvam_user.id
    query = (
        select(AuditEvent)
        .where(
            AuditEvent.process_instance_id == process_id,
            AuditEvent.event_type.in_([
                'PARTICIPANT_ASSIGNED',
                'INVITE_CREATED',
                'INVITE_ACCEPTED',
            ]),
        )
        .order_by(AuditEvent.occurred_at, AuditEvent.id)
    )
    before = {event.id for event in await session.scalars(query)}

    resp = create_invite(client, process_id, 'eventos@exemplo.org', 'sponsor')

    invite_id = resp.json()['id']
    events = [e for e in await session.scalars(query) if e.id not in before]
    assigned, created, accepted = events
    assert [e.event_type for e in events] == [
        'PARTICIPANT_ASSIGNED',
        'INVITE_CREATED',
        'INVITE_ACCEPTED',
    ]
    assert {e.user_id for e in events} == {bracvam_id}
    assert assigned.context_data['source'] == 'invite'
    assert created.context_data == {
        'invite_id': invite_id,
        'role_key': 'sponsor',
        'email': 'eventos@exemplo.org',
        'channel': 'link',
    }
    assert accepted.context_data == {
        'invite_id': invite_id,
        'role_key': 'sponsor',
        'assignment_id': assigned.context_data['assignment_id'],
        'existing_account': True,
    }


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_converted_invite_token_neither_previews_nor_accepts(
    client, session, bracvam_user
):
    """US2-6: o token do convite convertido não tem uso."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'token@exemplo.org'
    )
    token = create_invite(
        client, process_id, 'token@exemplo.org', 'sponsor'
    ).json()['token']
    account = await session.get(User, account_id)
    authenticate(client, account)

    preview = client.get(f'/invites/{token}')
    accepted = client.post(f'/invites/{token}/accept', headers=ORIGIN)

    assert preview.status_code == HTTPStatus.NOT_FOUND
    assert accepted.status_code == HTTPStatus.CONFLICT
    assert accepted.json()['detail']['code'] == 'invite_not_pending'


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_to_account_with_a_role_records_nothing(
    client, session, bracvam_user, email_invite_settings
):
    """US2-7, FR-022."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'ocupada@exemplo.org'
    )
    create_participant(client, process_id, account_id, 'sponsor')
    before = await process_records(session, process_id)

    resp = create_invite(
        client,
        process_id,
        'ocupada@exemplo.org',
        'group_manager',
        None,
        'email',
    )

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'role_already_held'
    assert await process_records(session, process_id) == before


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_to_account_without_affiliation_records_nothing(
    client, session, bracvam_user
):
    """US2-8, FR-022: o 409 atual da designação sem vínculo."""
    process_id, _ = await _planning_process_with_account(
        client, session, bracvam_user, 'sem-vinculo@exemplo.org'
    )
    laboratory_id = await _laboratory(session)
    before = await process_records(session, process_id)

    resp = create_invite(
        client,
        process_id,
        'sem-vinculo@exemplo.org',
        'lead_laboratory',
        laboratory_id,
    )

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'conflict'
    assert await process_records(session, process_id) == before


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
@pytest.mark.parametrize('deactivated_account', [True, False])
async def test_invite_without_active_account_stays_pending(
    client, session, bracvam_user, deactivated_account
):
    """US2-9, FR-023: conta desativada ou e-mail sem conta."""
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    if deactivated_account:
        account = UserFactory(email='inativa@exemplo.org')
        account.deleted_at = datetime.now()
        session.add(account)
        await session.commit()
    authenticate(client, bracvam_user)

    resp = create_invite(client, process_id, 'inativa@exemplo.org', 'sponsor')

    assert resp.status_code == HTTPStatus.CREATED, resp.text
    assert resp.json()['status'] == 'PENDING'
    assert resp.json()['accepted_by'] is None


# Checagens que vêm antes da busca da conta (FR-019, Edge Cases): em cada
# caso, o e-mail é de uma conta ativa e nenhuma designação é criada.


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_by_non_manager_is_forbidden_before_lookup(
    client, session, bracvam_user
):
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'guardada@exemplo.org'
    )
    stranger = UserFactory()
    session.add(stranger)
    await session.commit()
    authenticate(client, stranger)

    resp = create_invite(client, process_id, 'guardada@exemplo.org', 'sponsor')

    assert resp.status_code == HTTPStatus.FORBIDDEN
    assert resp.json()['detail']['code'] == 'forbidden'
    assert await _active_roles(session, process_id, account_id) == []


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_on_closed_process_is_refused_before_lookup(
    client, session, bracvam_user
):
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'guardada@exemplo.org'
    )
    process = await session.get(ProcessInstance, process_id)
    process.status = 'CLOSED'
    await session.commit()

    resp = create_invite(client, process_id, 'guardada@exemplo.org', 'sponsor')

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'process_closed'
    assert await _active_roles(session, process_id, account_id) == []


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_email_invite_without_channel_is_refused_before_lookup(
    client, session, bracvam_user
):
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'guardada@exemplo.org'
    )

    resp = create_invite(
        client, process_id, 'guardada@exemplo.org', 'sponsor', None, 'email'
    )

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'channel_unavailable'
    assert await _active_roles(session, process_id, account_id) == []


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_with_unknown_laboratory_is_refused_before_lookup(
    client, session, bracvam_user
):
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'guardada@exemplo.org'
    )

    resp = create_invite(
        client, process_id, 'guardada@exemplo.org', 'lead_laboratory', uuid4()
    )

    assert resp.status_code == HTTPStatus.NOT_FOUND
    assert resp.json()['detail']['code'] == 'not_found'
    assert await _active_roles(session, process_id, account_id) == []


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_invite_with_inactive_laboratory_is_refused_before_lookup(
    client, session, bracvam_user
):
    """O filtro global de soft delete esconde o laboratório excluído: pela
    API ele é recusado como inexistente (`404`), antes da busca da conta."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'guardada@exemplo.org'
    )
    laboratory_id = await _laboratory(session, deleted_at=datetime.now())

    resp = create_invite(
        client,
        process_id,
        'guardada@exemplo.org',
        'lead_laboratory',
        laboratory_id,
    )

    assert resp.status_code == HTTPStatus.NOT_FOUND
    assert await _active_roles(session, process_id, account_id) == []


def _sponsor_task(client, process_id):
    tasks = client.get(
        '/tasks',
        params={'process_id': process_id, 'activity_key': 'assign_sponsor'},
    ).json()['data']
    return [task['status'] for task in tasks]


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_new_invite_converts_while_old_pending_one_keeps_role_open(
    client, session, bracvam_user
):
    """Edge Cases e FR-023: o convite pendente de antes da conta continua
    pendente, bloqueia a conclusão e é reenviado como hoje."""
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    old = create_invite(client, process_id, 'antiga@exemplo.org', 'sponsor')
    await _account(session, 'antiga@exemplo.org')

    new = create_invite(client, process_id, 'antiga@exemplo.org', 'sponsor')
    resent = resend_invite_req(client, process_id, old.json()['id'])

    assert new.status_code == HTTPStatus.CREATED, new.text
    assert new.json()['status'] == 'ACCEPTED'
    assert resent.status_code == HTTPStatus.OK, resent.text
    assert resent.json()['status'] == 'PENDING'
    assert _sponsor_task(client, process_id) == ['READY']


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_conversion_closes_first_run_like_direct_designation(
    client, session, bracvam_user
):
    """US2-10."""
    process_id, _ = await _planning_process_with_account(
        client, session, bracvam_user, 'fecha@exemplo.org'
    )
    assert _sponsor_task(client, process_id) == ['READY']

    create_invite(client, process_id, 'fecha@exemplo.org', 'sponsor')

    assert _sponsor_task(client, process_id) == ['COMPLETED']


@pytest.mark.usefixtures('verified_email_ownership')
@pytest.mark.asyncio
async def test_inviting_own_email_converts_without_notifying(
    client, session, bracvam_user, email_invite_settings
):
    """FR-015: quem convida o próprio e-mail não recebe alert nem e-mail."""
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    bracvam_id, email = bracvam_user.id, bracvam_user.email
    authenticate(client, bracvam_user)

    resp = create_invite(client, process_id, email, 'sponsor')

    assert resp.json()['status'] == 'ACCEPTED'
    assert resp.json()['accepted_by'] == str(bracvam_id)
    assert await _assignment_alerts(session, process_id, bracvam_id) == 0
    assert await _kinds_queued(session, process_id) == []


@pytest.mark.asyncio
async def test_invite_email_ignores_the_notification_choice(
    client, session, bracvam_user, email_invite_settings
):
    """Spec 058: o convite sai sempre, inclusive para quem já tem conta."""
    process_id, account_id = await _planning_process_with_account(
        client, session, bracvam_user, 'conta@exemplo.org'
    )
    await turn_off(session, await session.get_one(User, account_id))

    resp = create_invite(
        client, process_id, 'conta@exemplo.org', 'sponsor', channel='email'
    )

    assert resp.status_code == HTTPStatus.CREATED, resp.text
    assert await _kinds_queued(session, process_id) == ['invite_email']
