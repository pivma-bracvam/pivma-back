"""Escritas simultâneas na avaliação do Comitê ad hoc (Spec 056, US4).

Como em `test_results_upload_concurrency.py`, os dados são confirmados fora
da transação do teste para que as requisições concorram de verdade, e todas
as tabelas são esvaziadas ao final. A trava do processo (research R9)
serializa envio, encerramento, revogação, desativação e sorteio; cada teste
confere no banco que o resultado é um dos estados possíveis e que o
encerramento acontece uma vez só.
"""

import asyncio
from datetime import datetime
from http import HTTPStatus
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.api.routers.accounts.users import deactivate_user
from pivma.app import app
from pivma.core.access.authorization import (
    ADMINISTRATIVE_PERMISSIONS,
    PROCESS_PARTICIPANTS_MANAGE,
    USERS_MANAGE,
    effective_permission_codes,
)
from pivma.infra.db.models import (
    AccessProfile,
    AdhocOpinion,
    Alert,
    Assignment,
    AuditEvent,
    BlindLabel,
    User,
    UserAccessProfile,
)
from pivma.infra.db.session import get_session
from tests.api.routers.test_participant_concurrency import run_concurrently
from tests.api.routers.test_sample_receipt_concurrency import (
    _headers,  # noqa: PLC2701
    _session_factory,  # noqa: PLC2701
    _truncate,  # noqa: PLC2701
)
from tests.factories.adhoc_evaluation_factory import (
    EVALUATOR,
    administrator,
    evaluation_process,
    evaluation_run,
    participants_manager,
    url,
)
from tests.factories.sample_factory import _user

CLOSED_EVENT = 'ADHOC_EVALUATION_CLOSED'
INACTIVE = 'inactive_entity'
OPINION = {
    'classification': 'favorable',
    'justification': 'Os dados sustentam a validação.',
}


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def _setup(engine, **options):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        ctx = await evaluation_process(session, **options)
        ctx.participants_manager = await participants_manager(session)
        ctx.administrator = await administrator(session)
        ctx.assignments = {
            user.id: await session.scalar(
                select(Assignment.id).where(
                    Assignment.process_instance_id == ctx.process_id,
                    Assignment.user_id == user.id,
                    Assignment.role_key == EVALUATOR,
                )
            )
            for user in ctx.evaluators
        }
        return ctx


def _client(engine):
    app.dependency_overrides[get_session] = _session_factory(engine)
    return TestClient(app, base_url='https://testserver')


def _sequential(engine, requests):
    """Prepara o estado, uma requisição depois da outra."""
    try:
        with _client(engine) as client:
            for request in requests:
                response = request(client)
                assert response.status_code == HTTPStatus.OK, response.text
    finally:
        app.dependency_overrides.clear()


def _run(engine, requests):
    try:
        with _client(engine) as client:
            return list(run_concurrently(client, requests))
    finally:
        app.dependency_overrides.clear()


def _save(ctx, user):
    headers = _headers(user.id)
    return lambda client: client.put(
        url(ctx.process_id, '/opinion'), json=OPINION, headers=headers
    )


def _submit(ctx, user):
    headers = _headers(user.id)
    return lambda client: client.post(
        url(ctx.process_id, '/opinion/submit'), headers=headers
    )


def _close(ctx):
    headers = _headers(ctx.group_manager.id)
    return lambda client: client.post(
        url(ctx.process_id, '/close'), headers=headers
    )


def _revoke(ctx, user):
    headers = _headers(ctx.participants_manager.id)
    target = ctx.assignments[user.id]
    return lambda client: client.delete(
        f'/processes/{ctx.process_id}/participants/{target}', headers=headers
    )


def _deactivate(ctx, user):
    headers = _headers(ctx.administrator.id)
    return lambda client: client.delete(f'/users/{user.id}', headers=headers)


def _read(ctx, user, path):
    headers = _headers(user.id)
    return lambda client: client.get(
        url(ctx.process_id, path), headers=headers
    )


