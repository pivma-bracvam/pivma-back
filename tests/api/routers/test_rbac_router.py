from datetime import datetime
from http import HTTPStatus

import pytest
import pytest_asyncio

from pivma.core.access.authorization import ADMINISTRATIVE_PERMISSIONS
from pivma.core.access.security import create_access_token
from pivma.infra.db.models import (
    AccessProfile,
    AccessProfilePermission,
    Permission,
    RbacChange,
    UserAccessProfile,
)
from pivma.infra.settings import Settings

TRUSTED_ORIGIN = {'Origin': 'https://testserver'}


@pytest_asyncio.fixture
async def rbac_administrator(session, user):
    permissions = [
        Permission(code=code, description=f'Permission {code}')
        for code in sorted(ADMINISTRATIVE_PERMISSIONS)
    ]
    profile = AccessProfile(
        system_key='administrator',
        name='Administrador',
        description='RBAC administrator',
    )
    session.add_all([*permissions, profile])
    await session.flush()
    session.add_all(
        [
            AccessProfilePermission(
                profile_id=profile.id, permission_id=permission.id
            )
            for permission in permissions
        ]
        + [UserAccessProfile(user_id=user.id, profile_id=profile.id)]
    )
    await session.commit()
    return user


def authenticate(client, user) -> str:
    token = create_access_token(user.id, Settings().JWT_SECRET_KEY)
    client.cookies.set('access_token', token)
    return token


def create_profile(client, **overrides) -> dict:
    payload = {
        'name': 'Research reader',
        'description': 'May inspect RBAC data',
        'permission_codes': ['rbac.read'],
    }
    payload.update(overrides)
    response = client.post(
        '/rbac/profiles', headers=TRUSTED_ORIGIN, json=payload
    )
    return response.json()


def grant_assignment(client, user_id, profile_id):
    return client.post(
        f'/rbac/users/{user_id}/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
    )


def test_create_profile_returns_permission_codes_and_created_by(
    client, rbac_administrator
):
    authenticate(client, rbac_administrator)

    response = client.post(
        '/rbac/profiles',
        headers=TRUSTED_ORIGIN,
        json={
            'name': 'Research reader',
            'description': 'May inspect RBAC data',
            'permission_codes': ['rbac.read'],
        },
    )

    assert response.status_code == HTTPStatus.CREATED
    profile = response.json()
    assert profile['permission_codes'] == ['rbac.read']
    assert profile['created_by'] == str(rbac_administrator.id)


def test_update_profile_changes_description_and_sets_updated_by(
    client, rbac_administrator
):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']

    response = client.patch(
        f'/rbac/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
        json={'description': 'Updated reader description'},
    )

    assert response.status_code == HTTPStatus.OK
    assert response.json()['description'] == 'Updated reader description'
    assert response.json()['updated_by'] == str(rbac_administrator.id)


