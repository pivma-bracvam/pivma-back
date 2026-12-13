"""Escritas simultâneas na conclusão do processo (Spec 057, FR-016).

Como em `test_adhoc_evaluation_concurrency.py`, os dados são confirmados
fora da transação do teste para que as requisições concorram de verdade, e
todas as tabelas são esvaziadas ao final. Cada teste confere no banco que o
resultado é um dos estados possíveis.
"""

import asyncio
from datetime import datetime, timedelta
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.app import app
from pivma.core.access.authorization import PROCESS_PARTICIPANTS_MANAGE
from pivma.core.process_engine import _lock_process  # noqa: PLC2701
from pivma.core.services.governance.invites import hash_invite_token
from pivma.core.services.governance.participants import (
    create_assignment,
    snapshot_laboratory_designations,
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Alert,
    Artifact,
    Assignment,
    AuditEvent,
    ClarificationRequest,
    ConflictInterestDeclaration,
    FinalDeliberation,
    Notification,
    ProcessInstance,
    RoleAssignmentInvite,
    Task,
    TechnicalConsolidation,
    User,
)
from pivma.infra.db.session import get_session
from pivma.infra.notifications.channels import FakeEmailChannel
from pivma.infra.notifications.outbox import enqueue_notification
from pivma.infra.notifications.renderers import ASSIGNMENT_EMAIL
from pivma.infra.notifications.worker import process_next
from tests.api.routers.test_adhoc_evaluation_concurrency import (
    _until_waiting,  # noqa: PLC2701
)
from tests.api.routers.test_participant_concurrency import run_concurrently
from tests.api.routers.test_sample_receipt_concurrency import (
    _headers,  # noqa: PLC2701
    _session_factory,  # noqa: PLC2701
    _truncate,  # noqa: PLC2701
)
from tests.conftest import _make_rbac_user, email_settings
from tests.factories.adhoc_evaluation_factory import (
    administrator,
    participants_manager,
)
from tests.factories.bench_closure_factory import disposal_payload
from tests.factories.collection_template_factory import authenticate
from tests.factories.conclusion_factory import (
    DELIBERATION,
    REPORT,
    TEXTS,
    clarifications_url,
    closed_evaluation,
    concluded_process,
    consolidation_url,
    deliberation_url,
    dispose_samples,
    error_code,
    ok,
    open_deliberation,
    request_clarification,
    save_consolidation,
)
from tests.factories.sample_factory import _user
from tests.factories.structure_approval_factory import (
    decide,
    structure_process,
)

OTHER_TEXTS = {'divergences': 'Outra.', 'limitations': 'Outra.'}


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest.fixture
def race(engine):
    """Cliente sobre dados confirmados; esvazia as tabelas ao final."""
    app.dependency_overrides[get_session] = _session_factory(engine)
    try:
        with TestClient(app, base_url='https://testserver') as client:
            yield client
    finally:
        app.dependency_overrides.clear()
        asyncio.run(_truncate(engine))


def _prepare(engine, client, scenario, *extras, **options):
    """Cenário de `conclusion_factory` confirmado; cada função de `extras`
    recebe a sessão e o contexto."""

    async def prepare():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            ctx = await scenario(client, session, **options)
            for extra in extras:
                await extra(session, ctx)
            return ctx

    ctx = asyncio.run(prepare())
    client.cookies.clear()
    return ctx


def _query(engine, read):
    async def run():
        async with AsyncSession(engine) as session:
            return await read(session)

    return asyncio.run(run())


def _count(engine, model, *where):
    return _query(
        engine,
        lambda session: session.scalar(
            select(func.count()).select_from(model).where(*where)
        ),
    )


def _events(engine, ctx, event_type) -> int:
    return _count(
        engine,
        AuditEvent,
        AuditEvent.process_instance_id == ctx.process_id,
        AuditEvent.event_type == event_type,
    )