async def _closed_events(engine, ctx) -> list[AuditEvent]:
    async with AsyncSession(engine) as session:
        return list(
            await session.scalars(
                select(AuditEvent).where(
                    AuditEvent.process_instance_id == ctx.process_id,
                    AuditEvent.event_type == CLOSED_EVENT,
                )
            )
        )


async def _opinions(engine, ctx) -> dict:
    async with AsyncSession(engine) as session:
        rows = await session.execute(
            select(AdhocOpinion.evaluator_user_id, AdhocOpinion.status).where(
                AdhocOpinion.process_instance_id == ctx.process_id
            )
        )
        return dict(rows.all())


def _code(response) -> str:
    return response.json()['detail']['code']


def test_two_last_submissions_close_once(engine):
    ctx = asyncio.run(_setup(engine))
    first, second = ctx.evaluators
    try:
        _sequential(engine, [_save(ctx, first), _save(ctx, second)])

        responses = _run(engine, [_submit(ctx, first), _submit(ctx, second)])

        assert [r.status_code for r in responses] == [HTTPStatus.OK] * 2
        assert asyncio.run(_opinions(engine, ctx)) == {
            first.id: 'SUBMITTED',
            second.id: 'SUBMITTED',
        }
        [event] = asyncio.run(_closed_events(engine, ctx))
        assert event.context_data == {
            'reason': 'all_submitted',
            'submitted_count': 2,
        }

        async def alerts():
            async with AsyncSession(engine) as session:
                rows = await session.execute(
                    select(Alert.user_id, func.count())
                    .where(
                        Alert.process_instance_id == ctx.process_id,
                        Alert.kind == 'adhoc_evaluation_closed',
                    )
                    .group_by(Alert.user_id)
                )
                return dict(rows.all())

        # Um alert por destinatário, conferido no banco.
        assert asyncio.run(alerts()) == {
            ctx.group_manager.id: 1,
            ctx.study_manager.id: 1,
        }
    finally:
        asyncio.run(_truncate(engine))


def test_submission_and_manager_closure_close_once(engine):
    ctx = asyncio.run(_setup(engine))
    first, second = ctx.evaluators
    try:
        _sequential(
            engine,
            [_save(ctx, first), _submit(ctx, first), _save(ctx, second)],
        )

        submitted, closed = _run(engine, [_submit(ctx, second), _close(ctx)])

        [event] = asyncio.run(_closed_events(engine, ctx))
        opinions = asyncio.run(_opinions(engine, ctx))
        # Dois estados possíveis, conferidos no banco.
        if submitted.status_code == HTTPStatus.OK:
            # O envio veio primeiro e encerrou a avaliação.
            assert closed.status_code == HTTPStatus.CONFLICT
            assert _code(closed) == 'adhoc_evaluation_closed'
            assert event.context_data['reason'] == 'all_submitted'
            assert opinions[second.id] == 'SUBMITTED'
        else:
            # A gestão encerrou primeiro.
            assert closed.status_code == HTTPStatus.OK, closed.text
            assert submitted.status_code == HTTPStatus.CONFLICT
            assert _code(submitted) == 'adhoc_evaluation_closed'
            assert event.context_data['reason'] == 'closed_by_manager'
            assert opinions[second.id] == 'DRAFT'
    finally:
        asyncio.run(_truncate(engine))


def test_revocation_and_submission_of_the_pending_close_once(engine):
    ctx = asyncio.run(_setup(engine))
    first, second = ctx.evaluators
    try:
        _sequential(
            engine,
            [_save(ctx, first), _submit(ctx, first), _save(ctx, second)],
        )

        revoked, submitted = _run(
            engine, [_revoke(ctx, second), _submit(ctx, second)]
        )

        assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text
        # O envio chega antes (200) ou depois da revogação (404: B saiu).
        assert submitted.status_code in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}
        [event] = asyncio.run(_closed_events(engine, ctx))
        expected = 2 if submitted.status_code == HTTPStatus.OK else 1
        assert event.context_data == {
            'reason': 'all_submitted',
            'submitted_count': expected,
        }
    finally:
        asyncio.run(_truncate(engine))


