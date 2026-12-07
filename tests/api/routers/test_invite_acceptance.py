# ruff: noqa: PLR2004

"""Spec 028 — pré-visualização e aceite público de convite."""

from datetime import datetime, timedelta
from http import HTTPStatus

import pytest
from sqlalchemy import func, select

from pivma.core.database.models import (
    AuditEvent,
    Notification,
    RoleAssignmentInvite,
)
from tests.api.routers.test_invites_router import (
    create_invite,
    revoke_invite_req,
)
from tests.api.routers.test_participant_router import (
    ORIGIN,
    _process_in_planning_phase,
    authenticate,
    create_active_laboratory_affiliation,
    create_participant,
    process_records,
)
from tests.factories import UserInstitutionalAffiliationFactory
from tests.factories.user_factory import UserFactory


def accept_invite_req(client, token):
    return client.post(f'/invites/{token}/accept', headers=ORIGIN)


@pytest.mark.asyncio
async def test_preview_masks_email_without_authentication(
    client, session, bracvam_user
):
    """A-V01: pré-visualização pública, e-mail mascarado."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'convidado@exemplo.org', 'sponsor'
    )
    token = created.json()['token']

    client.cookies.clear()
    resp = client.get(f'/invites/{token}')
    assert resp.status_code == HTTPStatus.OK
    body = resp.json()
    assert body['role_key'] == 'sponsor'
    assert body['masked_email'] == 'c********@exemplo.org'
    assert 'convidado@exemplo.org' not in resp.text


@pytest.mark.asyncio
async def test_preview_unknown_token_is_404(client):
    """A-V02: token inexistente → 404."""
    resp = client.get('/invites/token-que-nao-existe')
    assert resp.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_preview_expired_invite_shows_expired_flag(
    client, session, bracvam_user
):
    """A-V03: convite pendente e expirado devolve expired=true, não 404."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'venceu@exemplo.org', 'sponsor'
    )
    token = created.json()['token']
    invite_id = created.json()['id']

    invite = await session.get(RoleAssignmentInvite, invite_id)
    invite.expires_at = datetime.utcnow() - timedelta(hours=1)
    await session.commit()

    resp = client.get(f'/invites/{token}')
    assert resp.status_code == HTTPStatus.OK
    assert resp.json()['expired'] is True


@pytest.mark.asyncio
async def test_accept_with_matching_email_creates_assignment(
    client, session, bracvam_user
):
    """A-A01: aceite com e-mail correspondente cria a designação, 200."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'novo@exemplo.org', 'sponsor')
    token = created.json()['token']

    new_user = UserFactory(email='novo@exemplo.org')
    session.add(new_user)
    await session.commit()
    authenticate(client, new_user)

    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.OK
    body = resp.json()
    assert body['role_key'] == 'sponsor'
    assert body['assignment_id'] is not None
    assert body['invite']['status'] == 'accepted'

    participants = client.get(f'/processes/{process_id}/participants').json()[
        'data'
    ]
    assert any(
        p['user']['id'] == str(new_user.id) and p['role_key'] == 'sponsor'
        for p in participants
    )


@pytest.mark.asyncio
async def test_accept_after_login_with_account_created_later(
    client, session, bracvam_user
):
    """A-A01 (variante): a conta criada depois do convite entra com senha e
    aceita. O convite para quem já tinha conta nasce aceito (Spec 052)."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'conta-depois@exemplo.org', 'group_manager'
    )
    assert created.json()['status'] == 'pending'
    token = created.json()['token']
    session.add(UserFactory(email='conta-depois@exemplo.org'))
    await session.commit()

    client.cookies.clear()
    login = client.post(
        '/auth/login',
        headers=ORIGIN,
        json={
            'identifier': 'conta-depois@exemplo.org',
            'password': 'Factory-Passphrase-2026',
        },
    )
    assert login.status_code == HTTPStatus.OK, login.text
    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.OK


