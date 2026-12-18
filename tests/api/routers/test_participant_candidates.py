from datetime import datetime, timezone
from http import HTTPStatus

import pytest
from sqlalchemy import select

from pivma.core.access.authorization import PROCESS_PARTICIPANTS_MANAGE
from pivma.core.access.security import create_access_token
from pivma.core.bootstrap.templates import bootstrap_all_templates
from pivma.infra.db.models import (
    AccessProfile,
    AccessProfilePermission,
    Permission,
    ProcessTemplateVersion,
    UserAccessProfile,
    UserInstitutionalAffiliation,
)
from pivma.infra.settings import Settings
from tests.factories import (
    AssignmentFactory,
    InstitutionFactory,
    LaboratoryFactory,
    UserFactory,
)
from tests.factories.process_factory import (
    ProcessInstanceFactory,
    ProcessTemplateFactory,
    ProcessTemplateVersionFactory,
)


def authenticate(client, user):
    client.cookies.set(
        'access_token', create_access_token(user.id, Settings().JWT_SECRET_KEY)
    )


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


async def create_triage_approved_process(session):
    await bootstrap_all_templates(session)
    version = await session.scalar(
        select(ProcessTemplateVersion).order_by(
            ProcessTemplateVersion.version_number.desc()
        )
    )
    if version is None:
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


@pytest.mark.asyncio
async def test_candidates_lab_role_filters_affiliation_and_process(
    client, session
):
    manager = UserFactory(full_name='Gestor BraCVAM')
    lab_user = UserFactory(full_name='Ana Lab A')
    assigned_lab_user = UserFactory(full_name='Bruno Ja No Processo')
    other_lab_user = UserFactory(full_name='Carlos Lab B')
    inactive_affiliation_user = UserFactory(full_name='Daniela Inativa')
    institution = InstitutionFactory()
    session.add_all([
        manager,
        lab_user,
        assigned_lab_user,
        other_lab_user,
        inactive_affiliation_user,
        institution,
    ])
    await session.flush()

    lab_a = LaboratoryFactory(institution=institution, name='Lab A')
    lab_b = LaboratoryFactory(institution=institution, name='Lab B')
    session.add_all([lab_a, lab_b])
    await session.flush()

    inactive_aff = UserInstitutionalAffiliation(
        user_id=inactive_affiliation_user.id,
        institution_id=institution.id,
        laboratory_id=lab_a.id,
    )
    inactive_aff.deleted_at = datetime.now(timezone.utc)
    session.add_all([
        UserInstitutionalAffiliation(
            user_id=lab_user.id,
            institution_id=institution.id,
            laboratory_id=lab_a.id,
        ),
        UserInstitutionalAffiliation(
            user_id=assigned_lab_user.id,
            institution_id=institution.id,
            laboratory_id=lab_a.id,
        ),
        UserInstitutionalAffiliation(
            user_id=other_lab_user.id,
            institution_id=institution.id,
            laboratory_id=lab_b.id,
        ),
        inactive_aff,
    ])
    await session.commit()

    await grant_participants_management(session, manager)
    process = await create_triage_approved_process(session)
    session.add(
        AssignmentFactory(
            process=process,
            user=assigned_lab_user,
            role_key='statistician',
            assigned_by=manager.id,
        )
    )
    await session.commit()

    authenticate(client, manager)
    resp = client.get(
        f'/processes/{process.id}/participants/candidates',
        params={
            'role_key': 'participating_laboratory',
            'laboratory_id': str(lab_a.id),
        },
    )
    assert resp.status_code == HTTPStatus.OK
    ids = [item['id'] for item in resp.json()['data']]
    assert ids == [str(lab_user.id)]


@pytest.mark.asyncio
async def test_candidates_allows_group_manager_and_forbids_outsider(
    client, session
):
    group_manager = UserFactory(full_name='Grupo Gestor')
    outsider = UserFactory(full_name='Sem Permissao')
    candidate = UserFactory(full_name='Representante Lab')
    institution = InstitutionFactory()
    session.add_all([group_manager, outsider, candidate, institution])
    await session.flush()

    lab = LaboratoryFactory(institution=institution, name='Lab Teste')
    session.add(lab)
    await session.flush()
    session.add(
        UserInstitutionalAffiliation(
            user_id=candidate.id,
            institution_id=institution.id,
            laboratory_id=lab.id,
        )
    )
    await session.commit()

    process = await create_triage_approved_process(session)
    session.add(
        AssignmentFactory(
            process=process,
            user=group_manager,
            role_key='group_manager',
            assigned_by=group_manager.id,
        )
    )
    await session.commit()

    authenticate(client, group_manager)
    ok_resp = client.get(
        f'/processes/{process.id}/participants/candidates',
        params={
            'role_key': 'participating_laboratory',
            'laboratory_id': str(lab.id),
        },
    )
    assert ok_resp.status_code == HTTPStatus.OK
    assert [item['id'] for item in ok_resp.json()['data']] == [
        str(candidate.id)
    ]

    authenticate(client, outsider)
    forbidden_resp = client.get(
        f'/processes/{process.id}/participants/candidates',
        params={
            'role_key': 'participating_laboratory',
            'laboratory_id': str(lab.id),
        },
    )
    assert forbidden_resp.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_candidates_validates_laboratory_requirement_and_search(
    client, session
):
    manager = UserFactory(full_name='Admin')
    alice = UserFactory(full_name='Alice Estatistica')
    bob = UserFactory(full_name='Bob Outro')
    institution = InstitutionFactory()
    session.add_all([manager, alice, bob, institution])
    await session.flush()
    lab = LaboratoryFactory(institution=institution)
    session.add(lab)
    await session.commit()

    await grant_participants_management(session, manager)
    process = await create_triage_approved_process(session)
    authenticate(client, manager)

    missing_lab = client.get(
        f'/processes/{process.id}/participants/candidates',
        params={'role_key': 'participating_laboratory'},
    )
    assert missing_lab.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    extra_lab = client.get(
        f'/processes/{process.id}/participants/candidates',
        params={'role_key': 'statistician', 'laboratory_id': str(lab.id)},
    )
    assert extra_lab.status_code == HTTPStatus.UNPROCESSABLE_ENTITY

    search_resp = client.get(
        f'/processes/{process.id}/participants/candidates',
        params={'role_key': 'statistician', 'search': 'Alice'},
    )
    assert search_resp.status_code == HTTPStatus.OK
    assert [item['id'] for item in search_resp.json()['data']] == [
        str(alice.id)
    ]