def test_two_first_reads_draw_the_labels_once(engine):
    ctx = asyncio.run(_setup(engine))
    first, second = ctx.evaluators
    try:
        responses = _run(
            engine,
            [_read(ctx, first, '/dataset'), _read(ctx, second, '/dataset')],
        )

        assert [r.status_code for r in responses] == [HTTPStatus.OK] * 2
        assert responses[0].json()['data'] == responses[1].json()['data']

        async def drawn():
            async with AsyncSession(engine) as session:
                labels = (
                    await session.execute(
                        select(
                            BlindLabel.subject_type,
                            BlindLabel.subject_id,
                            BlindLabel.number,
                        ).where(
                            BlindLabel.process_instance_id == ctx.process_id
                        )
                    )
                ).all()
                events = await session.scalar(
                    select(func.count())
                    .select_from(AuditEvent)
                    .where(
                        AuditEvent.process_instance_id == ctx.process_id,
                        AuditEvent.event_type == 'ADHOC_LABELS_DRAWN',
                    )
                )
                return labels, events

        labels, events = asyncio.run(drawn())
        assert events == 1
        for subject_type in ('laboratory', 'substance'):
            of_type = [row for row in labels if row[0] == subject_type]
            assert len(of_type) == 2  # noqa: PLR2004
            assert len({row[1] for row in of_type}) == len(of_type)
            assert sorted(row[2] for row in of_type) == [1, 2]
    finally:
        asyncio.run(_truncate(engine))


def test_deactivation_and_draft_save_end_in_a_valid_state(engine):
    ctx = asyncio.run(_setup(engine))
    second = ctx.evaluators[1]
    try:
        deactivated, saved = _run(
            engine, [_deactivate(ctx, second), _save(ctx, second)]
        )

        assert deactivated.status_code == HTTPStatus.NO_CONTENT
        opinions = asyncio.run(_opinions(engine, ctx))
        # Dois estados possíveis, conferidos no banco.
        if saved.status_code == HTTPStatus.OK:
            # O rascunho foi gravado antes da desativação.
            assert opinions == {second.id: 'DRAFT'}
        else:
            # A desativação veio primeiro e nada foi gravado.
            assert saved.status_code in {
                HTTPStatus.UNAUTHORIZED,
                HTTPStatus.NOT_FOUND,
            }, saved.text
            assert opinions == {}
    finally:
        asyncio.run(_truncate(engine))


def test_two_revocations_close_once(engine):
    ctx = asyncio.run(_setup(engine, evaluator_count=3))
    first, second, third = ctx.evaluators
    try:
        _sequential(engine, [_save(ctx, first), _submit(ctx, first)])

        responses = _run(engine, [_revoke(ctx, second), _revoke(ctx, third)])

        assert [r.status_code for r in responses] == [
            HTTPStatus.NO_CONTENT
        ] * 2

        async def revoked():
            async with AsyncSession(engine) as session:
                return set(
                    await session.scalars(
                        select(Assignment.user_id).where(
                            Assignment.process_instance_id == ctx.process_id,
                            Assignment.role_key == EVALUATOR,
                            Assignment.revoked_at.is_not(None),
                        )
                    )
                )

        assert asyncio.run(revoked()) == {second.id, third.id}
        [event] = asyncio.run(_closed_events(engine, ctx))
        assert event.context_data == {
            'reason': 'all_submitted',
            'submitted_count': 1,
        }
    finally:
        asyncio.run(_truncate(engine))