@pytest.mark.asyncio
async def test_accept_with_mismatched_email_is_forbidden(
    client, session, bracvam_user
):
    """A-A02: e-mail de sessão diferente do convite → 403, convite intacto."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'alvo@exemplo.org', 'sponsor')
    token = created.json()['token']
    invite_id = created.json()['id']

    wrong_user = UserFactory(email='outro@exemplo.org')
    session.add(wrong_user)
    await session.commit()
    authenticate(client, wrong_user)

    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.FORBIDDEN

    authenticate(client, bracvam_user)
    preview = client.get(
        f'/processes/{process_id}/participants/invites'
    ).json()['data']
    invite_row = next(i for i in preview if i['id'] == invite_id)
    assert invite_row['status'] == 'pending'


@pytest.mark.asyncio
async def test_accept_expired_invite_is_conflict(
    client, session, bracvam_user
):
    """A-A03: convite expirado → 409."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'expirado@exemplo.org', 'sponsor'
    )
    token = created.json()['token']
    invite_id = created.json()['id']

    invite = await session.get(RoleAssignmentInvite, invite_id)
    invite.expires_at = datetime.utcnow() - timedelta(hours=1)
    await session.commit()

    new_user = UserFactory(email='expirado@exemplo.org')
    session.add(new_user)
    await session.commit()
    authenticate(client, new_user)

    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
@pytest.mark.parametrize('final_status', ['accepted', 'revoked'])
async def test_accept_already_resolved_invite_is_conflict(
    client, session, bracvam_user, final_status
):
    """A-A04: convite já aceito ou revogado → 409, parametrizado."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, f'{final_status}@exemplo.org', 'sponsor'
    )
    token = created.json()['token']
    invite_id = created.json()['id']

    target_user = UserFactory(email=f'{final_status}@exemplo.org')
    session.add(target_user)
    await session.commit()

    if final_status == 'accepted':
        authenticate(client, target_user)
        accept_invite_req(client, token)
    else:
        authenticate(client, bracvam_user)
        client.post(
            f'/processes/{process_id}/participants/invites/{invite_id}/revoke',
            headers=ORIGIN,
        )

    authenticate(client, target_user)
    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_accept_laboratory_role_without_affiliation_is_conflict(
    client, session, bracvam_user
):
    """A-A05: sem vínculo laboratorial vigente → 409, convite fica pending."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    gestor = UserFactory()
    session.add(gestor)
    await session.commit()
    authenticate(client, bracvam_user)
    from tests.api.routers.test_participant_router import (  # noqa: PLC0415
        create_participant,
    )

    create_participant(client, process_id, gestor.id, 'group_manager')

    from tests.factories.institutional_factory import (  # noqa: PLC0415
        InstitutionFactory,
        LaboratoryFactory,
    )

    institution = InstitutionFactory()
    session.add(institution)
    await session.flush()
    laboratory = LaboratoryFactory(institution=institution)
    session.add(laboratory)
    await session.commit()

    authenticate(client, bracvam_user)
    created = create_invite(
        client,
        process_id,
        'semlab@exemplo.org',
        'lead_laboratory',
        laboratory_id=laboratory.id,
    )
    token = created.json()['token']
    invite_id = created.json()['id']

    new_user = UserFactory(email='semlab@exemplo.org')
    session.add(new_user)
    await session.commit()
    authenticate(client, new_user)

    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.CONFLICT

    authenticate(client, bracvam_user)
    invites = client.get(
        f'/processes/{process_id}/participants/invites'
    ).json()['data']
    invite_row = next(i for i in invites if i['id'] == invite_id)
    assert invite_row['status'] == 'pending'


