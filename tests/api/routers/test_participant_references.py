"""Spec 033, US2 - participantes e convites com referências resumidas."""

import json
from contextlib import contextmanager
from http import HTTPStatus

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.engine import Engine

from pivma.core.access.authorization import PROCESS_PARTICIPANTS_MANAGE
from pivma.infra.db.models import User
from tests.api.routers.test_invites_router import (
    create_invite,
    revoke_invite_req,
)
from tests.api.routers.test_participant_router import (
    ORIGIN,
    _process_in_planning_phase,
    create_participant,
)
from tests.api.routers.test_rbac_router import authenticate
from tests.conftest import _make_rbac_user
from tests.factories.invite_factory import InviteFactory
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import (
    assign_lab,
    lab_user,
    new_laboratory,
)
from tests.factories.task_listing_factory import listing_process
from tests.factories.user_factory import UserFactory

USER_REF_KEYS = {'id', 'username', 'full_name'}


async def _user(session, **kwargs):
    user = UserFactory(**kwargs)
    session.add(user)
    await session.commit()
    return user


@pytest_asyncio.fixture
async def manager(session):
    return await _make_rbac_user(
        session,
        system_key=None,
        name='Gestor de participantes',
        codes=(PROCESS_PARTICIPANTS_MANAGE,),
    )


def _participants(client, process_id):
    response = client.get(f'/processes/{process_id}/participants')
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()['data']


async def _process_with_lab(session):
    proponent = await _user(session)
    process = await listing_process(session, proponent=proponent)
    laboratory = await new_laboratory(session)
    assignment = await assign_lab(session, process.id, laboratory)
    return process, proponent, laboratory, assignment


@pytest.mark.asyncio
async def test_participant_item_has_user_and_laboratory_refs(
    client, session, manager
):
    process, _, laboratory, assignment = await _process_with_lab(session)

    authenticate(client, manager)
    item = next(
        i
        for i in _participants(client, process.id)
        if i['id'] == str(assignment.id)
    )

    assert set(item['user']) == USER_REF_KEYS
    assert item['user']['id'] == str(assignment.user_id)
    assert item['laboratory']['id'] == str(laboratory.id)
    assert item['laboratory']['institution']['id'] == str(
        laboratory.institution_id
    )
    assert item['process'] == {
        'id': str(process.id),
        'code': process.code,
        'title': process.title,
    }
    assert not {'user_id', 'laboratory_id', 'process_id'} & set(item)


@pytest.mark.asyncio
async def test_participant_without_laboratory_has_null_laboratory(
    client, session, manager
):
    process, _, _, _ = await _process_with_lab(session)
    member = await _user(session)
    assignment = await grant_cargo(
        session, process_id=process.id, user=member, role_key='group_manager'
    )

    authenticate(client, manager)
    item = next(
        i
        for i in _participants(client, process.id)
        if i['id'] == str(assignment.id)
    )

    assert item['laboratory'] is None
    assert item['user']['full_name'] == member.full_name


@pytest.mark.asyncio
async def test_participant_refs_never_include_email(client, session, manager):
    process, proponent, _, assignment = await _process_with_lab(session)

    authenticate(client, manager)
    response = client.get(f'/processes/{process.id}/participants')

    blob = json.dumps(response.json())
    assert proponent.email not in blob
    lab_member = await session.get(User, assignment.user_id)
    assert lab_member.email not in blob


@pytest.mark.asyncio
async def test_create_participant_response_has_refs(client, session, manager):
    process, _, _, _ = await _process_with_lab(session)
    laboratory = await new_laboratory(session)
    member = await lab_user(session, laboratory)

    authenticate(client, manager)
    response = client.post(
        f'/processes/{process.id}/participants',
        headers=ORIGIN,
        json={
            'user_id': str(member.id),
            'role_key': 'participating_laboratory',
            'laboratory_id': str(laboratory.id),
        },
    )

    assert response.status_code == HTTPStatus.CREATED, response.text
    body = response.json()
    assert body['user']['id'] == str(member.id)
    assert body['laboratory']['id'] == str(laboratory.id)


@pytest.mark.asyncio
async def test_history_items_use_refs(client, session, manager):
    process, _, laboratory, assignment = await _process_with_lab(session)

    authenticate(client, manager)
    response = client.get(f'/processes/{process.id}/participants/history')

    item = next(
        i['assignment']
        for i in response.json()['data']
        if i['assignment']['id'] == str(assignment.id)
    )
    assert set(item['user']) == USER_REF_KEYS
    assert item['laboratory']['id'] == str(laboratory.id)


@pytest.mark.asyncio
async def test_self_scope_still_sees_only_own_assignment(client, session):
    process, _, _, assignment = await _process_with_lab(session)
    lab_member = await session.get(User, assignment.user_id)

    authenticate(client, lab_member)
    items = _participants(client, process.id)

    assert [item['id'] for item in items] == [str(assignment.id)]


@pytest.mark.asyncio
async def test_invite_item_has_laboratory_ref(client, session, manager):
    process, proponent, laboratory, _ = await _process_with_lab(session)
    invite = InviteFactory(
        process=process,
        laboratory=laboratory,
        role_key='participating_laboratory',
    )
    invite.set_creation_audit(proponent.id)
    session.add(invite)
    await session.commit()

    authenticate(client, manager)
    response = client.get(f'/processes/{process.id}/participants/invites')

    [item] = response.json()['data']
    assert item['laboratory']['institution']['id'] == str(
        laboratory.institution_id
    )
    assert item['process']['id'] == str(process.id)
    assert not {'laboratory_id', 'process_id'} & set(item)


