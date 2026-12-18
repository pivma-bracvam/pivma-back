import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http import HTTPStatus
from threading import Barrier
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.app import app
from pivma.core.access.authorization import PROCESS_PARTICIPANTS_MANAGE
from pivma.core.access.security import create_access_token
from pivma.core.services.governance.invites import hash_invite_token
from pivma.infra.db.models import (
    AccessProfile,
    AccessProfilePermission,
    Alert,
    Assignment,
    AuditEvent,
    Notification,
    Permission,
    ProcessInstance,
    ProcessTemplate,
    ProcessTemplateVersion,
    RoleAssignmentInvite,
    User,
    UserAccessProfile,
)
from pivma.infra.db.session import get_session
from pivma.infra.settings import Settings, get_settings
from tests.conftest import email_settings


def run_concurrently(client: TestClient, requests):
    barrier = Barrier(2)

    def run(request):
        barrier.wait()
        return request(client)

    with ThreadPoolExecutor(2) as executor:
        return list(executor.map(run, requests))


async def setup_actor(engine) -> tuple[UUID, UUID, UUID]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        suffix = uuid4().hex
        actor = User(
            username=f'participant-actor-{suffix}',
            email=f'participant-actor-{suffix}@test.com',
            password_hash='unused',
            full_name=f'Participant Actor {suffix}',
        )
        permission = Permission(
            code=PROCESS_PARTICIPANTS_MANAGE,
            description='Concurrent participant management',
        )
        profile = AccessProfile(name=f'Participants {suffix}', description='')
        session.add_all([actor, permission, profile])
        await session.flush()
        session.add_all([
            AccessProfilePermission(
                profile_id=profile.id, permission_id=permission.id
            ),
            UserAccessProfile(user_id=actor.id, profile_id=profile.id),
        ])
        await session.commit()
        return actor.id, profile.id, permission.id


async def setup_process_and_target(engine) -> tuple[UUID, UUID]:
    async with AsyncSession(engine, expire_on_commit=False) as session:
        suffix = uuid4().hex
        target = User(
            username=f'participant-target-{suffix}',
            email=f'participant-target-{suffix}@test.com',
            password_hash='unused',
            full_name=f'Participant Target {suffix}',
        )
        template = ProcessTemplate(
            key=f'concurrency-{suffix}', name='Concurrency template'
        )
        session.add_all([target, template])
        await session.flush()
        version = ProcessTemplateVersion(
            template_id=template.id, version_number=1, definition_payload={}
        )
        session.add(version)
        await session.flush()
        process = ProcessInstance(
            template_version_id=version.id,
            code=f'CONC-{suffix[:20]}',
            title='Processo de concorrência',
        )
        session.add(process)
        await session.commit()
        return target.id, process.id


async def cleanup(
    engine,
    actor: tuple[UUID, UUID, UUID],
    target: tuple[UUID, UUID],
):
    actor_id, profile_id, permission_id = actor
    target_id, process_id = target
    async with AsyncSession(engine) as session:
        for model in (Alert, Notification, RoleAssignmentInvite):
            await session.execute(
                delete(model).where(model.process_instance_id == process_id)
            )
        await session.execute(
            delete(AuditEvent).where(
                AuditEvent.process_instance_id == process_id
            )
        )
        await session.execute(
            delete(Assignment).where(
                Assignment.process_instance_id == process_id
            )
        )
        process = await session.get(ProcessInstance, process_id)
        version_id = process.template_version_id if process else None
        await session.execute(
            delete(ProcessInstance).where(ProcessInstance.id == process_id)
        )
        if version_id is not None:
            version = await session.get(ProcessTemplateVersion, version_id)
            template_id = version.template_id if version else None
            await session.execute(
                delete(ProcessTemplateVersion).where(
                    ProcessTemplateVersion.id == version_id
                )
            )
            if template_id is not None:
                await session.execute(
                    delete(ProcessTemplate).where(
                        ProcessTemplate.id == template_id
                    )
                )
        await session.execute(
            delete(UserAccessProfile).where(
                UserAccessProfile.user_id == actor_id
            )
        )
        await session.execute(
            delete(AccessProfilePermission).where(
                AccessProfilePermission.profile_id == profile_id
            )
        )
        await session.execute(
            delete(AccessProfile).where(AccessProfile.id == profile_id)
        )
        await session.execute(
            delete(Permission).where(Permission.id == permission_id)
        )
        await session.execute(
            delete(User).where(User.id.in_([actor_id, target_id]))
        )
        await session.commit()


