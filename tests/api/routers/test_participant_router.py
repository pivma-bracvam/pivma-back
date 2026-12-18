# ruff: noqa: PLR2004, PLR0914, PLR0915

from datetime import datetime, timezone
from http import HTTPStatus
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from pivma.core.access.authorization import PROCESS_PARTICIPANTS_MANAGE
from pivma.core.access.security import create_access_token
from pivma.core.bootstrap.templates import bootstrap_all_templates
from pivma.infra.db.models import (
    AccessProfile,
    AccessProfilePermission,
    ActivityInstance,
    ActivityRun,
    Alert,
    Assignment,
    AuditEvent,
    Notification,
    Permission,
    ProcessInstance,
    RoleAssignmentInvite,
    UserAccessProfile,
)
from pivma.infra.settings import Settings
from tests.factories import (
    AssignmentFactory,
    InstitutionFactory,
    LaboratoryFactory,
    UserFactory,
    UserInstitutionalAffiliationFactory,
)
from tests.factories.process_factory import (
    ProcessInstanceFactory,
    ProcessTemplateFactory,
    ProcessTemplateVersionFactory,
)
from tests.factories.structure_approval_factory import (
    activity,
    decide,
    run_tasks,
    runs,
    structure_process,
)
from tests.factories.submission_factory import submission_values

ORIGIN = {'Origin': 'https://testserver'}


def authenticate(client, user):
    client.cookies.set(
        'access_token', create_access_token(user.id, Settings().JWT_SECRET_KEY)
    )


async def create_process(session):
    template = ProcessTemplateFactory()
    session.add(template)
    await session.flush()
    version = ProcessTemplateVersionFactory(template=template)
    session.add(version)
    await session.flush()
    process = ProcessInstanceFactory(template_version=version)
    session.add(process)
    await session.commit()
    await session.refresh(process)
    return process


async def grant_participants_management(session, user):
    permission = Permission(
        code=PROCESS_PARTICIPANTS_MANAGE,
        description=PROCESS_PARTICIPANTS_MANAGE,
    )
    profile = AccessProfile(
        name=f'Participants admin {user.id}', description='admin'
    )
    session.add_all([permission, profile])
    await session.flush()
    session.add_all([
        AccessProfilePermission(
            profile_id=profile.id, permission_id=permission.id
        ),
        UserAccessProfile(user_id=user.id, profile_id=profile.id),
    ])
    await session.commit()


async def create_active_laboratory_affiliation(session, target_user):
    institution = InstitutionFactory()
    session.add(institution)
    await session.flush()
    laboratory = LaboratoryFactory(institution=institution)
    session.add(laboratory)
    await session.flush()
    affiliation = UserInstitutionalAffiliationFactory(
        user=target_user, institution=institution, laboratory=laboratory
    )
    session.add(affiliation)
    await session.commit()
    await session.refresh(laboratory)
    await session.refresh(affiliation)
    return laboratory, affiliation


def create_participant(
    client, process_id, user_id, role_key, laboratory_id=None
):
    payload = {'user_id': str(user_id), 'role_key': role_key}
    if laboratory_id is not None:
        payload['laboratory_id'] = str(laboratory_id)
    return client.post(
        f'/processes/{process_id}/participants', headers=ORIGIN, json=payload
    )


def revoke_participant(client, process_id, assignment_id):
    return client.delete(
        f'/processes/{process_id}/participants/{assignment_id}',
        headers=ORIGIN,
    )


def declare_conflict(
    client, process_id, assignment_id, has_conflict, justification='Válida'
):
    return client.post(
        f'/processes/{process_id}/participants/{assignment_id}/conflicts',
        headers=ORIGIN,
        json={'has_conflict': has_conflict, 'justification': justification},
    )


# --- A-D: designações ---