def _statuses(responses) -> list[int]:
    return [response.status_code for response in responses]


def _request(user, method, path, **kwargs):
    headers = _headers(user.id)
    return lambda client: client.request(
        method, path, headers=headers, **kwargs
    )


# --- Consolidação ---


async def _drafted(client, session, **options):
    ctx = await closed_evaluation(client, session, **options)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    return ctx


def _save(ctx, texts=TEXTS):
    return _request(
        ctx.group_manager,
        'PUT',
        consolidation_url(ctx.process_id),
        json=texts,
    )


def _submit(ctx):
    return _request(
        ctx.group_manager, 'POST', consolidation_url(ctx.process_id, '/submit')
    )


async def _manager_of_participants(session, ctx):
    ctx.participants_manager = await participants_manager(session)
    ctx.assignment_ids = dict(
        (
            await session.execute(
                select(Assignment.user_id, Assignment.id).where(
                    Assignment.process_instance_id == ctx.process_id
                )
            )
        ).all()
    )


def _revoke(ctx, user):
    return _request(
        ctx.participants_manager,
        'DELETE',
        f'/processes/{ctx.process_id}/participants/'
        f'{ctx.assignment_ids[user.id]}',
    )


def _reopen(ctx):
    return _request(
        ctx.group_manager,
        'POST',
        f'/processes/{ctx.process_id}/activities/results_upload/'
        f'laboratories/{ctx.labs[0].id}/reopen',
        json={'reason': 'Arquivo trocado.'},
    )


def test_draft_and_submission(engine, race):
    ctx = _prepare(engine, race, _drafted)

    saved, submitted = run_concurrently(
        race, [_save(ctx, OTHER_TEXTS), _submit(ctx)]
    )

    assert submitted.status_code == HTTPStatus.OK, submitted.text
    if saved.status_code != HTTPStatus.OK:
        assert saved.status_code == HTTPStatus.CONFLICT
        assert error_code(saved) == 'consolidation_submitted'
    # O que ficou é o que o envio devolveu: nada muda depois dele.
    [item] = _query(
        engine,
        lambda s: s.scalars(select(TechnicalConsolidation)),
    ).all()
    expected = OTHER_TEXTS if saved.status_code == HTTPStatus.OK else TEXTS
    assert (item.status, item.divergences) == (
        'SUBMITTED',
        expected['divergences'],
    )
    assert submitted.json()['divergences'] == item.divergences


def test_two_first_drafts_make_one_row(engine, race):
    ctx = _prepare(engine, race, closed_evaluation)

    responses = run_concurrently(race, [_save(ctx), _save(ctx, OTHER_TEXTS)])

    assert _statuses(responses) == [HTTPStatus.OK] * 2
    assert _count(engine, TechnicalConsolidation) == 1


def test_two_submissions_submit_once(engine, race):
    ctx = _prepare(engine, race, _drafted)

    responses = run_concurrently(race, [_submit(ctx), _submit(ctx)])

    assert sorted(_statuses(responses)) == [
        HTTPStatus.OK,
        HTTPStatus.CONFLICT,
    ]
    assert _events(engine, ctx, 'CONSOLIDATION_SUBMITTED') == 1
    # A leitura, noutra sessão, repete o que o envio respondeu.
    [winner] = [r for r in responses if r.status_code == HTTPStatus.OK]
    panel = race.get(
        consolidation_url(ctx.process_id),
        headers=_headers(ctx.group_manager.id),
    )
    assert ok(panel)['consolidation'] == winner.json()