@pytest.mark.asyncio
async def test_accept_laboratory_role_with_affiliation_succeeds(
    client, session, bracvam_user
):
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    gestor = UserFactory()
    session.add(gestor)
    await session.commit()
    authenticate(client, bracvam_user)
    from tests.api.routers.test_participant_router import (  # noqa: PLC0415
        create_participant,
    )

    create_participant(client, process_id, gestor.id, 'group_manager')

    laboratory, affiliation = await create_active_laboratory_affiliation(
        session, gestor
    )
    laboratory_id, institution_id = laboratory.id, affiliation.institution_id

    authenticate(client, bracvam_user)
    created = create_invite(
        client,
        process_id,
        'comlab@exemplo.org',
        'lead_laboratory',
        laboratory_id=laboratory_id,
    )
    token = created.json()['token']
    # A conta nasce depois do convite; com ela já existente, o convite
    # designaria na hora (Spec 052, FR-019).
    new_user = UserFactory(email='comlab@exemplo.org')
    session.add(new_user)
    await session.flush()
    session.add(
        UserInstitutionalAffiliationFactory(
            user=new_user,
            institution_id=institution_id,
            laboratory_id=laboratory_id,
        )
    )
    await session.commit()

    authenticate(client, new_user)
    resp = accept_invite_req(client, token)
    assert resp.status_code == HTTPStatus.OK


@pytest.mark.asyncio
async def test_accept_records_invite_accepted_and_participant_assigned(
    client, session, bracvam_user
):
    """A-A06: aceite grava INVITE_ACCEPTED e PARTICIPANT_ASSIGNED juntos."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'auditoria@exemplo.org', 'sponsor'
    )
    token = created.json()['token']

    new_user = UserFactory(email='auditoria@exemplo.org')
    session.add(new_user)
    await session.commit()
    authenticate(client, new_user)
    accept_invite_req(client, token)

    invite_count = await session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type == 'INVITE_ACCEPTED',
            AuditEvent.process_instance_id == process_id,
        )
    )
    assignment_count = await session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type == 'PARTICIPANT_ASSIGNED',
            AuditEvent.process_instance_id == process_id,
            AuditEvent.context_data['role_key'].astext == 'sponsor',
        )
    )
    assert invite_count == 1
    assert assignment_count == 1


@pytest.mark.asyncio
async def test_accept_closes_activity_when_last_pending_invite(
    client, session, bracvam_user
):
    """A-A07: aceitar o último convite pendente fecha a etapa."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(client, process_id, 'unico@exemplo.org', 'sponsor')
    token = created.json()['token']

    new_user = UserFactory(email='unico@exemplo.org')
    session.add(new_user)
    await session.commit()
    authenticate(client, new_user)
    accept_invite_req(client, token)

    # Spec 030: a tarefa é do cargo `proponent`; só ele (e Admin/BraCVAM) a vê.
    authenticate(client, bracvam_user)
    tasks = client.get('/tasks', params={'process_id': process_id}).json()[
        'data'
    ]
    sponsor_task = next(
        t for t in tasks if t['title'] == 'Definir o Patrocinador'
    )
    assert sponsor_task['status'] == 'COMPLETED'


# --- Spec 036: aceite cancela o envio pendente (FR-015) ---


@pytest.mark.asyncio
async def test_accept_email_invite_cancels_pending_delivery(
    client, session, bracvam_user, email_invite_settings
):
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'aceita@exemplo.org', 'sponsor', channel='email'
    )
    token = created.json()['token']
    new_user = UserFactory(email='aceita@exemplo.org')
    session.add(new_user)
    await session.commit()
    authenticate(client, new_user)

    resp = accept_invite_req(client, token)

    assert resp.status_code == HTTPStatus.OK
    assert resp.json()['invite']['delivery']['status'] == 'cancelled'
    assert resp.json()['invite']['delivery']['error_code'] == (
        'cancelled_accepted'
    )


# --- Spec 052: um cargo por pessoa no processo (US2-3, US3) ---


async def _invited_account(client, session, bracvam_user, role_key, **kwargs):
    """Convite pendente e a conta criada depois dele, com o mesmo e-mail."""
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    created = create_invite(
        client, process_id, 'depois@exemplo.org', role_key, **kwargs
    )
    assert created.status_code == HTTPStatus.CREATED, created.text
    account = UserFactory(email='depois@exemplo.org')
    session.add(account)
    await session.commit()
    return process_id, created.json(), account


def _designate(client, bracvam_user, process_id, account, role_key):
    authenticate(client, bracvam_user)
    designated = create_participant(client, process_id, account.id, role_key)
    assert designated.status_code == HTTPStatus.CREATED, designated.text