def test_grant_assignment_returns_created_link_with_created_by(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']

    response = grant_assignment(client, other_user.id, profile_id)

    assert response.status_code == HTTPStatus.CREATED
    assignment = response.json()
    assert assignment['user_id'] == str(other_user.id)
    assert assignment['profile_id'] == profile_id
    assert assignment['created_by'] == str(rbac_administrator.id)


def test_get_user_access_lists_active_profiles_and_effective_permissions(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']
    grant_assignment(client, other_user.id, profile_id)

    response = client.get(f'/rbac/users/{other_user.id}/access')

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {
        'user_id': str(other_user.id),
        'profiles': [
            {'id': profile_id, 'name': 'Research reader', 'active': True}
        ],
        'effective_permissions': ['rbac.read'],
    }


@pytest.mark.asyncio
async def test_administrator_profile_lists_permission_never_composed(
    client, rbac_administrator, session
):
    """Spec 023: Admin cobre toda `Permission`, sem composição explícita."""
    session.add(Permission(code='future.feature', description='future'))
    await session.commit()
    authenticate(client, rbac_administrator)

    response = client.get('/rbac/profiles')

    assert response.status_code == HTTPStatus.OK
    admin_profile = next(
        item
        for item in response.json()['data']
        if item['name'] == 'Administrador'
    )
    assert 'future.feature' in admin_profile['permission_codes']


def test_change_history_lists_recorded_actions_ordered_by_occurred_at_desc(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']
    client.patch(
        f'/rbac/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
        json={'description': 'Updated reader description'},
    )
    grant_assignment(client, other_user.id, profile_id)

    response = client.get('/rbac/changes')

    assert response.status_code == HTTPStatus.OK
    changes = response.json()['data']
    assert {
        'profile.created',
        'profile.updated',
        'profile.permissions_replaced',
        'assignment.granted',
    }.issubset({item['action'] for item in changes})
    assert [(item['occurred_at'], item['id']) for item in changes] == sorted(
        [(item['occurred_at'], item['id']) for item in changes], reverse=True
    )
    for item in changes:
        assert item['actor_user_id'] == str(rbac_administrator.id)
        datetime.fromisoformat(item['occurred_at'])


def test_revoke_assignment_returns_no_content(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']
    grant_assignment(client, other_user.id, profile_id)

    response = client.delete(
        f'/rbac/users/{other_user.id}/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
    )

    assert response.status_code == HTTPStatus.NO_CONTENT


def test_deactivate_profile_returns_no_content(client, rbac_administrator):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']

    response = client.delete(
        f'/rbac/profiles/{profile_id}', headers=TRUSTED_ORIGIN
    )

    assert response.status_code == HTTPStatus.NO_CONTENT


def test_change_history_includes_deactivation_and_revocation_actions(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_id = create_profile(client)['id']
    grant_assignment(client, other_user.id, profile_id)
    client.delete(
        f'/rbac/users/{other_user.id}/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
    )
    client.delete(f'/rbac/profiles/{profile_id}', headers=TRUSTED_ORIGIN)

    response = client.get('/rbac/changes')

    assert response.status_code == HTTPStatus.OK
    assert {
        'profile.deactivated',
        'assignment.revoked',
    }.issubset({item['action'] for item in response.json()['data']})


def test_revocation_takes_effect_on_next_request_with_same_cookie(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_response = client.post(
        '/rbac/profiles',
        headers=TRUSTED_ORIGIN,
        json={
            'name': 'Temporary reader',
            'description': 'Temporary read access',
            'permission_codes': ['rbac.read'],
        },
    )
    profile_id = profile_response.json()['id']
    grant_response = client.post(
        f'/rbac/users/{other_user.id}/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
    )
    assert grant_response.status_code == HTTPStatus.CREATED

    target_token = authenticate(client, other_user)
    allowed_response = client.get('/rbac/permissions')
    assert allowed_response.status_code == HTTPStatus.OK

    authenticate(client, rbac_administrator)
    revoke_response = client.delete(
        f'/rbac/users/{other_user.id}/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
    )
    assert revoke_response.status_code == HTTPStatus.NO_CONTENT

    client.cookies.set('access_token', target_token)
    denied_response = client.get('/rbac/permissions')
    assert denied_response.status_code == HTTPStatus.FORBIDDEN
    assert denied_response.json() == {
        'detail': {
            'code': 'forbidden',
            'message': 'Sem permissão para esta ação.',
        }
    }


def test_inactive_profile_takes_effect_on_next_request_with_same_cookie(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile_response = client.post(
        '/rbac/profiles',
        headers=TRUSTED_ORIGIN,
        json={
            'name': 'Expiring reader',
            'description': 'Read access from an active profile',
            'permission_codes': ['rbac.read'],
        },
    )
    profile_id = profile_response.json()['id']
    client.post(
        f'/rbac/users/{other_user.id}/profiles/{profile_id}',
        headers=TRUSTED_ORIGIN,
    )

    target_token = authenticate(client, other_user)
    assert client.get('/rbac/permissions').status_code == HTTPStatus.OK

    authenticate(client, rbac_administrator)
    deactivate_response = client.delete(
        f'/rbac/profiles/{profile_id}', headers=TRUSTED_ORIGIN
    )
    assert deactivate_response.status_code == HTTPStatus.NO_CONTENT

    client.cookies.set('access_token', target_token)
    denied_response = client.get('/rbac/permissions')
    assert denied_response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_change_history_exposes_bootstrap_with_null_actor(
    client, session, rbac_administrator
):
    bootstrap_change = RbacChange(
        action='bootstrap.admin_assigned',
        target_type='assignment',
        target_id=rbac_administrator.id,
    )
    session.add(bootstrap_change)
    await session.commit()
    await session.refresh(bootstrap_change)
    authenticate(client, rbac_administrator)

    response = client.get('/rbac/changes')

    assert response.status_code == HTTPStatus.OK
    item = next(
        change
        for change in response.json()['data']
        if change['id'] == str(bootstrap_change.id)
    )
    assert item['action'] == 'bootstrap.admin_assigned'
    assert item['target_type'] == 'assignment'
    assert item['actor_user_id'] is None
    datetime.fromisoformat(item['occurred_at'])


# --- Spec 053, US3: auditoria com nome no detalhe, listagem enxuta ---


def _person(user):
    return {
        'id': str(user.id),
        'username': user.username,
        'full_name': user.full_name,
    }


def test_profile_create_and_update_bring_audit_refs_but_list_does_not(
    client, rbac_administrator
):
    authenticate(client, rbac_administrator)

    created = create_profile(client)
    updated = client.patch(
        f'/rbac/profiles/{created["id"]}',
        headers=TRUSTED_ORIGIN,
        json={'description': 'Outra descrição'},
    ).json()

    assert created['created_by_user'] == _person(rbac_administrator)
    assert created['updated_by_user'] is None
    assert updated['updated_by_user'] == _person(rbac_administrator)
    assert updated['updated_by'] == updated['updated_by_user']['id']
    listed = next(
        p
        for p in client.get('/rbac/profiles').json()['data']
        if p['id'] == created['id']
    )
    assert 'created_by_user' not in listed
    assert listed['created_by'] == str(rbac_administrator.id)


def test_grant_assignment_brings_person_profile_and_audit_refs(
    client, rbac_administrator, other_user
):
    authenticate(client, rbac_administrator)
    profile = create_profile(client)

    assignment = grant_assignment(client, other_user.id, profile['id']).json()

    assert assignment['user'] == _person(other_user)
    assert assignment['profile'] == {
        'id': profile['id'],
        'name': profile['name'],
        'active': True,
    }
    assert assignment['created_by_user'] == _person(rbac_administrator)
    assert assignment['deleted_by_user'] is None
    assert assignment['user_id'] == assignment['user']['id']
    assert assignment['profile_id'] == assignment['profile']['id']
    assert other_user.email not in str(assignment)


@pytest.mark.asyncio
async def test_change_history_brings_actor_ref(
    client, session, rbac_administrator
):
    authenticate(client, rbac_administrator)
    create_profile(client)
    bootstrap_change = RbacChange(
        action='bootstrap.admin_assigned',
        target_type='assignment',
        target_id=rbac_administrator.id,
    )
    session.add(bootstrap_change)
    await session.commit()

    changes = client.get('/rbac/changes').json()['data']

    created = next(c for c in changes if c['action'] == 'profile.created')
    assert created['actor'] == _person(rbac_administrator)
    assert created['actor_user_id'] == created['actor']['id']
    bootstrap = next(c for c in changes if c['id'] == str(bootstrap_change.id))
    assert bootstrap['actor'] is None