def test_last_disposal_and_submission_open_the_deliberation_once(engine, race):
    async def first_disposed(client, session):
        ctx = await _drafted(client, session)
        dispose_samples(client, ctx, 0)
        return ctx

    ctx = _prepare(engine, race, first_disposed)

    disposed, submitted = run_concurrently(
        race,
        [
            _request(
                ctx.lab_users[1],
                'POST',
                f'/processes/{ctx.process_id}/sample-disposal',
                json=disposal_payload(ctx.codes[1]),
            ),
            _submit(ctx),
        ],
    )

    assert disposed.status_code == HTTPStatus.CREATED, disposed.text
    assert submitted.status_code == HTTPStatus.OK, submitted.text
    deliberation = ActivityInstance.key == 'final_deliberation'
    runs = select(ActivityRun.id).join(ActivityInstance).where(deliberation)
    assert _count(engine, ActivityInstance, deliberation) == 1
    assert _count(engine, ActivityRun, ActivityRun.id.in_(runs)) == 1
    assert (
        _count(
            engine,
            Task,
            Task.activity_run_id.in_(runs),
            Task.status == 'READY',
        )
        == 1
    )


def test_submission_and_reopening(engine, race):
    ctx = _prepare(engine, race, _drafted)

    submitted, reopened = run_concurrently(race, [_submit(ctx), _reopen(ctx)])

    assert reopened.status_code == HTTPStatus.CREATED, reopened.text
    if submitted.status_code != HTTPStatus.OK:
        assert submitted.status_code == HTTPStatus.CONFLICT
        assert error_code(submitted) == 'quorum_not_reached'
    status = _query(
        engine,
        lambda s: s.scalar(
            select(ActivityInstance.status).where(
                ActivityInstance.key == 'technical_consolidation'
            )
        ),
    )
    assert status == 'BLOCKED'


def test_submission_and_revocation_of_the_sender(engine, race):
    ctx = _prepare(engine, race, _drafted, _manager_of_participants)

    submitted, revoked = run_concurrently(
        race, [_submit(ctx), _revoke(ctx, ctx.group_manager)]
    )

    assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text
    assert submitted.status_code in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}
    expected = 1 if submitted.status_code == HTTPStatus.OK else 0
    assert _events(engine, ctx, 'CONSOLIDATION_SUBMITTED') == expected


# --- Deliberação ---

NOT_PARTICIPANT = {HTTPStatus.NOT_FOUND, HTTPStatus.UNAUTHORIZED}


def _deliberate(ctx, user=None):
    return _request(
        user or ctx.group_manager,
        'POST',
        deliberation_url(ctx.process_id),
        data=DELIBERATION,
        files={'report': ('laudo.pdf', REPORT, 'application/pdf')},
    )


async def _administrator(session, ctx):
    ctx.admin = await administrator(session)


def _deactivate(ctx, user):
    return _request(ctx.admin, 'DELETE', f'/users/{user.id}')


def _alerts(engine, ctx, kind) -> list:
    return _query(
        engine,
        lambda s: s.scalars(
            select(Alert.user_id).where(
                Alert.process_instance_id == ctx.process_id,
                Alert.kind == kind,
            )
        ),
    ).all()


def _process_status(engine, ctx) -> str:
    return _query(
        engine,
        lambda s: s.scalar(
            select(ProcessInstance.status)
            .where(ProcessInstance.id == ctx.process_id)
            .execution_options(skip_soft_delete_filter=True)
        ),
    )


def _assert_consistent(engine, ctx, deliberated: bool) -> None:
    """Deliberou: uma linha, um evento e o processo encerrado; não
    deliberou: nada disso."""
    expected = int(deliberated)
    assert _count(engine, FinalDeliberation) == expected
    assert _events(engine, ctx, 'FINAL_DELIBERATION_RECORDED') == expected
    assert _count(engine, Artifact, Artifact.key == 'final_report') == expected
    assert (_process_status(engine, ctx) == 'CLOSED') is deliberated