def test_designation_and_global_profile_never_both_land(engine):
    """Designar parecerista e conceder perfil Administrador à mesma pessoa
    ao mesmo tempo: a trava da linha do usuário deixa passar uma só
    (FR-028)."""
    ctx = asyncio.run(_setup(engine))

    async def prepare():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            target = await _user(session)
            profile_id = await session.scalar(
                select(UserAccessProfile.profile_id).where(
                    UserAccessProfile.user_id == ctx.administrator.id
                )
            )
            return target, profile_id

    target, profile_id = asyncio.run(prepare())
    designate_headers = _headers(ctx.participants_manager.id)
    grant_headers = _headers(ctx.administrator.id)
    try:
        responses = _run(
            engine,
            [
                lambda client: client.post(
                    f'/processes/{ctx.process_id}/participants',
                    json={'user_id': str(target.id), 'role_key': EVALUATOR},
                    headers=designate_headers,
                ),
                lambda client: client.post(
                    f'/rbac/users/{target.id}/profiles/{profile_id}',
                    headers=grant_headers,
                ),
            ],
        )

        assert sorted(r.status_code for r in responses) == [
            HTTPStatus.CREATED,
            HTTPStatus.CONFLICT,
        ]
        [refused] = [
            r for r in responses if r.status_code == HTTPStatus.CONFLICT
        ]
        assert _code(refused) == 'adhoc_evaluator_permission_conflict'

        async def landed():
            async with AsyncSession(engine) as session:
                assignment = await session.scalar(
                    select(func.count()).where(
                        Assignment.user_id == target.id,
                        Assignment.role_key == EVALUATOR,
                    )
                )
                profile = await session.scalar(
                    select(func.count()).where(
                        UserAccessProfile.user_id == target.id
                    )
                )
                return assignment + profile

        assert asyncio.run(landed()) == 1
    finally:
        asyncio.run(_truncate(engine))


def test_designation_and_profile_permission_never_both_land(engine):
    """Designar parecerista quem tem um perfil vazio e dar permissão a esse
    perfil ao mesmo tempo: o perfil e a linha do usuário travados deixam
    passar uma escrita só (FR-028)."""
    ctx = asyncio.run(_setup(engine))

    async def prepare():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            target = await _user(session)
            profile = AccessProfile(
                system_key=None, name='Perfil vazio', description='Vazio'
            )
            session.add(profile)
            await session.flush()
            session.add(
                UserAccessProfile(user_id=target.id, profile_id=profile.id)
            )
            await session.commit()
            return target, profile.id

    target, profile_id = asyncio.run(prepare())
    designate_headers = _headers(ctx.participants_manager.id)
    edit_headers = _headers(ctx.administrator.id)
    try:
        responses = _run(
            engine,
            [
                lambda client: client.post(
                    f'/processes/{ctx.process_id}/participants',
                    json={'user_id': str(target.id), 'role_key': EVALUATOR},
                    headers=designate_headers,
                ),
                lambda client: client.patch(
                    f'/rbac/profiles/{profile_id}',
                    json={'permission_codes': [PROCESS_PARTICIPANTS_MANAGE]},
                    headers=edit_headers,
                ),
            ],
        )

        codes = sorted(r.status_code for r in responses)
        assert HTTPStatus.CONFLICT in codes
        assert len([c for c in codes if c < HTTPStatus.BAD_REQUEST]) == 1
        [refused] = [
            r for r in responses if r.status_code == HTTPStatus.CONFLICT
        ]
        assert _code(refused) == 'adhoc_evaluator_permission_conflict'

        async def landed():
            async with AsyncSession(engine) as session:
                assignment = await session.scalar(
                    select(func.count()).where(
                        Assignment.user_id == target.id,
                        Assignment.role_key == EVALUATOR,
                    )
                )
                permissions = await effective_permission_codes(
                    session, target.id
                )
                return assignment + len(permissions)

        assert asyncio.run(landed()) == 1
    finally:
        asyncio.run(_truncate(engine))


ROUNDS = 5


async def _admin_profile(engine, ctx, count=ROUNDS) -> tuple[list, object]:
    """`count` contas de teste e o perfil Administrador; cada rodada usa as
    suas."""
    async with AsyncSession(engine, expire_on_commit=False) as session:
        ctx.administrator = await administrator(session)
        profile_id = await session.scalar(
            select(AccessProfile.id).where(
                AccessProfile.system_key == 'administrator'
            )
        )
        targets = [await _user(session) for _ in range(count)]
        return targets, profile_id