@pytest.mark.asyncio
async def test_invite_accept_response_has_refs(client, session, bracvam_user):
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)
    token = create_invite(
        client, process_id, 'aceite@exemplo.org', 'sponsor'
    ).json()['token']
    invitee = await _user(session, email='aceite@exemplo.org')

    authenticate(client, invitee)
    response = client.post(f'/invites/{token}/accept', headers=ORIGIN)

    assert response.status_code == HTTPStatus.OK, response.text
    invite = response.json()['invite']
    assert invite['process']['id'] == process_id
    assert invite['laboratory'] is None


@contextmanager
def _count_selects():
    statements = []

    def _record(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith('SELECT'):
            statements.append(statement)

    event.listen(Engine, 'before_cursor_execute', _record)
    try:
        yield statements
    finally:
        event.remove(Engine, 'before_cursor_execute', _record)


@pytest.mark.asyncio
async def test_participant_list_queries_do_not_grow_with_items(
    client, session, manager
):
    small, _, _, _ = await _process_with_lab(session)
    large, _, _, _ = await _process_with_lab(session)
    for _ in range(9):
        await assign_lab(session, large.id, await new_laboratory(session))

    authenticate(client, manager)
    with _count_selects() as small_selects:
        _participants(client, small.id)
    with _count_selects() as large_selects:
        _participants(client, large.id)

    assert len(large_selects) == len(small_selects)


# --- Spec 053, US3: quem designou, convidou, aceitou e revogou ---


def _person(user):
    return {
        'id': str(user.id),
        'username': user.username,
        'full_name': user.full_name,
    }


@pytest.mark.asyncio
async def test_assignment_brings_who_assigned_without_email(
    client, session, bracvam_user
):
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    sponsor = await _user(session)
    authenticate(client, bracvam_user)

    created = create_participant(client, process_id, sponsor.id, 'sponsor')

    assert created.status_code == HTTPStatus.CREATED, created.text
    assert created.json()['assigned_by_user'] == _person(bracvam_user)
    [listed] = [
        p
        for p in _participants(client, process_id)
        if p['user']['id'] == str(sponsor.id)
    ]
    assert listed['assigned_by_user'] == _person(bracvam_user)
    assert listed['assigned_by'] == listed['assigned_by_user']['id']
    history = client.get(
        f'/processes/{process_id}/participants/history'
    ).json()['data']
    [item] = [
        h for h in history if h['assignment']['user']['id'] == str(sponsor.id)
    ]
    assert item['assignment']['assigned_by_user'] == _person(bracvam_user)
    assert bracvam_user.email not in json.dumps(history)


@pytest.mark.asyncio
async def test_invite_brings_who_created_revoked_and_accepted(
    client, session, bracvam_user
):
    process_id, _ = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    authenticate(client, bracvam_user)

    # Criado: quem convidou; ninguém aceitou nem revogou.
    created = create_invite(
        client, process_id, 'revogado@exemplo.org', 'sponsor'
    ).json()
    assert created['created_by_user'] == _person(bracvam_user)
    assert created['accepted_by_user'] is None
    assert created['revoked_by_user'] is None
    [listed] = client.get(
        f'/processes/{process_id}/participants/invites'
    ).json()['data']
    assert listed['created_by_user'] == _person(bracvam_user)

    # Revogado: quem revogou.
    revoked = revoke_invite_req(client, process_id, created['id']).json()
    assert revoked['revoked_by_user'] == _person(bracvam_user)
    assert revoked['revoked_by'] == revoked['revoked_by_user']['id']

    # Aceito: a própria pessoa convidada.
    token = create_invite(
        client, process_id, 'aceito@exemplo.org', 'collaborator'
    ).json()['token']
    invitee = await _user(session, email='aceito@exemplo.org')
    authenticate(client, invitee)
    accepted = client.post(f'/invites/{token}/accept', headers=ORIGIN)
    assert accepted.status_code == HTTPStatus.OK, accepted.text
    assert accepted.json()['invite']['accepted_by_user'] == _person(invitee)


@pytest.mark.asyncio
async def test_invite_list_queries_do_not_grow_with_items(
    client, session, manager
):
    small, _, laboratory, _ = await _process_with_lab(session)
    large, _, _, _ = await _process_with_lab(session)
    for process, count in ((small, 1), (large, 10)):
        for _ in range(count):
            creator = await _user(session)
            invite = InviteFactory(
                process=process,
                laboratory=laboratory,
                role_key='participating_laboratory',
            )
            invite.set_creation_audit(creator.id)
            session.add(invite)
    await session.commit()

    # A autorização por convite já consulta por item (dívida fora da Spec
    # 053); aqui contam só as consultas de pessoas das referências.
    def _people(statements):
        return [
            s
            for s in statements
            if s.lstrip().startswith(
                'SELECT users.id, users.username, users.full_name'
            )
        ]

    authenticate(client, manager)
    with _count_selects() as small_selects:
        client.get(f'/processes/{small.id}/participants/invites')
    with _count_selects() as large_selects:
        client.get(f'/processes/{large.id}/participants/invites')

    assert len(_people(large_selects)) == len(_people(small_selects)) == 1