def test_two_deliberations_record_once(engine, race, tmp_path):
    ctx = _prepare(engine, race, open_deliberation)

    responses = run_concurrently(
        race, [_deliberate(ctx), _deliberate(ctx, ctx.bracvam)]
    )

    assert sorted(_statuses(responses)) == [
        HTTPStatus.CREATED,
        HTTPStatus.CONFLICT,
    ]
    _assert_consistent(engine, ctx, True)
    alerted = _alerts(engine, ctx, 'final_deliberation_recorded')
    assert len(alerted) == len(set(alerted)) > 0
    stored = [p for p in tmp_path.rglob('*.pdf') if p.read_bytes() == REPORT]
    assert len(stored) == 1
    # A leitura, noutra sessão, repete o que a gravação respondeu.
    [winner] = [r for r in responses if r.status_code == HTTPStatus.CREATED]
    read = race.get(
        deliberation_url(ctx.process_id), headers=_headers(ctx.bracvam.id)
    )
    assert ok(read) == winner.json()


def test_deliberation_and_reopening(engine, race):
    ctx = _prepare(engine, race, open_deliberation)

    deliberated, reopened = run_concurrently(
        race, [_deliberate(ctx), _reopen(ctx)]
    )

    assert sorted(_statuses([deliberated, reopened])) == [
        HTTPStatus.CREATED,
        HTTPStatus.CONFLICT,
    ]
    _assert_consistent(
        engine, ctx, deliberated.status_code == HTTPStatus.CREATED
    )


def test_deliberation_and_process_deletion(engine, race):
    ctx = _prepare(engine, race, open_deliberation, _administrator)

    deliberated, deleted = run_concurrently(
        race,
        [
            _deliberate(ctx),
            _request(ctx.admin, 'DELETE', f'/processes/{ctx.process_id}'),
        ],
    )

    won = deliberated.status_code == HTTPStatus.CREATED
    if won:
        assert deleted.status_code == HTTPStatus.CONFLICT, deleted.text
    else:
        assert deleted.status_code == HTTPStatus.NO_CONTENT, deleted.text
        assert deliberated.status_code in {
            HTTPStatus.NOT_FOUND,
            HTTPStatus.CONFLICT,
        }
    _assert_consistent(engine, ctx, won)


def test_deliberation_and_revocation_of_the_author(engine, race):
    ctx = _prepare(engine, race, open_deliberation, _manager_of_participants)

    deliberated, _revoked = run_concurrently(
        race, [_deliberate(ctx), _revoke(ctx, ctx.group_manager)]
    )

    assert deliberated.status_code in {
        HTTPStatus.CREATED,
        HTTPStatus.NOT_FOUND,
    }
    _assert_consistent(
        engine, ctx, deliberated.status_code == HTTPStatus.CREATED
    )


def test_deliberation_and_deactivation_of_a_recipient(engine, race):
    ctx = _prepare(engine, race, open_deliberation, _administrator)

    deliberated, deactivated = run_concurrently(
        race, [_deliberate(ctx), _deactivate(ctx, ctx.lab_users[0])]
    )

    assert deliberated.status_code == HTTPStatus.CREATED, deliberated.text
    assert deactivated.status_code == HTTPStatus.NO_CONTENT, deactivated.text
    _assert_consistent(engine, ctx, True)


@pytest.mark.parametrize('cargo', ['group_manager', 'bracvam'])
def test_deliberation_and_deactivation_of_the_author(engine, race, cargo):
    ctx = _prepare(engine, race, open_deliberation, _administrator)
    author = getattr(ctx, cargo)

    deliberated, deactivated = run_concurrently(
        race, [_deliberate(ctx, author), _deactivate(ctx, author)]
    )

    assert deactivated.status_code == HTTPStatus.NO_CONTENT, deactivated.text
    won = deliberated.status_code == HTTPStatus.CREATED
    assert won or deliberated.status_code in NOT_PARTICIPANT
    _assert_consistent(engine, ctx, won)


