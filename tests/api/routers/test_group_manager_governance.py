"""O Grupo Gestor divide com o BraCVAM a composição da Fase 2 (Spec 050).

Testes focados da US1 e da US2: cada cargo que o Grupo Gestor gere, cada
cargo que ele não gere, conflito de interesse, leitura de participantes e
da linha do tempo, homologação e processos com as concessões da versão
anterior dos templates. A jornada está em
`tests/integration/journeys/etapa_2_planejamento_preparacao/
test_group_manager_governance_journey.py`.
"""

from http import HTTPStatus

import pytest
from sqlalchemy import update

from pivma.core.database.models import ActivityInstance
from tests.api.routers.test_invites_router import create_invite, list_invites
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.participant_factory import (
    ConflictInterestDeclarationFactory,
)
from tests.factories.sample_factory import lab_user
from tests.factories.structure_approval_factory import (
    decide,
    designate,
    planning_process,
    structure_process,
)
from tests.factories.user_factory import UserFactory

ORIGIN = {'Origin': 'https://testserver'}
ROLE_ASSIGNMENTS = (
    'assign_sponsor',
    'assign_group_manager',
    'assign_sample_selection_group',
    'assign_lead_laboratory',
    'assign_participating_laboratory',
    'assign_statistician',
    'assign_collaborator',
    'assign_adhoc_evaluator',
)
PERSON_ROLES_MANAGED = (
    'sample_selection_group',
    'statistician',
    'collaborator',
    'adhoc_evaluator',
)
LABORATORY_ROLES = ('lead_laboratory', 'participating_laboratory')
NOT_MANAGED = ('sponsor', 'group_manager', 'study_manager')


async def _new_user(session):
    user = UserFactory()
    session.add(user)
    await session.commit()
    return user


async def _with_manager(session, bracvam_user):
    """Triagem aprovada e o Grupo Gestor designado pelo BraCVAM."""
    ctx = await planning_process(session, bracvam_user)
    ctx.manager_assignment = await designate(
        session, ctx, ctx.manager, 'group_manager'
    )
    return ctx


def _designate(client, process_id, user_id, role_key, laboratory_id=None):
    return client.post(
        f'/processes/{process_id}/participants',
        json={
            'user_id': str(user_id),
            'role_key': role_key,
            'laboratory_id': str(laboratory_id) if laboratory_id else None,
        },
        headers=ORIGIN,
    )


async def _as_previous_version(session, process_id):
    """Concessões como a versão anterior dos templates as copiava."""
    await session.execute(
        update(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key.in_((
                *ROLE_ASSIGNMENTS,
                'structure_approval',
            )),
        )
        .values(edit_roles=['bracvam'], view_roles=['admin', 'bracvam'])
    )
    await session.commit()


def _tasks(client, process_id):
    response = client.get(
        '/tasks', params={'process_id': str(process_id), 'per_page': 100}
    )
    assert response.status_code == HTTPStatus.OK, response.text
    return {t['activity_key']: t for t in response.json()['data']}


# --- US1: as oito designações abrem com a triagem -------------------------


@pytest.mark.asyncio
async def test_triage_approval_opens_all_eight_role_assignments(
    client, session, bracvam_user
):
    ctx = await planning_process(session, bracvam_user)
    authenticate(client, bracvam_user)

    tasks = _tasks(client, ctx.process_id)

    for key in ROLE_ASSIGNMENTS:
        assert tasks[key]['status'] == 'READY', key