async def _hold_admin(engine, users, profile_id):
    """Dá o perfil Administrador às contas `users`."""
    async with AsyncSession(engine) as session:
        session.add_all(
            UserAccessProfile(user_id=u.id, profile_id=profile_id)
            for u in users
        )
        await session.commit()


def test_admin_grant_and_deactivation_of_the_same_account_never_deadlock(
    engine,
):
    """Conceder Administrador e desativar a mesma conta ao mesmo tempo: as
    duas rotas travam a conta antes do perfil, e nenhuma responde 500."""
    ctx = SimpleNamespace()
    targets, profile_id = asyncio.run(_admin_profile(engine, ctx))
    headers = _headers(ctx.administrator.id)
    try:
        for target in targets:
            grant, deactivate = _run(
                engine,
                [
                    lambda client, t=target: client.post(
                        f'/rbac/users/{t.id}/profiles/{profile_id}',
                        headers=headers,
                    ),
                    lambda client, t=target: client.delete(
                        f'/users/{t.id}', headers=headers
                    ),
                ],
            )

            assert deactivate.status_code == HTTPStatus.NO_CONTENT
            # Concessão depois da desativação: a conta já está inativa.
            assert grant.status_code in {
                HTTPStatus.CREATED,
                HTTPStatus.CONFLICT,
            }, grant.text
            if grant.status_code == HTTPStatus.CONFLICT:
                assert _code(grant) == INACTIVE
    finally:
        asyncio.run(_truncate(engine))


def test_admin_permission_edit_and_holder_deactivation_never_deadlock(
    engine,
):
    """Editar as permissões do Administrador e desativar quem o tem ao
    mesmo tempo: a edição trava só o perfil, e nenhuma responde 500."""
    ctx = SimpleNamespace()
    targets, profile_id = asyncio.run(_admin_profile(engine, ctx))
    headers = _headers(ctx.administrator.id)

    asyncio.run(_hold_admin(engine, targets, profile_id))
    codes = [*ADMINISTRATIVE_PERMISSIONS, USERS_MANAGE]
    try:
        for target in targets:
            edit, deactivate = _run(
                engine,
                [
                    lambda client: client.patch(
                        f'/rbac/profiles/{profile_id}',
                        json={'permission_codes': codes},
                        headers=headers,
                    ),
                    lambda client, t=target: client.delete(
                        f'/users/{t.id}', headers=headers
                    ),
                ],
            )

            assert edit.status_code == HTTPStatus.OK, edit.text
            assert deactivate.status_code == HTTPStatus.NO_CONTENT
    finally:
        asyncio.run(_truncate(engine))


def test_grant_to_an_account_deactivated_first_answers_inactive_entity(
    engine,
):
    """Desativação antes da concessão: a conta existe, inativa, e a
    concessão responde `409 inactive_entity` sem gravar o perfil."""
    ctx = SimpleNamespace()
    (target, *_), profile_id = asyncio.run(_admin_profile(engine, ctx))
    headers = _headers(ctx.administrator.id)
    try:
        with _client(engine) as client:
            deactivate = client.delete(f'/users/{target.id}', headers=headers)
            grant = client.post(
                f'/rbac/users/{target.id}/profiles/{profile_id}',
                headers=headers,
            )

        assert deactivate.status_code == HTTPStatus.NO_CONTENT
        assert grant.status_code == HTTPStatus.CONFLICT, grant.text
        assert _code(grant) == INACTIVE
        assert asyncio.run(_held_admin(engine, target, profile_id)) == 0
    finally:
        app.dependency_overrides.clear()
        asyncio.run(_truncate(engine))