def test_concurrent_equivalent_assignments_create_one_active_cycle(engine):
    actor_id, profile_id, permission_id = asyncio.run(setup_actor(engine))
    target_id, process_id = asyncio.run(setup_process_and_target(engine))

    async def independent_session():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = independent_session
    try:
        headers = {
            'Cookie': 'access_token='
            + create_access_token(actor_id, Settings().JWT_SECRET_KEY),
            'Origin': 'https://testserver',
        }
        path = f'/processes/{process_id}/participants'
        with TestClient(app, base_url='https://testserver') as client:
            responses = run_concurrently(
                client,
                (
                    lambda current: current.post(
                        path,
                        headers=headers,
                        json={
                            'user_id': str(target_id),
                            'role_key': 'study_manager',
                        },
                    ),
                    lambda current: current.post(
                        path,
                        headers=headers,
                        json={
                            'user_id': str(target_id),
                            'role_key': 'study_manager',
                        },
                    ),
                ),
            )
        assert sorted(item.status_code for item in responses) == [
            HTTPStatus.CREATED,
            HTTPStatus.CONFLICT,
        ]

        async def count_active():
            async with AsyncSession(engine) as session:
                return await session.scalar(
                    select(func.count())
                    .select_from(Assignment)
                    .where(
                        Assignment.process_instance_id == process_id,
                        Assignment.user_id == target_id,
                        Assignment.role_key == 'study_manager',
                        Assignment.revoked_at.is_(None),
                        Assignment.deleted_at.is_(None),
                    )
                )

        assert asyncio.run(count_active()) == 1
    finally:
        app.dependency_overrides.clear()
        asyncio.run(
            cleanup(
                engine,
                (actor_id, profile_id, permission_id),
                (target_id, process_id),
            )
        )


def _headers(user_id):
    return {
        'Cookie': 'access_token='
        + create_access_token(user_id, Settings().JWT_SECRET_KEY),
        'Origin': 'https://testserver',
    }


async def setup_pending_invite(engine, process_id, target_id, actor_id, role):
    """Convite pendente para o e-mail do alvo, como o de uma conta criada
    depois do convite. Devolve o id e o token."""
    token = uuid4().hex
    async with AsyncSession(engine, expire_on_commit=False) as session:
        target = await session.get(User, target_id)
        invite = RoleAssignmentInvite(
            process_instance_id=process_id,
            role_key=role,
            email=target.email,
            token_hash=hash_invite_token(token),
            expires_at=datetime.utcnow() + timedelta(days=1),
        )
        invite.set_creation_audit(actor_id)
        session.add(invite)
        await session.commit()
        return invite.id, token


async def process_state(engine, process_id, target_id):
    """Cargos ativos do alvo, `assignment_email` enfileirados e situação
    dos convites do processo."""
    async with AsyncSession(engine) as session:
        roles = await session.scalars(
            select(Assignment.role_key).where(
                Assignment.process_instance_id == process_id,
                Assignment.user_id == target_id,
                Assignment.revoked_at.is_(None),
                Assignment.deleted_at.is_(None),
            )
        )
        emails = await session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.process_instance_id == process_id,
                Notification.kind == 'assignment_email',
            )
        )
        invites = await session.scalars(
            select(RoleAssignmentInvite.status).where(
                RoleAssignmentInvite.process_instance_id == process_id
            )
        )
        return list(roles), emails, list(invites)