@pytest.mark.asyncio
async def test_bracvam_designates_statistician_before_group_manager(
    client, session, bracvam_user
):
    ctx = await planning_process(session, bracvam_user)
    authenticate(client, bracvam_user)

    response = _designate(
        client, ctx.process_id, ctx.statistician.id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CREATED, response.text
    tasks = _tasks(client, ctx.process_id)
    assert tasks['assign_statistician']['status'] == 'COMPLETED'
    assert tasks['assign_group_manager']['status'] == 'READY'


# --- US2: o Grupo Gestor designa ------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize('role_key', PERSON_ROLES_MANAGED)
async def test_group_manager_designates_managed_person_role(
    client, session, bracvam_user, role_key
):
    ctx = await _with_manager(session, bracvam_user)
    target = await _new_user(session)
    authenticate(client, ctx.manager)

    response = _designate(client, ctx.process_id, target.id, role_key)

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert response.json()['role_key'] == role_key
    authenticate(client, bracvam_user)
    key = f'assign_{role_key}'
    assert _tasks(client, ctx.process_id)[key]['status'] == 'COMPLETED'


@pytest.mark.asyncio
@pytest.mark.parametrize('role_key', LABORATORY_ROLES)
async def test_group_manager_designates_laboratory_role(
    client, session, bracvam_user, role_key
):
    ctx = await _with_manager(session, bracvam_user)
    laboratory = ctx.laboratories[0]
    analyst = await lab_user(session, laboratory)
    authenticate(client, ctx.manager)

    response = _designate(
        client, ctx.process_id, analyst.id, role_key, laboratory.id
    )

    assert response.status_code == HTTPStatus.CREATED, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize('role_key', NOT_MANAGED)
async def test_group_manager_cannot_designate_unmanaged_role(
    client, session, bracvam_user, role_key
):
    ctx = await _with_manager(session, bracvam_user)
    target = await _new_user(session)
    authenticate(client, ctx.manager)

    response = _designate(client, ctx.process_id, target.id, role_key)

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_group_manager_revokes_managed_role(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    assignment = await designate(
        session, ctx, ctx.statistician, 'statistician'
    )
    authenticate(client, ctx.manager)

    response = client.delete(
        f'/processes/{ctx.process_id}/participants/{assignment.id}',
        headers=ORIGIN,
    )

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text


@pytest.mark.asyncio
async def test_group_manager_cannot_revoke_sponsor(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    assignment = await designate(session, ctx, ctx.sponsor, 'sponsor')
    authenticate(client, ctx.manager)

    response = client.delete(
        f'/processes/{ctx.process_id}/participants/{assignment.id}',
        headers=ORIGIN,
    )

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_group_manager_invites_managed_role(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    authenticate(client, ctx.manager)

    response = create_invite(
        client, ctx.process_id, 'colaboradora@example.com', 'collaborator'
    )

    assert response.status_code == HTTPStatus.CREATED, response.text


@pytest.mark.asyncio
async def test_group_manager_cannot_invite_sponsor(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    authenticate(client, ctx.manager)

    response = create_invite(
        client, ctx.process_id, 'patrocinio@example.com', 'sponsor'
    )

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_group_manager_lists_only_invites_of_managed_roles(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    authenticate(client, bracvam_user)
    for email, role_key in (
        ('patrocinio@example.com', 'sponsor'),
        ('colaboradora@example.com', 'collaborator'),
    ):
        created = create_invite(client, ctx.process_id, email, role_key)
        assert created.status_code == HTTPStatus.CREATED, created.text
    authenticate(client, ctx.manager)

    response = list_invites(client, ctx.process_id)

    assert response.status_code == HTTPStatus.OK, response.text
    assert [i['role_key'] for i in response.json()['data']] == ['collaborator']


@pytest.mark.asyncio
async def test_group_manager_with_conflict_cannot_designate(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    session.add(
        ConflictInterestDeclarationFactory(
            assignment=ctx.manager_assignment, has_conflict=True
        )
    )
    await session.commit()
    target = await _new_user(session)
    authenticate(client, ctx.manager)

    response = _designate(client, ctx.process_id, target.id, 'statistician')

    assert response.status_code == HTTPStatus.FORBIDDEN


# --- US2: o Grupo Gestor vê os participantes ------------------------------


@pytest.mark.asyncio
async def test_group_manager_lists_every_participant(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    await designate(session, ctx, ctx.sponsor, 'sponsor')
    authenticate(client, ctx.manager)

    response = client.get(f'/processes/{ctx.process_id}/participants')

    assert response.status_code == HTTPStatus.OK, response.text
    roles = {p['role_key'] for p in response.json()['data']}
    assert {'sponsor', 'group_manager'} <= roles


@pytest.mark.asyncio
async def test_group_manager_reads_full_participant_history(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    await designate(session, ctx, ctx.sponsor, 'sponsor')
    authenticate(client, ctx.manager)

    response = client.get(f'/processes/{ctx.process_id}/participants/history')

    assert response.status_code == HTTPStatus.OK, response.text
    users = {
        item['assignment']['user']['id'] for item in response.json()['data']
    }
    assert str(ctx.sponsor.id) in users


@pytest.mark.asyncio
async def test_group_manager_sees_designation_events_of_others(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    await designate(session, ctx, ctx.sponsor, 'sponsor')
    authenticate(client, ctx.manager)

    response = client.get(
        f'/processes/{ctx.process_id}/timeline', params={'per_page': 100}
    )

    assert response.status_code == HTTPStatus.OK, response.text
    assigned = [
        e['context_data']['participant_user_id']
        for e in response.json()['data']
        if e['event_type'] == 'PARTICIPANT_ASSIGNED'
    ]
    assert str(ctx.sponsor.id) in assigned


# --- US2: o Grupo Gestor homologa -----------------------------------------


@pytest.mark.asyncio
async def test_group_manager_approves_structure(client, session, bracvam_user):
    ctx = await structure_process(session, bracvam_user)
    authenticate(client, ctx.manager)

    response = decide(
        client,
        ctx.process_id,
        outcome='APPROVED',
        justification='Equipe conferida.',
    )

    assert response.status_code == HTTPStatus.OK, response.text
    authenticate(client, ctx.lab_users[0])
    assert _tasks(client, ctx.process_id)['sample_receipt']['status'] == (
        'READY'
    )


@pytest.mark.asyncio
async def test_group_manager_rejects_structure_point(
    client, session, bracvam_user
):
    ctx = await structure_process(session, bracvam_user)
    authenticate(client, ctx.manager)

    response = decide(
        client,
        ctx.process_id,
        outcome='REJECTED',
        justification='Equipe incompleta.',
        rejected_points=[
            {'activity_key': 'assign_statistician', 'reason': 'Rever.'}
        ],
    )

    assert response.status_code == HTTPStatus.OK, response.text
    authenticate(client, bracvam_user)
    tasks = _tasks(client, ctx.process_id)
    assert tasks['assign_statistician']['status'] == 'READY'


# --- US2: processos da versão anterior ------------------------------------


@pytest.mark.asyncio
async def test_previous_version_group_manager_cannot_designate(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    await _as_previous_version(session, ctx.process_id)
    target = await _new_user(session)
    authenticate(client, ctx.manager)

    response = _designate(client, ctx.process_id, target.id, 'statistician')

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_previous_version_group_manager_lists_only_himself(
    client, session, bracvam_user
):
    ctx = await _with_manager(session, bracvam_user)
    await designate(session, ctx, ctx.sponsor, 'sponsor')
    await _as_previous_version(session, ctx.process_id)
    authenticate(client, ctx.manager)

    response = client.get(f'/processes/{ctx.process_id}/participants')

    assert response.status_code == HTTPStatus.OK, response.text
    assert {p['user']['id'] for p in response.json()['data']} == {
        str(ctx.manager.id)
    }


@pytest.mark.asyncio
async def test_previous_version_group_manager_cannot_decide_structure(
    client, session, bracvam_user
):
    ctx = await structure_process(session, bracvam_user)
    await _as_previous_version(session, ctx.process_id)
    authenticate(client, ctx.manager)

    response = decide(
        client,
        ctx.process_id,
        outcome='APPROVED',
        justification='Equipe conferida.',
    )

    assert response.status_code == HTTPStatus.NOT_FOUND