def test_deactivation_after_the_grant_keeps_the_granted_profile(engine):
    """Concessão antes da desativação: as duas passam, e o perfil fica
    com a conta inativa, como qualquer perfil de quem é desativado."""
    ctx = SimpleNamespace()
    (target, *_), profile_id = asyncio.run(_admin_profile(engine, ctx))
    headers = _headers(ctx.administrator.id)
    try:
        with _client(engine) as client:
            grant = client.post(
                f'/rbac/users/{target.id}/profiles/{profile_id}',
                headers=headers,
            )
            deactivate = client.delete(f'/users/{target.id}', headers=headers)

        assert grant.status_code == HTTPStatus.CREATED, grant.text
        assert deactivate.status_code == HTTPStatus.NO_CONTENT
        assert asyncio.run(_held_admin(engine, target, profile_id)) == 1
    finally:
        app.dependency_overrides.clear()
        asyncio.run(_truncate(engine))


async def _held_admin(engine, user, profile_id) -> int:
    async with AsyncSession(engine) as session:
        return await session.scalar(
            select(func.count())
            .select_from(UserAccessProfile)
            .where(
                UserAccessProfile.user_id == user.id,
                UserAccessProfile.profile_id == profile_id,
                UserAccessProfile.deleted_at.is_(None),
            )
        )


def test_admin_grant_by_an_author_being_deactivated_never_deadlocks(engine):
    """Um administrador concede o Administrador enquanto outro desativa a
    conta dele: a concessão trava o autor antes do perfil. Se a
    desativação vence, a concessão de quem já saiu responde `401`."""
    ctx = SimpleNamespace()
    accounts, profile_id = asyncio.run(_admin_profile(engine, ctx, 2 * ROUNDS))
    authors, targets = accounts[:ROUNDS], accounts[ROUNDS:]
    asyncio.run(_hold_admin(engine, authors, profile_id))
    headers = _headers(ctx.administrator.id)
    try:
        for author, target in zip(authors, targets, strict=True):
            grant, deactivate = _run(
                engine,
                [
                    lambda client, a=author, t=target: client.post(
                        f'/rbac/users/{t.id}/profiles/{profile_id}',
                        headers=_headers(a.id),
                    ),
                    lambda client, a=author: client.delete(
                        f'/users/{a.id}', headers=headers
                    ),
                ],
            )

            assert deactivate.status_code == HTTPStatus.NO_CONTENT
            assert grant.status_code in {
                HTTPStatus.CREATED,
                HTTPStatus.UNAUTHORIZED,
            }, grant.text
            granted = asyncio.run(_held_admin(engine, target, profile_id))
            assert granted == (grant.status_code == HTTPStatus.CREATED)
    finally:
        asyncio.run(_truncate(engine))


def test_admin_permission_edit_by_an_author_being_deactivated_never_deadlocks(
    engine,
):
    """Um administrador edita as permissões do Administrador enquanto outro
    desativa a conta dele: a edição trava o autor antes do perfil."""
    ctx = SimpleNamespace()
    authors, profile_id = asyncio.run(_admin_profile(engine, ctx))
    asyncio.run(_hold_admin(engine, authors, profile_id))
    headers = _headers(ctx.administrator.id)
    codes = [*ADMINISTRATIVE_PERMISSIONS, USERS_MANAGE]
    try:
        for author in authors:
            edit, deactivate = _run(
                engine,
                [
                    lambda client, a=author: client.patch(
                        f'/rbac/profiles/{profile_id}',
                        json={'permission_codes': codes},
                        headers=_headers(a.id),
                    ),
                    lambda client, a=author: client.delete(
                        f'/users/{a.id}', headers=headers
                    ),
                ],
            )

            assert deactivate.status_code == HTTPStatus.NO_CONTENT
            assert edit.status_code in {
                HTTPStatus.OK,
                HTTPStatus.UNAUTHORIZED,
            }, edit.text
    finally:
        asyncio.run(_truncate(engine))