def test_deliberation_and_the_email_worker(engine, race):
    settings = email_settings()

    async def queued(session, ctx):
        await enqueue_notification(
            session,
            settings,
            kind=ASSIGNMENT_EMAIL,
            channel='email',
            recipient='ana@exemplo.org',
            payload={
                'role_key': 'sponsor',
                'process_code': 'VAL-1',
                'process_title': 'Método',
                'laboratory_name': None,
            },
            actor_id=None,
            process_instance_id=ctx.process_id,
        )
        await session.commit()

    async def work():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await process_next(
                session, FakeEmailChannel(delay=0.1), settings
            )

    ctx = _prepare(engine, race, open_deliberation, queued)

    deliberated, worked = run_concurrently(
        race, [_deliberate(ctx), lambda _client: asyncio.run(work())]
    )

    assert deliberated.status_code == HTTPStatus.CREATED, deliberated.text
    assert worked is True
    assert _count(engine, Notification, Notification.status == 'sent') == 1
    assert _events(engine, ctx, 'NOTIFICATION_SENT') == 1


# --- Deliberação e entrada de gente no processo ---


async def _newcomer(session, ctx):
    ctx.newcomer = await _user(session)


async def _invited(session, ctx):
    """Convite pendente para `newcomer`, com o link `convite`."""
    await _newcomer(session, ctx)
    invite = RoleAssignmentInvite(
        process_instance_id=ctx.process_id,
        role_key='collaborator',
        email=ctx.newcomer.email,
        token_hash=hash_invite_token('convite'),
        expires_at=datetime.utcnow() + timedelta(days=1),
        channel='link',
        status='pending',
    )
    invite.set_creation_audit(ctx.group_manager.id)
    session.add(invite)
    await session.commit()


def _designate(ctx):
    return _request(
        ctx.participants_manager,
        'POST',
        f'/processes/{ctx.process_id}/participants',
        json={'user_id': str(ctx.newcomer.id), 'role_key': 'collaborator'},
    )


def _accept(ctx):
    return _request(ctx.newcomer, 'POST', '/invites/convite/accept')


def _assert_closing_refuses(engine, client, ctx, request):
    """`request` chega com o processo travado por quem o encerra: espera,
    relê o estado e é recusada."""

    async def close_while_requesting():
        async with AsyncSession(engine) as session:
            process = await _lock_process(session, ctx.process_id)
            requesting = asyncio.create_task(
                asyncio.to_thread(request, client)
            )
            await _until_waiting(engine, 1)
            process.status = 'CLOSED'
            await session.commit()
        return await requesting

    response = asyncio.run(close_while_requesting())

    assert response.status_code == HTTPStatus.CONFLICT, response.text
    assert error_code(response) == 'process_closed'


def _participates(engine, ctx) -> int:
    return _count(engine, Assignment, Assignment.user_id == ctx.newcomer.id)


@pytest.mark.parametrize('entry', [_designate, _accept])
def test_closing_first_refuses_the_entry(engine, race, entry):
    """A entrada confere que o processo está aberto e espera a trava de
    quem o encerra; quando ela sai, relê o estado e é recusada."""
    ctx = _prepare(
        engine, race, open_deliberation, _manager_of_participants, _invited
    )

    _assert_closing_refuses(engine, race, ctx, entry(ctx))

    assert _participates(engine, ctx) == 0


def test_entering_first_is_warned_of_the_deliberation(engine, race):
    """A designação ainda não confirmada segura a deliberação, que depois
    avisa também quem entrou."""
    ctx = _prepare(engine, race, open_deliberation, _newcomer)

    async def deliberate_while_designating():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            process = await session.get_one(ProcessInstance, ctx.process_id)
            await create_assignment(
                session,
                process,
                user_id=ctx.newcomer.id,
                role_key='collaborator',
                laboratory_id=None,
                actor_id=ctx.group_manager.id,
                source='api',
            )
            deliberating = asyncio.create_task(
                asyncio.to_thread(_deliberate(ctx), race)
            )
            await _until_waiting(engine, 1)
            await session.commit()
        return await deliberating

    response = asyncio.run(deliberate_while_designating())

    assert response.status_code == HTTPStatus.CREATED, response.text
    alerted = _alerts(engine, ctx, 'final_deliberation_recorded')
    assert alerted.count(ctx.newcomer.id) == 1