async def _queued(session, process_id, kind):
    return (
        await session.scalars(
            select(Notification).where(
                Notification.process_instance_id == process_id,
                Notification.kind == kind,
            )
        )
    ).all()


@pytest.mark.asyncio
async def test_acceptance_sends_no_assignment_email(
    client, session, bracvam_user, email_invite_settings
):
    """US2-3, FR-015: quem aceita o convite não recebe o aviso da
    designação."""
    process_id, invite, account = await _invited_account(
        client, session, bracvam_user, 'sponsor', channel='email'
    )
    authenticate(client, account)

    resp = accept_invite_req(client, invite['token'])

    assert resp.status_code == HTTPStatus.OK, resp.text
    assert await _queued(session, process_id, 'assignment_email') == []


@pytest.mark.asyncio
async def test_acceptance_with_held_role_returns_409_and_records_nothing(
    client, session, bracvam_user, email_invite_settings
):
    """US3-1, FR-024: o convite segue pendente e nada muda no processo."""
    process_id, invite, account = await _invited_account(
        client, session, bracvam_user, 'collaborator', channel='email'
    )
    _designate(client, bracvam_user, process_id, account, 'sponsor')
    before = await process_records(session, process_id)
    authenticate(client, account)

    resp = accept_invite_req(client, invite['token'])

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail'] == {
        'code': 'role_already_held',
        'message': 'O usuário já tem o cargo sponsor neste processo.',
    }
    assert await process_records(session, process_id) == before
    stored = await session.get(RoleAssignmentInvite, invite['id'])
    await session.refresh(stored)
    assert (stored.status, stored.accepted_at, stored.accepted_by) == (
        'pending',
        None,
        None,
    )
    [delivery] = await _queued(session, process_id, 'invite_email')
    assert delivery.status == 'pending'


@pytest.mark.asyncio
async def test_acceptance_after_direct_designation_to_same_role_is_409(
    client, session, bracvam_user
):
    """Edge Cases: a designação direta chegou antes do aceite."""
    process_id, invite, account = await _invited_account(
        client, session, bracvam_user, 'sponsor'
    )
    _designate(client, bracvam_user, process_id, account, 'sponsor')
    authenticate(client, account)

    resp = accept_invite_req(client, invite['token'])

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'role_already_held'


@pytest.mark.asyncio
async def test_revoked_invite_answers_before_the_rule(
    client, session, bracvam_user
):
    """US3-3, FR-025."""
    process_id, invite, account = await _invited_account(
        client, session, bracvam_user, 'collaborator'
    )
    authenticate(client, bracvam_user)
    revoked = revoke_invite_req(client, process_id, invite['id'])
    assert revoked.status_code == HTTPStatus.OK, revoked.text
    _designate(client, bracvam_user, process_id, account, 'sponsor')
    authenticate(client, account)

    resp = accept_invite_req(client, invite['token'])

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'invite_not_pending'


@pytest.mark.asyncio
async def test_accepted_invite_answers_before_the_rule(
    client, session, bracvam_user
):
    """US3-3, FR-025: o cargo ativo é o do próprio convite."""
    _, invite, account = await _invited_account(
        client, session, bracvam_user, 'sponsor'
    )
    authenticate(client, account)
    first = accept_invite_req(client, invite['token'])
    assert first.status_code == HTTPStatus.OK, first.text

    resp = accept_invite_req(client, invite['token'])

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'invite_not_pending'


@pytest.mark.asyncio
async def test_expired_invite_answers_before_the_rule(
    client, session, bracvam_user
):
    """US3-3, FR-025."""
    process_id, invite, account = await _invited_account(
        client, session, bracvam_user, 'collaborator'
    )
    stored = await session.get(RoleAssignmentInvite, invite['id'])
    stored.expires_at = datetime.utcnow() - timedelta(hours=1)
    await session.commit()
    _designate(client, bracvam_user, process_id, account, 'sponsor')
    authenticate(client, account)

    resp = accept_invite_req(client, invite['token'])

    assert resp.status_code == HTTPStatus.CONFLICT
    assert resp.json()['detail']['code'] == 'invite_expired'