def test_two_administrators_deactivating_each_other_never_deadlock(engine):
    """Dois administradores desativam um ao outro ao mesmo tempo: as contas
    travam na ordem dos ids. Uma desativação passa; a outra vem de quem
    acabou de sair e responde `401`."""
    ctx = SimpleNamespace()
    accounts, profile_id = asyncio.run(_admin_profile(engine, ctx, 2 * ROUNDS))
    asyncio.run(_hold_admin(engine, accounts, profile_id))
    try:
        for first, second in zip(accounts[::2], accounts[1::2], strict=True):
            responses = _run(
                engine,
                [
                    lambda client, a=first, b=second: client.delete(
                        f'/users/{b.id}', headers=_headers(a.id)
                    ),
                    lambda client, a=first, b=second: client.delete(
                        f'/users/{a.id}', headers=_headers(b.id)
                    ),
                ],
            )

            assert sorted(r.status_code for r in responses) == [
                HTTPStatus.NO_CONTENT,
                HTTPStatus.UNAUTHORIZED,
            ], [r.text for r in responses]
    finally:
        asyncio.run(_truncate(engine))


def test_admin_grant_and_revocation_of_the_same_account_never_deadlock(
    engine,
):
    """Um administrador revoga o Administrador de uma conta enquanto outro o
    concede de novo à mesma conta: os dois travam o perfil antes do
    vínculo. Se a concessão vem antes, o vínculo ainda ativo responde
    `409`; se vem depois, a conta volta a ter o perfil."""
    ctx = SimpleNamespace()
    accounts, profile_id = asyncio.run(_admin_profile(engine, ctx, 2 * ROUNDS))
    authors, targets = accounts[:ROUNDS], accounts[ROUNDS:]
    asyncio.run(_hold_admin(engine, accounts, profile_id))
    headers = _headers(ctx.administrator.id)
    try:
        for author, target in zip(authors, targets, strict=True):
            revoke, grant = _run(
                engine,
                [
                    lambda client, t=target: client.delete(
                        f'/rbac/users/{t.id}/profiles/{profile_id}',
                        headers=headers,
                    ),
                    lambda client, a=author, t=target: client.post(
                        f'/rbac/users/{t.id}/profiles/{profile_id}',
                        headers=_headers(a.id),
                    ),
                ],
            )

            assert revoke.status_code == HTTPStatus.NO_CONTENT, revoke.text
            assert grant.status_code in {
                HTTPStatus.CREATED,
                HTTPStatus.CONFLICT,
            }, grant.text
            held = asyncio.run(_held_admin(engine, target, profile_id))
            assert held == (grant.status_code == HTTPStatus.CREATED)
    finally:
        asyncio.run(_truncate(engine))


def test_profile_edit_and_designation_of_an_administrator_never_deadlock(
    engine,
):
    """Designar parecerista quem tem o Administrador e outro perfil, enquanto
    se editam as permissões desse outro perfil: a designação trava os
    perfis da pessoa e a edição trava o perfil e o Administrador, os dois
    na ordem dos ids. A designação é recusada e a edição passa."""
    ctx = asyncio.run(_setup(engine))

    async def prepare():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            admin_id = await session.scalar(
                select(AccessProfile.id).where(
                    AccessProfile.system_key == 'administrator'
                )
            )
            rounds = []
            for index in range(ROUNDS):
                target = await _user(session)
                profile = AccessProfile(
                    system_key=None,
                    name=f'Perfil {index}',
                    description='Vazio',
                )
                session.add(profile)
                await session.flush()
                session.add_all(
                    UserAccessProfile(user_id=target.id, profile_id=held)
                    for held in (profile.id, admin_id)
                )
                rounds.append((target, profile.id))
            await session.commit()
            return rounds

    rounds = asyncio.run(prepare())
    designate_headers = _headers(ctx.participants_manager.id)
    edit_headers = _headers(ctx.administrator.id)
    try:
        for target, profile_id in rounds:
            designate, edit = _run(
                engine,
                [
                    lambda client, t=target: client.post(
                        f'/processes/{ctx.process_id}/participants',
                        json={'user_id': str(t.id), 'role_key': EVALUATOR},
                        headers=designate_headers,
                    ),
                    lambda client, p=profile_id: client.patch(
                        f'/rbac/profiles/{p}',
                        json={
                            'permission_codes': [PROCESS_PARTICIPANTS_MANAGE]
                        },
                        headers=edit_headers,
                    ),
                ],
            )

            assert edit.status_code == HTTPStatus.OK, edit.text
            assert designate.status_code == HTTPStatus.CONFLICT, designate.text
            assert _code(designate) == 'adhoc_evaluator_permission_conflict'
    finally:
        asyncio.run(_truncate(engine))