@pytest.mark.parametrize('entry', [_designate, _accept])
def test_deliberation_and_entry(engine, race, entry):
    ctx = _prepare(
        engine, race, open_deliberation, _manager_of_participants, _invited
    )

    deliberated, entered = run_concurrently(
        race, [_deliberate(ctx), entry(ctx)]
    )

    assert deliberated.status_code == HTTPStatus.CREATED, deliberated.text
    won = entered.status_code in {HTTPStatus.CREATED, HTTPStatus.OK}
    if not won:
        assert entered.status_code == HTTPStatus.CONFLICT, entered.text
        assert error_code(entered) == 'process_closed'
    alerted = _alerts(engine, ctx, 'final_deliberation_recorded')
    assert _participates(engine, ctx) == int(won)
    assert alerted.count(ctx.newcomer.id) == int(won)


# --- Deliberação e saída de gente do processo ---


def test_closing_first_refuses_the_revocation(engine, race):
    """A revogação espera quem encerra o processo e relê o estado: quem
    recebeu o aviso da deliberação continua podendo consultá-la."""
    ctx = _prepare(engine, race, open_deliberation, _manager_of_participants)
    laboratory = ctx.lab_users[0]

    _assert_closing_refuses(engine, race, ctx, _revoke(ctx, laboratory))

    assert _events(engine, ctx, 'PARTICIPANT_REVOKED') == 0
    assert (
        _count(
            engine,
            Assignment,
            Assignment.user_id == laboratory.id,
            Assignment.revoked_at.is_(None),
        )
        == 1
    )


def test_deliberation_and_revocation_of_a_laboratory(engine, race):
    """Só é avisado da deliberação quem ainda está no processo."""
    ctx = _prepare(engine, race, open_deliberation, _manager_of_participants)
    laboratory = ctx.lab_users[0]

    deliberated, revoked = run_concurrently(
        race, [_deliberate(ctx), _revoke(ctx, laboratory)]
    )

    assert deliberated.status_code == HTTPStatus.CREATED, deliberated.text
    left = revoked.status_code == HTTPStatus.NO_CONTENT
    if not left:
        assert revoked.status_code == HTTPStatus.CONFLICT, revoked.text
        assert error_code(revoked) == 'process_closed'
    alerted = _alerts(engine, ctx, 'final_deliberation_recorded')
    assert alerted.count(laboratory.id) == int(not left)


def test_revocation_and_institutional_action_never_deadlock(engine, race):
    """O catálogo trava a designação e depois grava no processo; a revogação
    faz o inverso e não pode esperar por ele com o processo travado."""
    ctx = _prepare(engine, race, open_deliberation, _manager_of_participants)
    laboratory = ctx.lab_users[0]

    async def act_while_revoking():
        async with AsyncSession(engine) as session:
            snapshot = await snapshot_laboratory_designations(
                session, laboratory_ids=[ctx.labs[0].id]
            )
            assert snapshot.assignment_ids
            revoking = asyncio.create_task(
                asyncio.to_thread(_revoke(ctx, laboratory), race)
            )
            await _until_waiting(engine, 1)
            session.add(
                AuditEvent(
                    process_instance_id=ctx.process_id,
                    user_id=ctx.group_manager.id,
                    event_type='PARTICIPANT_EFFECTIVENESS_LOST',
                    context_data={},
                )
            )
            await session.commit()
        return await revoking

    response = asyncio.run(act_while_revoking())

    assert response.status_code == HTTPStatus.NO_CONTENT, response.text


# --- Deliberação e outras escritas da equipe ---