@pytest.mark.asyncio
async def test_administrator_creates_valid_individual_assignment(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    response = create_participant(
        client, process.id, other_user.id, 'study_manager'
    )
    assert response.status_code == HTTPStatus.CREATED
    body = response.json()
    assert body['user']['id'] == str(other_user.id)
    assert body['role_key'] == 'study_manager'
    assert body['active'] is True


@pytest.mark.asyncio
async def test_group_manager_cannot_designate_in_own_process(
    session, client, user, other_user
):
    """Só o BraCVAM e o Admin designam (reunião de feedback, 2026-11-18)."""
    process = await create_process(session)
    manager_assignment = AssignmentFactory(
        process=process, user=user, assigner=user, role_key='group_manager'
    )
    session.add(manager_assignment)
    await session.commit()
    authenticate(client, user)

    response = create_participant(
        client, process.id, other_user.id, 'study_manager'
    )
    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_manager_creates_laboratory_assignment_with_current_affiliation(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    laboratory, _ = await create_active_laboratory_affiliation(
        session, other_user
    )
    authenticate(client, user)

    response = create_participant(
        client, process.id, other_user.id, 'lead_laboratory', laboratory.id
    )
    assert response.status_code == HTTPStatus.CREATED
    assert response.json()['laboratory']['id'] == str(laboratory.id)


@pytest.mark.asyncio
@pytest.mark.parametrize('target', ['user', 'laboratory'])
async def test_unknown_target_returns_404_for_authorized_manager(
    session, client, user, other_user, target
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    if target == 'user':
        response = create_participant(
            client, process.id, uuid4(), 'study_manager'
        )
    else:
        response = create_participant(
            client, process.id, other_user.id, 'lead_laboratory', uuid4()
        )
    assert response.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
@pytest.mark.parametrize('target', ['user', 'laboratory'])
async def test_inactive_target_returns_409(
    session, client, user, other_user, target
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    if target == 'user':
        other_user.deleted_at = datetime.now(timezone.utc)
        session.add(other_user)
        await session.commit()
        response = create_participant(
            client, process.id, other_user.id, 'study_manager'
        )
    else:
        laboratory, _ = await create_active_laboratory_affiliation(
            session, other_user
        )
        laboratory.deleted_at = datetime.now(timezone.utc)
        session.add(laboratory)
        await session.commit()
        response = create_participant(
            client,
            process.id,
            other_user.id,
            'lead_laboratory',
            laboratory.id,
        )
    assert response.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_unknown_process_returns_404_for_global_manager(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    authenticate(client, user)

    response = create_participant(
        client, uuid4(), other_user.id, 'study_manager'
    )
    assert response.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_logically_deleted_process_returns_409(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    process.deleted_at = datetime.now(timezone.utc)
    session.add(process)
    await session.commit()
    authenticate(client, user)

    response = create_participant(
        client, process.id, other_user.id, 'study_manager'
    )
    assert response.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_missing_current_laboratory_affiliation_returns_409(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    institution = InstitutionFactory()
    session.add(institution)
    await session.flush()
    laboratory = LaboratoryFactory(institution=institution)
    session.add(laboratory)
    await session.commit()
    authenticate(client, user)

    response = create_participant(
        client, process.id, other_user.id, 'lead_laboratory', laboratory.id
    )
    assert response.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_sequential_active_duplicate_returns_409(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    first = create_participant(
        client, process.id, other_user.id, 'study_manager'
    )
    assert first.status_code == HTTPStatus.CREATED
    duplicate = create_participant(
        client, process.id, other_user.id, 'study_manager'
    )
    assert duplicate.status_code == HTTPStatus.CONFLICT
    assert duplicate.json()['detail']['code'] == 'role_already_held'


@pytest.mark.asyncio
async def test_group_manager_cannot_revoke_in_own_process(
    session, client, user, other_user
):
    process = await create_process(session)
    manager_assignment = AssignmentFactory(
        process=process, user=user, assigner=user, role_key='group_manager'
    )
    target = AssignmentFactory(
        process=process,
        user=other_user,
        assigner=user,
        role_key='study_manager',
    )
    session.add_all([manager_assignment, target])
    await session.commit()
    authenticate(client, user)

    response = revoke_participant(client, process.id, target.id)
    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_repeated_revocation_returns_409(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, created['id'])

    second = revoke_participant(client, process.id, created['id'])
    assert second.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_new_equivalent_assignment_after_revocation_returns_201(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    first = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, first['id'])

    second = create_participant(
        client, process.id, other_user.id, 'study_manager'
    )
    assert second.status_code == HTTPStatus.CREATED
    assert second.json()['id'] != first['id']


@pytest.mark.asyncio
async def test_manager_listing_returns_all_active_cycles(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    create_participant(client, process.id, other_user.id, 'study_manager')
    create_participant(client, process.id, user.id, 'statistician')

    listed = client.get(f'/processes/{process.id}/participants')
    assert listed.status_code == HTTPStatus.OK
    assert {item['role_key'] for item in listed.json()['data']} == {
        'study_manager',
        'statistician',
    }


@pytest.mark.asyncio
async def test_participant_listing_returns_only_own_cycles(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    create_participant(client, process.id, other_user.id, 'study_manager')
    create_participant(client, process.id, user.id, 'statistician')

    authenticate(client, other_user)
    listed = client.get(f'/processes/{process.id}/participants')
    assert listed.status_code == HTTPStatus.OK
    assert [item['user']['id'] for item in listed.json()['data']] == [
        str(other_user.id)
    ]


@pytest.mark.asyncio
async def test_listing_signals_null_conflict_without_declaration(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    create_participant(client, process.id, other_user.id, 'study_manager')

    listed = client.get(f'/processes/{process.id}/participants')
    assert listed.json()['data'][0]['has_conflict'] is None


@pytest.mark.asyncio
async def test_listing_signals_ineffective_after_losing_affiliation(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    laboratory, affiliation = await create_active_laboratory_affiliation(
        session, other_user
    )
    authenticate(client, user)
    create_participant(
        client, process.id, other_user.id, 'lead_laboratory', laboratory.id
    )

    affiliation.deleted_at = datetime.now(timezone.utc)
    session.add(affiliation)
    await session.commit()

    listed = client.get(f'/processes/{process.id}/participants')
    assert listed.json()['data'][0]['effective'] is False


@pytest.mark.asyncio
async def test_manager_listing_signals_true_conflict_after_current_declaration(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    declare_conflict(client, process.id, created['id'], True)

    authenticate(client, user)
    listed = client.get(f'/processes/{process.id}/participants')
    assert listed.json()['data'][0]['has_conflict'] is True


# --- A-C: conflito e histórico ---


@pytest.mark.asyncio
async def test_owner_declares_conflict_on_active_assignment(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    response = declare_conflict(client, process.id, created['id'], True)
    assert response.status_code == HTTPStatus.CREATED
    assert response.json()['has_conflict'] is True


@pytest.mark.asyncio
async def test_owner_declares_absence_of_conflict_preserving_previous(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    first = declare_conflict(client, process.id, created['id'], True)
    second = declare_conflict(client, process.id, created['id'], False)
    assert second.status_code == HTTPStatus.CREATED

    authenticate(client, user)
    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    item = next(
        i for i in history['data'] if i['assignment']['id'] == created['id']
    )
    assert len(item['declarations']) == 2
    assert item['declarations'][0]['id'] == first.json()['id']


@pytest.mark.asyncio
async def test_other_user_cannot_declare_on_behalf_of_owner(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    third_user = UserFactory()
    session.add(third_user)
    await session.commit()
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, third_user)
    response = declare_conflict(client, process.id, created['id'], True)
    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_owner_cannot_declare_on_revoked_cycle(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, created['id'])

    authenticate(client, other_user)
    response = declare_conflict(client, process.id, created['id'], True)
    assert response.status_code == HTTPStatus.CONFLICT


@pytest.mark.asyncio
async def test_manager_history_exposes_declaration_justification(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    declare_conflict(client, process.id, created['id'], True, 'Motivo claro')

    authenticate(client, user)
    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    item = next(
        i for i in history['data'] if i['assignment']['id'] == created['id']
    )
    assert item['declarations'][0]['justification'] == 'Motivo claro'


@pytest.mark.asyncio
async def test_owner_history_exposes_own_declaration_justification(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    declare_conflict(
        client, process.id, created['id'], True, 'Motivo do titular'
    )
    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    item = next(
        i for i in history['data'] if i['assignment']['id'] == created['id']
    )
    assert item['declarations'][0]['justification'] == 'Motivo do titular'


@pytest.mark.asyncio
async def test_manager_history_includes_active_and_revoked_cycles(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    first = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, first['id'])
    second = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    ids = {item['assignment']['id'] for item in history['data']}
    assert {first['id'], second['id']}.issubset(ids)


@pytest.mark.asyncio
async def test_participant_history_includes_only_own_cycles(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    other_cycle = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    create_participant(client, process.id, user.id, 'statistician')

    authenticate(client, other_user)
    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    ids = {item['assignment']['id'] for item in history['data']}
    assert ids == {other_cycle['id']}


@pytest.mark.asyncio
async def test_history_orders_cycles_by_assignment_descending(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    first = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, first['id'])
    create_participant(client, process.id, other_user.id, 'statistician')

    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    assert history['data'][0]['assignment']['role_key'] == 'statistician'
    assert history['data'][1]['assignment']['role_key'] == 'study_manager'


@pytest.mark.asyncio
async def test_history_orders_declarations_ascending(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    declare_conflict(client, process.id, created['id'], True, 'Primeira')
    declare_conflict(client, process.id, created['id'], False, 'Segunda')

    authenticate(client, user)
    history = client.get(
        f'/processes/{process.id}/participants/history'
    ).json()
    item = next(
        i for i in history['data'] if i['assignment']['id'] == created['id']
    )
    assert [d['justification'] for d in item['declarations']] == [
        'Primeira',
        'Segunda',
    ]


@pytest.mark.asyncio
async def test_history_pagination_rejects_per_page_above_maximum(
    session, client, user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    response = client.get(
        f'/processes/{process.id}/participants/history?per_page=101'
    )
    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_history_pagination_applies_pages_without_repeats(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    for role in ('study_manager', 'statistician', 'peer_reviewer'):
        created = create_participant(client, process.id, other_user.id, role)
        revoke_participant(client, process.id, created.json()['id'])

    first_page = client.get(
        f'/processes/{process.id}/participants/history?page=1&per_page=1'
    ).json()
    second_page = client.get(
        f'/processes/{process.id}/participants/history?page=2&per_page=1'
    ).json()
    all_items = client.get(
        f'/processes/{process.id}/participants/history?per_page=100'
    ).json()

    combined_ids = [
        first_page['data'][0]['assignment']['id'],
        second_page['data'][0]['assignment']['id'],
    ]
    assert combined_ids == [
        item['assignment']['id'] for item in all_items['data'][:2]
    ]
    assert len(set(combined_ids)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'scenario', ['foreign_assignment', 'unknown_assignment']
)
async def test_owner_forbidden_response_matches_for_foreign_and_unknown(
    session, client, user, other_user, scenario
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, user.id, 'statistician'
    ).json()

    authenticate(client, other_user)
    if scenario == 'foreign_assignment':
        response = declare_conflict(client, process.id, created['id'], True)
    else:
        response = declare_conflict(client, process.id, uuid4(), True)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json() == {
        'detail': {
            'code': 'forbidden',
            'message': 'Sem permissão para esta ação.',
        }
    }


# --- A-A: auditoria das mutações ---


@pytest.mark.asyncio
async def test_assignment_creation_records_required_event_context(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    event = await session.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == 'PARTICIPANT_ASSIGNED',
            AuditEvent.process_instance_id == process.id,
        )
    )
    assert event.context_data['assignment_id'] == created['id']
    assert event.context_data['participant_user_id'] == str(other_user.id)
    assert event.context_data['role_key'] == 'study_manager'
    assert event.context_data['result'] == 'success'
    assert event.context_data['source'] == 'api'


@pytest.mark.asyncio
async def test_revocation_records_required_event_context(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, created['id'])

    event = await session.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == 'PARTICIPANT_REVOKED',
            AuditEvent.process_instance_id == process.id,
        )
    )
    assert event.context_data['assignment_id'] == created['id']
    assert event.context_data['result'] == 'success'
    assert event.context_data['source'] == 'api'


@pytest.mark.asyncio
async def test_conflict_declaration_records_required_event_context(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, other_user)
    declare_conflict(client, process.id, created['id'], True, 'Motivo')

    event = await session.scalar(
        select(AuditEvent).where(
            AuditEvent.event_type == 'CONFLICT_DECLARED',
            AuditEvent.process_instance_id == process.id,
        )
    )
    assert event.context_data['assignment_id'] == created['id']
    assert event.context_data['has_conflict'] is True
    assert event.context_data['justification'] == 'Motivo'


@pytest.mark.asyncio
async def test_rejected_duplicate_assignment_does_not_record_new_event(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    process_id = process.id
    authenticate(client, user)
    create_participant(client, process_id, other_user.id, 'study_manager')
    duplicate = create_participant(
        client, process_id, other_user.id, 'study_manager'
    )
    assert duplicate.json()['detail']['code'] == 'role_already_held'

    count = await session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type == 'PARTICIPANT_ASSIGNED',
            AuditEvent.process_instance_id == process_id,
        )
    )
    assert count == 1


@pytest.mark.asyncio
async def test_rejected_repeated_revocation_does_not_record_new_event(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()
    revoke_participant(client, process.id, created['id'])
    revoke_participant(client, process.id, created['id'])

    count = await session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type == 'PARTICIPANT_REVOKED',
            AuditEvent.process_instance_id == process.id,
        )
    )
    assert count == 1


@pytest.mark.asyncio
async def test_rejected_third_party_declaration_does_not_record_event(
    session, client, user, other_user
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    third_user = UserFactory()
    session.add(third_user)
    await session.commit()
    authenticate(client, user)
    created = create_participant(
        client, process.id, other_user.id, 'study_manager'
    ).json()

    authenticate(client, third_user)
    declare_conflict(client, process.id, created['id'], True)

    count = await session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type == 'CONFLICT_DECLARED',
            AuditEvent.process_instance_id == process.id,
        )
    )
    assert count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize('cause', ['unknown_target', 'missing_affiliation'])
async def test_rejected_assignment_does_not_record_event(
    session, client, user, other_user, cause
):
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    if cause == 'unknown_target':
        create_participant(client, process.id, uuid4(), 'study_manager')
    else:
        institution = InstitutionFactory()
        session.add(institution)
        await session.flush()
        laboratory = LaboratoryFactory(institution=institution)
        session.add(laboratory)
        await session.commit()
        create_participant(
            client,
            process.id,
            other_user.id,
            'lead_laboratory',
            laboratory.id,
        )

    count = await session.scalar(
        select(func.count())
        .select_from(AuditEvent)
        .where(
            AuditEvent.event_type == 'PARTICIPANT_ASSIGNED',
            AuditEvent.process_instance_id == process.id,
        )
    )
    assert count == 0


# ==========================================
# Spec 028 — matriz de autorização por papel + fechamento de etapa
# ==========================================


async def _process_in_planning_phase(client, session, bracvam_user):
    """Processo real na Fase 2 (Composição da Governança), via API real.

    Usa o template oficial `validated_method_dossier` (v4, Spec 028) —
    bootstrap + submissão + aprovação de triagem, mesmo padrão usado pela
    Spec 017 para validar o motor de roteiro ponta a ponta.
    """
    await bootstrap_all_templates(session)
    proponente = UserFactory()
    session.add(proponente)
    await session.commit()

    authenticate(client, proponente)
    resp = client.post(
        '/processes',
        json={
            'template_key': 'validated_method_dossier',
            'title': 'Dossiê para atribuição de cargo (Spec 028)',
        },
        headers=ORIGIN,
    )
    assert resp.status_code == HTTPStatus.CREATED
    process_id = resp.json()['id']

    client.post(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json={
            'values': {
                **submission_values(),
                'method_title': 'Método para atribuição de cargo',
                'method_description': (
                    'Conceito descrito com nomenclatura atual e '
                    'detalhamento suficiente para avaliação.'
                ),
            }
        },
        headers=ORIGIN,
    )

    authenticate(client, bracvam_user)
    approve_resp = client.post(
        f'/processes/{process_id}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Aprovado.'},
        headers=ORIGIN,
    )
    assert approve_resp.status_code == HTTPStatus.OK

    return process_id, proponente


def _task_by_title(client, process_id, title):
    tasks = client.get('/tasks', params={'process_id': process_id}).json()[
        'data'
    ]
    matches = [t for t in tasks if t['title'] == title]
    return matches[0] if matches else None


@pytest.mark.asyncio
@pytest.mark.parametrize('role_key', ['sponsor', 'group_manager'])
async def test_bracvam_designates_sponsor_and_group_manager(
    client, session, bracvam_user, role_key
):
    """A-P01/A-P02: o BraCVAM designa o Patrocinador e o Grupo Gestor."""
    process_id, _proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    target = UserFactory()
    session.add(target)
    await session.commit()

    authenticate(client, bracvam_user)
    resp = create_participant(client, process_id, target.id, role_key)
    assert resp.status_code == HTTPStatus.CREATED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    'role_key', ['sponsor', 'group_manager', 'statistician']
)
async def test_proponent_cannot_designate(
    client, session, bracvam_user, role_key
):
    """A-P03: o Proponente efetivo não designa nenhum cargo."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    target = UserFactory()
    session.add(target)
    await session.commit()

    authenticate(client, proponente)
    resp = create_participant(client, process_id, target.id, role_key)
    assert resp.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_direct_designation_closes_role_assignment_activity(
    client, session, bracvam_user
):
    """A-P04/I-E01: designar group_manager fecha a etapa. As demais
    atribuições já abriram com a triagem (Spec 050, FR-001).
    """
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    target = UserFactory()
    session.add(target)
    await session.commit()

    assert (
        _task_by_title(
            client, process_id, 'Definir os integrantes do Grupo Gestor'
        )['status']
        == 'READY'
    )
    statistician_task = _task_by_title(
        client, process_id, 'Definir o Estatístico'
    )
    assert statistician_task['status'] == 'READY'

    authenticate(client, bracvam_user)
    resp = create_participant(client, process_id, target.id, 'group_manager')
    assert resp.status_code == HTTPStatus.CREATED

    gestor_task = _task_by_title(
        client, process_id, 'Definir os integrantes do Grupo Gestor'
    )
    assert gestor_task['status'] == 'COMPLETED'
    statistician_task = _task_by_title(
        client, process_id, 'Definir o Estatístico'
    )
    assert statistician_task['status'] == 'READY'
    assert statistician_task['assigned_role'] == 'bracvam'


@pytest.mark.asyncio
async def test_second_designation_of_closed_role_is_idempotent(
    client, session, bracvam_user
):
    """I-E02: uma segunda designação do mesmo papel não reprocessa o
    fechamento (sem conclusão nem ACTIVITY_UNBLOCKED novos)."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    first_target = UserFactory()
    second_target = UserFactory()
    session.add_all([first_target, second_target])
    await session.commit()

    async def _events_count():
        # Execuções da atribuição e eventos de abertura do processo: a
        # segunda designação não cria nenhum dos dois.
        runs = await session.scalar(
            select(func.count())
            .select_from(ActivityRun)
            .join(
                ActivityInstance,
                ActivityInstance.id == ActivityRun.activity_instance_id,
            )
            .where(
                ActivityInstance.process_instance_id == process_id,
                ActivityInstance.key == 'assign_group_manager',
            )
        )
        unblocked = await session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.event_type == 'ACTIVITY_UNBLOCKED',
                AuditEvent.process_instance_id == process_id,
            )
        )
        return runs, unblocked

    authenticate(client, bracvam_user)
    resp1 = create_participant(
        client, process_id, first_target.id, 'group_manager'
    )
    assert resp1.status_code == HTTPStatus.CREATED
    count_after_first = await _events_count()

    resp2 = create_participant(
        client, process_id, second_target.id, 'group_manager'
    )
    assert resp2.status_code == HTTPStatus.CREATED
    assert await _events_count() == count_after_first


@pytest.mark.asyncio
async def test_designating_role_without_declared_activity_is_noop(
    client, session
):
    """I-E03: papel sem etapa role_assignment no template não falha."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    await grant_participants_management(session, user)
    process = await create_process(session)
    authenticate(client, user)

    resp = create_participant(client, process.id, user.id, 'study_manager')
    assert resp.status_code == HTTPStatus.CREATED


@pytest.mark.asyncio
async def test_multiple_active_designations_for_same_role_are_accepted(
    client, session, bracvam_user
):
    """A-P05/FR-019: sem titularidade única, dois usuários no mesmo papel."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    first_target = UserFactory()
    second_target = UserFactory()
    session.add_all([first_target, second_target])
    await session.commit()

    authenticate(client, bracvam_user)
    resp1 = create_participant(client, process_id, first_target.id, 'sponsor')
    resp2 = create_participant(client, process_id, second_target.id, 'sponsor')
    assert resp1.status_code == HTTPStatus.CREATED
    assert resp2.status_code == HTTPStatus.CREATED


@pytest.mark.asyncio
async def test_bracvam_revokes_sponsor_designation(
    client, session, bracvam_user
):
    """A-P06: o BraCVAM revoga a designação de sponsor."""
    process_id, proponente = await _process_in_planning_phase(
        client, session, bracvam_user
    )
    target = UserFactory()
    session.add(target)
    await session.commit()

    authenticate(client, bracvam_user)
    create_resp = create_participant(client, process_id, target.id, 'sponsor')
    assignment_id = create_resp.json()['id']

    revoke_resp = revoke_participant(client, process_id, assignment_id)
    assert revoke_resp.status_code == HTTPStatus.NO_CONTENT


# ---------------------------------------------------------------------------
# Atribuição reaberta pela homologação (Spec 042, research R8 e R14)
# ---------------------------------------------------------------------------


def complete_role(client, process_id, role_key):
    return client.post(
        f'/processes/{process_id}/participants/roles/{role_key}/complete',
        headers=ORIGIN,
    )


async def _reopened_role(client, session, bracvam_user, activity_key):
    """Processo com a homologação aberta e o ponto `activity_key` reaberto."""
    ctx = await structure_process(session, bracvam_user)
    authenticate(client, bracvam_user)
    response = decide(
        client,
        ctx.process_id,
        outcome='REJECTED',
        justification='Equipe incompleta.',
        rejected_points=[{'activity_key': activity_key, 'reason': 'Rever.'}],
    )
    assert response.status_code == HTTPStatus.OK, response.text
    return ctx


async def _active_assignments(session, process_id, role_key):
    return list(
        await session.scalars(
            select(Assignment).where(
                Assignment.process_instance_id == process_id,
                Assignment.role_key == role_key,
                Assignment.revoked_at.is_(None),
            )
        )
    )


async def _new_user(session):
    other = UserFactory()
    session.add(other)
    await session.commit()
    return other


async def _assert_still_open(session, process_id, key):
    reopened = (await runs(session, process_id, key))[1]
    [task] = await run_tasks(session, reopened.id)
    assert reopened.status == 'IN_PROGRESS'
    assert task.status == 'READY'
    assert (await activity(session, process_id)).status == 'BLOCKED'


@pytest.mark.asyncio
async def test_designation_does_not_close_a_reopened_role(
    client, session, bracvam_user
):
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)

    response = create_participant(
        client, ctx.process_id, (await _new_user(session)).id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CREATED, response.text
    await _assert_still_open(session, ctx.process_id, key)


@pytest.mark.asyncio
async def test_revocation_does_not_close_a_reopened_role(
    client, session, bracvam_user
):
    key = 'assign_participating_laboratory'
    ctx = await _reopened_role(client, session, bracvam_user, key)

    response = revoke_participant(
        client, ctx.process_id, ctx.lab_assignments[1].id
    )

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text
    await _assert_still_open(session, ctx.process_id, key)


@pytest.mark.asyncio
async def test_swap_designating_before_revoking_completes_with_only_the_new(
    client, session, bracvam_user
):
    """Cenário da revisão do PR #76: a ordem da troca não importa."""
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    [old] = await _active_assignments(session, ctx.process_id, 'statistician')
    new_user = await _new_user(session)

    created = create_participant(
        client, ctx.process_id, new_user.id, 'statistician'
    )
    assert created.status_code == HTTPStatus.CREATED, created.text
    await _assert_still_open(session, ctx.process_id, key)
    revoked = revoke_participant(client, ctx.process_id, old.id)
    assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text
    await _assert_still_open(session, ctx.process_id, key)
    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {
        'activity_key': key,
        'run_number': 2,
        'status': 'COMPLETED',
    }
    assert [
        a.user_id
        for a in await _active_assignments(
            session, ctx.process_id, 'statistician'
        )
    ] == [new_user.id]
    assert (await runs(session, ctx.process_id, key))[1].status == 'COMPLETED'


@pytest.mark.asyncio
async def test_person_moved_from_another_role_completes_reopened_role(
    client, session, bracvam_user
):
    """Spec 052, US4-3 e FR-026: a Colaboradora deixa o cargo e passa a
    Estatística na reexecução, que conclui pela declaração."""
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    [collaborator] = await _active_assignments(
        session, ctx.process_id, 'collaborator'
    )
    person_id = collaborator.user_id

    revoked = revoke_participant(client, ctx.process_id, collaborator.id)
    assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text
    created = create_participant(
        client, ctx.process_id, person_id, 'statistician'
    )
    assert created.status_code == HTTPStatus.CREATED, created.text
    await _assert_still_open(session, ctx.process_id, key)
    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()['status'] == 'COMPLETED'
    assert (await runs(session, ctx.process_id, key))[1].status == 'COMPLETED'


@pytest.mark.asyncio
async def test_completion_records_who_declared_and_reopens_the_approval(
    client, session, bracvam_user
):
    key = 'assign_participating_laboratory'
    ctx = await _reopened_role(client, session, bracvam_user, key)

    response = complete_role(
        client, ctx.process_id, 'participating_laboratory'
    )

    assert response.status_code == HTTPStatus.OK, response.text
    reopened = (await runs(session, ctx.process_id, key))[1]
    [event] = await session.scalars(
        select(AuditEvent).where(
            AuditEvent.process_instance_id == ctx.process_id,
            AuditEvent.event_type == 'ROLE_ASSIGNMENT_COMPLETED',
        )
    )
    assert event.activity_run_id == reopened.id
    assert event.user_id == bracvam_user.id
    assert event.context_data == {
        'activity_key': key,
        'role_key': 'participating_laboratory',
        'run_number': 2,
    }
    approval_runs = await runs(session, ctx.process_id)
    assert [r.status for r in approval_runs] == ['COMPLETED', 'IN_PROGRESS']


@pytest.mark.asyncio
async def test_completion_of_an_empty_role_is_refused(
    client, session, bracvam_user
):
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    [old] = await _active_assignments(session, ctx.process_id, 'statistician')
    revoke_participant(client, ctx.process_id, old.id)

    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'role_without_designation'
    await _assert_still_open(session, ctx.process_id, key)


@pytest.mark.asyncio
async def test_completion_with_a_pending_invite_is_refused(
    client, session, bracvam_user
):
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    invited = client.post(
        f'/processes/{ctx.process_id}/participants/invites',
        headers=ORIGIN,
        json={
            'email': 'nova.estatistica@example.com',
            'role_key': 'statistician',
        },
    )
    assert invited.status_code == HTTPStatus.CREATED, invited.text

    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'pending_invites'
    await _assert_still_open(session, ctx.process_id, key)


@pytest.mark.asyncio
async def test_completion_of_a_completed_role_is_refused(
    client, session, bracvam_user
):
    ctx = await structure_process(session, bracvam_user)
    authenticate(client, bracvam_user)

    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'invalid_transition'
    assert len(await runs(session, ctx.process_id, 'assign_statistician')) == 1


@pytest.mark.asyncio
async def test_completion_by_someone_who_does_not_manage_the_role_is_refused(
    client, session, bracvam_user
):
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    authenticate(client, ctx.statistician)

    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.FORBIDDEN
    await _assert_still_open(session, ctx.process_id, key)


@pytest.mark.asyncio
async def test_group_manager_completes_reopened_managed_role(
    client, session, bracvam_user
):
    """Spec 050, US2: o Grupo Gestor conclui o cargo que ele gere."""
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    authenticate(client, ctx.manager)

    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()['status'] == 'COMPLETED'


@pytest.mark.asyncio
async def test_completion_of_sponsor_by_group_manager_is_refused(
    client, session, bracvam_user
):
    key = 'assign_sponsor'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    authenticate(client, ctx.manager)

    response = complete_role(client, ctx.process_id, 'sponsor')

    assert response.status_code == HTTPStatus.FORBIDDEN
    await _assert_still_open(session, ctx.process_id, key)
    assert (
        await session.scalar(
            select(AuditEvent.id).where(
                AuditEvent.process_instance_id == ctx.process_id,
                AuditEvent.event_type == 'ROLE_ASSIGNMENT_COMPLETED',
            )
        )
        is None
    )


@pytest.mark.asyncio
async def test_completion_on_a_closed_process_is_refused(
    client, session, bracvam_user
):
    key = 'assign_statistician'
    ctx = await _reopened_role(client, session, bracvam_user, key)
    process = await session.get(ProcessInstance, ctx.process_id)
    process.status = 'CLOSED'
    await session.commit()

    response = complete_role(client, ctx.process_id, 'statistician')

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'process_closed'
    await _assert_still_open(session, ctx.process_id, key)


# ---------------------------------------------------------------------------
# Um cargo por pessoa em cada processo (Spec 052, US1)
# ---------------------------------------------------------------------------


async def process_records(session, process_id):
    """O que uma ação recusada não pode gravar no processo (FR-011).

    Linhas de designação, convite, evento, alert e envio do processo, e a
    situação das execuções das atividades. Conferido no banco porque o
    usuário não observa alerts e envios de outra pessoa.
    """

    async def ids(model):
        return set(
            await session.scalars(
                select(model.id).where(model.process_instance_id == process_id)
            )
        )

    run_rows = await session.execute(
        select(ActivityRun.id, ActivityRun.status, ActivityRun.completed_at)
        .join(ActivityInstance)
        .where(ActivityInstance.process_instance_id == process_id)
    )
    return {
        'assignments': await ids(Assignment),
        'invites': await ids(RoleAssignmentInvite),
        'events': await ids(AuditEvent),
        'alerts': await ids(Alert),
        'notifications': await ids(Notification),
        'runs': set(run_rows.all()),
    }


async def _grant_profile_of(session, source_user, target_user):
    """Dá a `target_user` o perfil de acesso de `source_user`."""
    profile_id = await session.scalar(
        select(UserAccessProfile.profile_id).where(
            UserAccessProfile.user_id == source_user.id
        )
    )
    session.add(
        UserAccessProfile(user_id=target_user.id, profile_id=profile_id)
    )
    await session.commit()


async def _designated(session, client, user, other_user, role_key='sponsor'):
    """Processo com `other_user` designado em `role_key` por `user`."""
    await grant_participants_management(session, user)
    process = await create_process(session)
    process_id, target_id = process.id, other_user.id
    authenticate(client, user)
    created = create_participant(client, process_id, target_id, role_key)
    assert created.status_code == HTTPStatus.CREATED, created.text
    return process_id, target_id, created.json()


@pytest.mark.asyncio
async def test_second_role_returns_409_naming_held_role_and_records_nothing(
    session, client, user, other_user
):
    process_id, target_id, _ = await _designated(
        session, client, user, other_user
    )
    before = await process_records(session, process_id)

    response = create_participant(
        client, process_id, target_id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail'] == {
        'code': 'role_already_held',
        'message': 'O usuário já tem o cargo sponsor neste processo.',
    }
    assert await process_records(session, process_id) == before


@pytest.mark.asyncio
async def test_process_creator_cannot_receive_another_role(
    client, session, bracvam_user
):
    """US1-2: o proponente que criou o processo já ocupa um cargo."""
    await bootstrap_all_templates(session)
    proponent = UserFactory()
    session.add(proponent)
    await session.commit()
    proponent_id = proponent.id
    authenticate(client, proponent)
    created = client.post(
        '/processes',
        json={'template_key': 'validated_method_dossier', 'title': 'Método'},
        headers=ORIGIN,
    )
    assert created.status_code == HTTPStatus.CREATED, created.text

    authenticate(client, bracvam_user)
    response = create_participant(
        client, created.json()['id'], proponent_id, 'collaborator'
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'role_already_held'


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('role_key', 'lab_index'),
    [('participating_laboratory', 0), ('lead_laboratory', 1)],
)
async def test_laboratory_designation_after_participating_returns_409(
    session, client, other_user, role_key, lab_index
):
    """US1-4: participante por A, com vínculo vigente em A e em B."""
    process_id, target_id = (await create_process(session)).id, other_user.id
    labs = [
        (await create_active_laboratory_affiliation(session, other_user))[0].id
        for _ in range(2)
    ]
    manager = UserFactory()
    session.add(manager)
    await session.commit()
    await grant_participants_management(session, manager)
    authenticate(client, manager)
    first = create_participant(
        client, process_id, target_id, 'participating_laboratory', labs[0]
    )
    assert first.status_code == HTTPStatus.CREATED, first.text

    response = create_participant(
        client, process_id, target_id, role_key, labs[lab_index]
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'role_already_held'


@pytest.mark.asyncio
async def test_ineffective_active_designation_still_holds_the_role(
    session, client, user, other_user
):
    """US1-5: vínculo vencido não libera um segundo cargo."""
    await grant_participants_management(session, user)
    process = await create_process(session)
    process_id, target_id = process.id, other_user.id
    laboratory, affiliation = await create_active_laboratory_affiliation(
        session, other_user
    )
    authenticate(client, user)
    first = create_participant(
        client, process_id, target_id, 'lead_laboratory', laboratory.id
    )
    assert first.status_code == HTTPStatus.CREATED, first.text
    affiliation.deleted_at = datetime.now(timezone.utc)
    await session.commit()

    response = create_participant(client, process_id, target_id, 'sponsor')

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'role_already_held'


@pytest.mark.asyncio
async def test_same_user_can_hold_a_role_in_another_process(
    session, client, user, other_user
):
    """US1-6, FR-003."""
    _, target_id, _ = await _designated(session, client, user, other_user)
    other_process = await create_process(session)

    response = create_participant(
        client, other_process.id, target_id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CREATED, response.text


@pytest.mark.asyncio
async def test_global_profile_does_not_count_as_process_role(
    session, client, other_user, ai_eval_admin, bracvam_user
):
    """US1-7, FR-002: os perfis Admin e BraCVAM não ocupam cargo."""
    await _grant_profile_of(session, ai_eval_admin, other_user)
    await _grant_profile_of(session, bracvam_user, other_user)
    process = await create_process(session)
    authenticate(client, bracvam_user)

    response = create_participant(client, process.id, other_user.id, 'sponsor')

    assert response.status_code == HTTPStatus.CREATED, response.text


@pytest.mark.asyncio
async def test_inactive_user_with_role_gets_inactive_entity(
    session, client, user, other_user
):
    """FR-009: a conta é conferida antes da regra do cargo."""
    process_id, target_id, _ = await _designated(
        session, client, user, other_user
    )
    other_user.deleted_at = datetime.now(timezone.utc)
    await session.commit()

    response = create_participant(
        client, process_id, target_id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'inactive_entity'


@pytest.mark.asyncio
async def test_rule_comes_before_laboratory_affiliation(
    session, client, user, other_user
):
    """FR-009: sem vínculo com o laboratório, a regra responde primeiro."""
    process_id, target_id, _ = await _designated(
        session, client, user, other_user
    )
    institution = InstitutionFactory()
    session.add(institution)
    await session.flush()
    laboratory = LaboratoryFactory(institution=institution)
    session.add(laboratory)
    await session.commit()

    response = create_participant(
        client, process_id, target_id, 'lead_laboratory', laboratory.id
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'role_already_held'


@pytest.mark.asyncio
async def test_caller_who_does_not_manage_the_role_gets_403_first(
    session, client, user, other_user
):
    """Edge Cases: o cargo ocupado não chega a quem não pode designar."""
    process_id, target_id, _ = await _designated(
        session, client, user, other_user
    )
    outsider = UserFactory()
    session.add(outsider)
    await session.commit()
    authenticate(client, outsider)

    response = create_participant(
        client, process_id, target_id, 'statistician'
    )

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()['detail']['code'] == 'forbidden'


@pytest.mark.asyncio
async def test_closed_process_answers_before_the_rule(
    session, client, user, other_user
):
    process_id, target_id, _ = await _designated(
        session, client, user, other_user
    )
    process = await session.get(ProcessInstance, process_id)
    process.status = 'CLOSED'
    await session.commit()

    response = create_participant(
        client, process_id, target_id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'process_closed'


@pytest.mark.asyncio
@pytest.mark.parametrize('ended', ['revoked', 'deleted'])
async def test_ended_designation_frees_the_person_for_another_role(
    session, client, user, other_user, ended
):
    process_id, target_id, created = await _designated(
        session, client, user, other_user
    )
    if ended == 'revoked':
        revoked = revoke_participant(client, process_id, created['id'])
        assert revoked.status_code == HTTPStatus.NO_CONTENT
    else:
        assignment = await session.get(Assignment, created['id'])
        assignment.deleted_at = datetime.now(timezone.utc)
        await session.commit()

    response = create_participant(
        client, process_id, target_id, 'statistician'
    )

    assert response.status_code == HTTPStatus.CREATED, response.text