WAITING_FOR_LOCK = text(
    'SELECT count(*) FROM pg_stat_activity '
    "WHERE wait_event_type = 'Lock' AND datname = current_database()"
)


async def _until_waiting(engine, count):
    """Espera até `count` transações estarem paradas numa trava."""
    async with asyncio.timeout(5):
        while True:
            async with engine.connect() as connection:
                if await connection.scalar(WAITING_FOR_LOCK) >= count:
                    return
            await asyncio.sleep(0.05)


async def _deactivate_as(engine, admin, target):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        actor = await session.get(User, admin.id)
        await deactivate_user(target.id, session, actor, None)


@pytest.mark.parametrize('role', ['group_manager', 'study_manager'])
@pytest.mark.asyncio
async def test_deactivating_evaluator_and_recipient_never_deadlock(
    engine, role
):
    """Spec 057, FR-016: a saída do último parecerista pendente encerra a
    avaliação e avisa a gestão, enquanto outro administrador desativa quem
    receberia o aviso. O perfil Administrador fica preso até as duas
    desativações terem travado as contas delas."""
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            ctx = await evaluation_process(session)
            first_admin = await administrator(session)
            profile_id = await session.scalar(
                select(AccessProfile.id).where(
                    AccessProfile.system_key == 'administrator'
                )
            )
            second_admin = await _user(session)
            session.add(
                UserAccessProfile(
                    user_id=second_admin.id, profile_id=profile_id
                )
            )
            sender, pending = ctx.evaluators
            run = await evaluation_run(session, ctx.process_id)
            session.add(
                AdhocOpinion(
                    process_instance_id=ctx.process_id,
                    activity_run_id=run.id,
                    evaluator_user_id=sender.id,
                    status='SUBMITTED',
                    submitted_at=datetime(2026, 12, 10),
                    **OPINION,
                )
            )
            await session.commit()
        recipient = getattr(ctx, role)

        async with AsyncSession(engine) as holder:
            await holder.execute(
                select(AccessProfile.id)
                .where(AccessProfile.id == profile_id)
                .with_for_update()
            )
            closing = asyncio.create_task(
                _deactivate_as(engine, first_admin, pending)
            )
            await _until_waiting(engine, 1)
            leaving = asyncio.create_task(
                _deactivate_as(engine, second_admin, recipient)
            )
            await _until_waiting(engine, 2)
            await holder.rollback()
        results = await asyncio.gather(
            closing, leaving, return_exceptions=True
        )

        assert [r for r in results if isinstance(r, BaseException)] == []
        async with AsyncSession(engine) as session:
            active = await session.scalars(
                select(User.id).where(
                    User.id.in_([pending.id, recipient.id]),
                    User.deleted_at.is_(None),
                )
            )
            assert active.all() == []
        [event] = await _closed_events(engine, ctx)
        assert event.context_data['reason'] == 'all_submitted'
    finally:
        await _truncate(engine)


@pytest.mark.asyncio
async def test_deactivation_does_not_wait_for_a_plain_update_of_the_author(
    engine,
):
    """A conta de quem desativa trava em `KEY SHARE`, que convive com a
    trava de um `UPDATE` comum (`FOR NO KEY UPDATE`) da mesma conta."""
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            admin = await administrator(session)
            target = await _user(session)

        async with AsyncSession(engine) as holder:
            await holder.execute(
                select(User.id)
                .where(User.id == admin.id)
                .with_for_update(key_share=True)
            )
            async with asyncio.timeout(5):
                await _deactivate_as(engine, admin, target)
            await holder.rollback()

        async with AsyncSession(engine) as session:
            deleted_at = await session.scalar(
                select(User.deleted_at)
                .where(User.id == target.id)
                .execution_options(skip_soft_delete_filter=True)
            )
            assert deleted_at is not None
    finally:
        await _truncate(engine)