def test_closing_first_refuses_the_conflict_declaration(engine, race):
    ctx = _prepare(engine, race, open_deliberation, _manager_of_participants)
    laboratory = ctx.lab_users[0]

    _assert_closing_refuses(
        engine,
        race,
        ctx,
        _request(
            laboratory,
            'POST',
            f'/processes/{ctx.process_id}/participants/'
            f'{ctx.assignment_ids[laboratory.id]}/conflicts',
            json={'has_conflict': True, 'justification': 'Parentesco.'},
        ),
    )

    assert _count(engine, ConflictInterestDeclaration) == 0
    assert _events(engine, ctx, 'CONFLICT_DECLARED') == 0


async def _reopened_role(client, session):
    """Homologação que devolveu a atribuição do estatístico."""
    manager = await _make_rbac_user(
        session,
        system_key='bracvam',
        name='BraCVAM',
        codes=(PROCESS_PARTICIPANTS_MANAGE,),
    )
    ctx = await structure_process(session, manager)
    ctx.manager = manager
    authenticate(client, manager)
    ok(
        decide(
            client,
            ctx.process_id,
            outcome='REJECTED',
            justification='Equipe incompleta.',
            rejected_points=[
                {'activity_key': 'assign_statistician', 'reason': 'Rever.'}
            ],
        )
    )
    return ctx


def test_closing_first_refuses_the_role_completion(engine, race):
    ctx = _prepare(engine, race, _reopened_role)

    _assert_closing_refuses(
        engine,
        race,
        ctx,
        _request(
            ctx.manager,
            'POST',
            f'/processes/{ctx.process_id}/participants/roles/'
            'statistician/complete',
        ),
    )

    assert _events(engine, ctx, 'ROLE_ASSIGNMENT_COMPLETED') == 0


# --- Pedidos de esclarecimento ---


async def _asked(client, session):
    """Rascunho salvo e um pedido ao laboratório 0."""
    ctx = await _drafted(client, session)
    ctx.clarification_id = ok(
        request_clarification(client, ctx.process_id, ctx.lab_users[0]),
        HTTPStatus.CREATED,
    )['id']
    return ctx


def _answer(ctx, answer='Lote 42.'):
    return _request(
        ctx.lab_users[0],
        'POST',
        clarifications_url(ctx.process_id, f'/{ctx.clarification_id}/answer'),
        json={'answer': answer},
    )


def _ask(ctx):
    return _request(
        ctx.group_manager,
        'POST',
        clarifications_url(ctx.process_id),
        json={'recipient_id': str(ctx.lab_users[0].id), 'message': 'Lote?'},
    )


def _stored_answer(engine):
    return _query(engine, lambda s: s.scalar(select(ClarificationRequest)))


def test_two_answers_record_once(engine, race):
    ctx = _prepare(engine, race, _asked)

    responses = run_concurrently(
        race, [_answer(ctx, 'Um.'), _answer(ctx, 'Dois.')]
    )

    won, lost = sorted(responses, key=lambda r: r.status_code)
    assert won.status_code == HTTPStatus.OK, won.text
    assert lost.status_code == HTTPStatus.CONFLICT, lost.text
    assert error_code(lost) == 'clarification_answered'
    assert _stored_answer(engine).answer == won.json()['answer']
    assert _events(engine, ctx, 'CLARIFICATION_ANSWERED') == 1
    assert _alerts(engine, ctx, 'clarification_answered') == [
        ctx.group_manager.id
    ]


def test_answer_and_submission(engine, race):
    ctx = _prepare(engine, race, _asked)

    answered, submitted = run_concurrently(race, [_answer(ctx), _submit(ctx)])

    assert submitted.status_code == HTTPStatus.OK, submitted.text
    won = answered.status_code == HTTPStatus.OK
    if not won:
        assert answered.status_code == HTTPStatus.CONFLICT, answered.text
        assert error_code(answered) == 'invalid_transition'
    assert (_stored_answer(engine).answer is not None) is won