def _race(engine, requests, *, settings=None, invite_role=None):
    """Corre as duas requisições contra um processo novo e limpa a base.

    `requests(ctx)` recebe ids, cabeçalhos e o token do convite pendente
    (com `invite_role`) e devolve as duas chamadas. Devolve as respostas e
    o estado do processo depois da corrida.
    """
    actor = asyncio.run(setup_actor(engine))
    target = asyncio.run(setup_process_and_target(engine))
    target_id, process_id = target
    token = None
    if invite_role is not None:
        _, token = asyncio.run(
            setup_pending_invite(
                engine, process_id, target_id, actor[0], invite_role
            )
        )

    async def independent_session():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_session] = independent_session
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: settings
    try:
        ctx = {
            'path': f'/processes/{process_id}/participants',
            'target_id': str(target_id),
            'actor': _headers(actor[0]),
            'target': _headers(target_id),
            'token': token,
        }
        with TestClient(app, base_url='https://testserver') as client:
            responses = run_concurrently(client, requests(ctx))
        return responses, asyncio.run(
            process_state(engine, process_id, target_id)
        )
    finally:
        app.dependency_overrides.clear()
        asyncio.run(cleanup(engine, actor, target))


def _designation(role):
    def request(ctx):
        return lambda current: current.post(
            ctx['path'],
            headers=ctx['actor'],
            json={'user_id': ctx['target_id'], 'role_key': role},
        )

    return request


def _designate_concurrently(engine, roles, settings=None):
    """Duas designações simultâneas do mesmo usuário, uma por cargo."""
    return _race(
        engine,
        lambda ctx: tuple(_designation(role)(ctx) for role in roles),
        settings=settings,
    )


def test_concurrent_designations_in_two_roles_keep_one(engine):
    """Spec 052, US1-8 e FR-010: a perdedora nomeia o cargo da vencedora."""
    responses, (active, _, _) = _designate_concurrently(
        engine, ('sponsor', 'statistician')
    )

    created, refused = sorted(responses, key=lambda r: r.status_code)
    assert created.status_code == HTTPStatus.CREATED
    assert refused.status_code == HTTPStatus.CONFLICT
    winner = created.json()['role_key']
    assert refused.json()['detail'] == {
        'code': 'role_already_held',
        'message': f'O usuário já tem o cargo {winner} neste processo.',
    }
    assert active == [winner]


def test_concurrent_designations_queue_one_assignment_email(engine):
    """Spec 052, US1-8: com e-mail configurado, só a vencedora avisa."""
    responses, (active, emails, _) = _designate_concurrently(
        engine, ('sponsor', 'statistician'), settings=email_settings()
    )

    assert sorted(r.status_code for r in responses) == [
        HTTPStatus.CREATED,
        HTTPStatus.CONFLICT,
    ]
    assert len(active) == 1
    assert emails == 1


def test_designation_racing_invite_acceptance_keeps_one(engine):
    """Spec 052, Edge Cases: designação direta e aceite em cargos
    diferentes. Se o aceite perde, o convite continua pendente."""

    def requests(ctx):
        return (
            _designation('sponsor')(ctx),
            lambda current: current.post(
                f'/invites/{ctx["token"]}/accept', headers=ctx['target']
            ),
        )

    responses, (active, _, invites) = _race(
        engine, requests, invite_role='collaborator'
    )

    designation, acceptance = responses
    if acceptance.status_code == HTTPStatus.CONFLICT:
        assert designation.status_code == HTTPStatus.CREATED
        loser, expected = acceptance, (['sponsor'], ['PENDING'])
    else:
        assert acceptance.status_code == HTTPStatus.OK
        assert designation.status_code == HTTPStatus.CONFLICT
        loser, expected = designation, (['collaborator'], ['ACCEPTED'])
    assert loser.json()['detail']['code'] == 'role_already_held'
    assert (active, invites) == expected