def _assert_asked_or_refused(engine, ctx, asked):
    won = asked.status_code == HTTPStatus.CREATED
    if not won:
        assert asked.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, asked.text
        assert error_code(asked) == 'invalid_recipient'
    assert _count(engine, ClarificationRequest) == int(won)
    assert len(_alerts(engine, ctx, 'clarification_requested')) == int(won)


def test_request_and_revocation_of_the_recipient(engine, race):
    ctx = _prepare(engine, race, closed_evaluation, _manager_of_participants)

    asked, revoked = run_concurrently(
        race, [_ask(ctx), _revoke(ctx, ctx.lab_users[0])]
    )

    assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text
    _assert_asked_or_refused(engine, ctx, asked)


def test_request_and_deactivation_of_the_recipient(engine, race):
    ctx = _prepare(engine, race, closed_evaluation, _administrator)

    asked, deactivated = run_concurrently(
        race, [_ask(ctx), _deactivate(ctx, ctx.lab_users[0])]
    )

    assert deactivated.status_code == HTTPStatus.NO_CONTENT, deactivated.text
    _assert_asked_or_refused(engine, ctx, asked)


@pytest.mark.parametrize('email', [False, True])
def test_deactivating_first_refuses_the_request(
    engine, race, use_settings, email
):
    """O pedido chega com a conta travada por quem a desativa: espera,
    relê a conta e é recusado, com ou sem e-mail."""
    ctx = _prepare(engine, race, closed_evaluation, _administrator)
    if email:
        use_settings(email_settings())

    async def deactivate_while_asking():
        async with AsyncSession(engine) as session:
            user = await session.get_one(
                User, ctx.lab_users[0].id, with_for_update=True
            )
            asking = asyncio.create_task(asyncio.to_thread(_ask(ctx), race))
            await _until_waiting(engine, 1)
            user.set_deletion_audit(ctx.admin.id)
            await session.commit()
        return await asking

    asked = asyncio.run(deactivate_while_asking())

    assert asked.status_code == HTTPStatus.UNPROCESSABLE_ENTITY, asked.text
    _assert_asked_or_refused(engine, ctx, asked)
    assert _events(engine, ctx, 'CLARIFICATION_REQUESTED') == 0
    assert _count(engine, Notification) == 0


# --- Publicação ---


def _publish(ctx, value):
    return _request(
        ctx.bracvam,
        'PATCH',
        deliberation_url(ctx.process_id, '/publication'),
        json={'is_public': value},
    )


def _is_public(engine):
    return _query(
        engine, lambda s: s.scalar(select(FinalDeliberation.is_public))
    )


def test_publishing_and_unpublishing(engine, race):
    ctx = _prepare(engine, race, concluded_process)

    responses = run_concurrently(
        race, [_publish(ctx, True), _publish(ctx, False)]
    )

    assert _statuses(responses) == [HTTPStatus.OK] * 2
    # Despublicar antes não muda nada e não grava evento; depois, grava.
    changes = _events(engine, ctx, 'FINAL_DELIBERATION_PUBLICATION_CHANGED')
    assert _is_public(engine) is (changes == 1)


def test_publishing_and_archiving(engine, race):
    async def reviewer(session, ctx):
        ctx.reviewer = await _make_rbac_user(
            session,
            system_key='bracvam',
            name='BraCVAM',
            codes=('triage.review',),
        )

    ctx = _prepare(engine, race, concluded_process, reviewer)

    responses = run_concurrently(
        race,
        [
            _publish(ctx, True),
            _request(
                ctx.reviewer, 'PATCH', f'/processes/{ctx.process_id}/archive'
            ),
        ],
    )

    assert _statuses(responses) == [HTTPStatus.OK] * 2
    assert _is_public(engine) is True
    assert _process_status(engine, ctx) == 'ARCHIVED'
