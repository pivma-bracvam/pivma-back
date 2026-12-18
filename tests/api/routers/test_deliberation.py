"""Deliberação final e encerramento do processo (Spec 057, US3).

Quem acessa fica em `test_conclusion_access.py`; avisos, em
`test_conclusion_notifications.py`. "Nada muda" compara
`conclusion_snapshot` e os arquivos no disco.
"""

import os
from http import HTTPStatus
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    FinalDeliberation,
    Phase,
    ProcessInstance,
    SampleReceipt,
    Task,
)
from tests.conftest import (
    bound_test_client,
    clone_ctx,
    module_setup_session,
    nested_test_session,
)
from tests.factories.adhoc_evaluation_factory import (
    administrator,
    evaluation_process,
    pdf_bytes,
    reopen_results,
    save_opinion,
    submit_opinion,
)
from tests.factories.bench_closure_factory import (
    confirm_results,
    disposal_payload,
)
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.conclusion_factory import (
    DELIBERATION,
    REPORT,
    conclusion_snapshot,
    deliberate,
    deliberation_url,
    dispose_samples,
    error_code,
    ok,
    read_deliberation,
    read_report,
    save_consolidation,
    submit_consolidation,
    timeline,
)
from tests.factories.conclusion_factory import (
    closed_evaluation as _factory_closed_evaluation,
)
from tests.factories.conclusion_factory import (
    concluded_process as _factory_concluded_process,
)
from tests.factories.conclusion_factory import (
    open_deliberation as _factory_open_deliberation,
)
from tests.factories.conclusion_factory import (
    submitted_consolidation as _factory_submitted_consolidation,
)
from tests.factories.sample_receipt_factory import PHASE_3_KEY

TEXT_MAX = 20_000
VERDICTS = ['validated', 'validated_with_restrictions', 'not_validated']

pytestmark = pytest.mark.asyncio(loop_scope='module')
_SCENARIOS: dict[str, object] = {}


@pytest_asyncio.fixture(scope='module', loop_scope='module')
async def _module_state(engine, tmp_path_factory):
    prev_attach = os.environ.get('ATTACHMENTS_DIR')
    os.environ['ATTACHMENTS_DIR'] = str(tmp_path_factory.mktemp('attach'))
    try:
        async with module_setup_session(engine) as (
            conn,
            mod_session,
            finalize,
        ):
            with bound_test_client(mod_session) as mod_client:
                _SCENARIOS['open_delib'] = await _factory_open_deliberation(
                    mod_client, mod_session
                )
            await finalize()
            yield conn
    finally:
        _SCENARIOS.clear()
        if prev_attach is None:
            os.environ.pop('ATTACHMENTS_DIR', None)
        else:
            os.environ['ATTACHMENTS_DIR'] = prev_attach


@pytest_asyncio.fixture
async def session(_module_state):
    async with nested_test_session(_module_state) as test_session:
        yield test_session


async def closed_evaluation(client, session, **options):
    if not options and 'closed' in _SCENARIOS:
        return clone_ctx(_SCENARIOS['closed'])
    return await _factory_closed_evaluation(client, session, **options)


async def submitted_consolidation(client, session, **options):
    if not options and 'submitted' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['submitted'])
        authenticate(client, ctx.group_manager)
        return ctx
    return await _factory_submitted_consolidation(client, session, **options)


async def open_deliberation(client, session, **options):
    if not options and 'open_delib' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['open_delib'])
        authenticate(client, ctx.lab_users[-1])
        return ctx
    return await _factory_open_deliberation(client, session, **options)


async def concluded_process(client, session, **options):
    if not options and 'open_delib' in _SCENARIOS:
        ctx = clone_ctx(_SCENARIOS['open_delib'])
        authenticate(client, ctx.group_manager)
        ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)
        return ctx
    return await _factory_concluded_process(client, session, **options)


@pytest.fixture(autouse=True)
def attachments():
    return Path(os.environ['ATTACHMENTS_DIR'])


def _files(attachments):
    return sorted(p for p in attachments.rglob('*') if p.is_file())


@pytest.fixture
def rejected(session, attachments):
    """Confere que a recusa não muda o banco nem o disco."""

    async def check(ctx, request, status, code=None):
        before = await conclusion_snapshot(session, ctx.process_id)
        files = _files(attachments)

        response = request()

        assert response.status_code == status, response.text
        if code is not None:
            assert error_code(response) == code
        assert await conclusion_snapshot(session, ctx.process_id) == before
        assert _files(attachments) == files

    return check


async def _ready(client, session, **options):
    ctx = await open_deliberation(client, session, **options)
    authenticate(client, ctx.group_manager)
    return ctx


# --- Registro ---


@pytest.mark.parametrize('cargo', ['bracvam', 'group_manager'])
@pytest.mark.parametrize('verdict', VERDICTS)
@pytest.mark.asyncio
async def test_each_verdict_is_recorded(client, session, verdict, cargo):
    ctx = await open_deliberation(client, session)
    author = getattr(ctx, cargo)
    authenticate(client, author)

    recorded = ok(
        deliberate(client, ctx.process_id, verdict=verdict),
        HTTPStatus.CREATED,
    )

    deliberation = recorded['deliberation']
    assert recorded['status'] == 'closed'
    assert deliberation['verdict'] == verdict
    assert deliberation['justification'] == DELIBERATION['justification']
    assert deliberation['recommendations'] == DELIBERATION['recommendations']
    assert deliberation['decided_by']['id'] == str(author.id)
    assert ok(read_deliberation(client, ctx.process_id)) == recorded


@pytest.mark.parametrize('field', [*DELIBERATION, 'report'])
@pytest.mark.asyncio
async def test_every_field_is_required(client, session, rejected, field):
    ctx = await _ready(client, session)

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id, **{field: None}),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )


@pytest.mark.asyncio
async def test_unknown_verdict_is_rejected(client, session, rejected):
    ctx = await _ready(client, session)

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id, verdict='maybe'),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )


@pytest.mark.parametrize('field', ['justification', 'recommendations'])
@pytest.mark.parametrize(
    'text',
    ['', '  ', 'x' * (TEXT_MAX + 1), 'a\x00b'],
    ids=['empty', 'blank', 'long', 'nul'],
)
@pytest.mark.asyncio
async def test_text_out_of_bounds_is_rejected(
    client, session, rejected, field, text
):
    ctx = await _ready(client, session)

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id, **{field: text}),
        HTTPStatus.UNPROCESSABLE_ENTITY,
    )


# --- Relatório ---


@pytest.mark.asyncio
async def test_report_with_another_extension(client, session, rejected):
    ctx = await _ready(client, session)

    await rejected(
        ctx,
        lambda: deliberate(
            client, ctx.process_id, report=('laudo.docx', REPORT)
        ),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        'extension_not_allowed',
    )


@pytest.mark.asyncio
async def test_report_that_is_not_a_pdf(client, session, rejected):
    ctx = await _ready(client, session)

    await rejected(
        ctx,
        lambda: deliberate(
            client, ctx.process_id, report=('laudo.pdf', b'texto')
        ),
        HTTPStatus.UNPROCESSABLE_ENTITY,
        'invalid_report_file',
    )


@pytest.mark.asyncio
async def test_report_name_with_nul_is_accepted(client, session):
    """Corpo escrito à mão: o cliente de teste escaparia o caractere."""
    ctx = await _ready(client, session)
    fields = b''.join(
        b'--B\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
        % (key.encode(), value.encode())
        for key, value in DELIBERATION.items()
    )
    report = (
        b'--B\r\nContent-Disposition: form-data; name="report"; '
        b'filename="a\x00b.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
        + REPORT
        + b'\r\n--B--\r\n'
    )

    response = client.post(
        deliberation_url(ctx.process_id),
        content=fields + report,
        headers={**ORIGIN, 'Content-Type': 'multipart/form-data; boundary=B'},
    )

    ok(response, HTTPStatus.CREATED)
    assert read_report(client, ctx.process_id).content == REPORT


@pytest.mark.asyncio
async def test_empty_report(client, session, rejected):
    ctx = await _ready(client, session)

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id, report=('laudo.pdf', b'')),
        HTTPStatus.BAD_REQUEST,
        'empty_file',
    )


@pytest.mark.asyncio
async def test_report_over_the_limit(client, session, rejected, monkeypatch):
    ctx = await _ready(client, session)
    monkeypatch.setenv('ATTACHMENT_MAX_SIZE_MB', '1')
    big = pdf_bytes('x' * (1024 * 1024 + 1))

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id, report=('laudo.pdf', big)),
        HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        'file_too_large',
    )


@pytest.mark.asyncio
async def test_downloaded_report_is_the_sent_one(client, session):
    ctx = await _ready(client, session)
    code = (await session.get(ProcessInstance, ctx.process_id)).code
    ok(
        deliberate(
            client, ctx.process_id, report=('laudo-da-ana.pdf', REPORT)
        ),
        HTTPStatus.CREATED,
    )

    response = read_report(client, ctx.process_id)

    assert response.status_code == HTTPStatus.OK
    assert response.content == REPORT
    assert response.headers['content-type'] == 'application/pdf'
    disposition = response.headers['content-disposition']
    assert f'relatorio-tecnico-final-{code}.pdf' in disposition
    assert 'ana' not in disposition


# --- Quando a deliberação abre ---


@pytest.mark.asyncio
async def test_not_open_before_the_consolidation(client, session, rejected):
    ctx = await closed_evaluation(client, session)
    for index in range(len(ctx.labs)):
        dispose_samples(client, ctx, index)
    authenticate(client, ctx.group_manager)

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )


@pytest.mark.asyncio
async def test_opens_with_the_last_disposal(client, session, rejected):
    ctx = await submitted_consolidation(client, session)
    dispose_samples(client, ctx, 0)
    authenticate(client, ctx.group_manager)
    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )

    dispose_samples(client, ctx, 1)

    authenticate(client, ctx.group_manager)
    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)


@pytest.mark.asyncio
async def test_waived_laboratory_holds_until_it_confirms_the_disposal(
    client, session, rejected
):
    """O laboratório dispensado sem nenhum frasco confirma o inventário
    vazio, e só então a deliberação abre."""
    ctx = await evaluation_process(session, open=False, evaluator_count=1)
    # Sem recebimento gravado, o inventário do laboratório 1 fica vazio.
    await session.execute(
        delete(SampleReceipt).where(
            SampleReceipt.laboratory_id == ctx.labs[1].id
        )
    )
    await session.commit()
    authenticate(client, ctx.group_manager)
    ok(
        client.post(
            f'/processes/{ctx.process_id}/phases/{PHASE_3_KEY}'
            '/laboratory-waivers',
            json={'laboratory_id': str(ctx.labs[1].id), 'reason': 'Parou.'},
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )
    authenticate(client, ctx.evaluators[0])
    ok(client.get(f'/processes/{ctx.process_id}/adhoc-evaluation/structure'))
    ok(save_opinion(client, ctx.process_id))
    ok(submit_opinion(client, ctx.process_id))
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    ok(submit_consolidation(client, ctx.process_id))
    dispose_samples(client, ctx, 0)
    authenticate(client, ctx.group_manager)
    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )

    authenticate(client, ctx.lab_users[1])
    disposed = ok(
        client.post(
            f'/processes/{ctx.process_id}/sample-disposal',
            json=disposal_payload([]),
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )

    assert disposed['items'] == []
    authenticate(client, ctx.group_manager)
    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)


@pytest.mark.asyncio
async def test_reopening_blocks_the_deliberation(client, session, rejected):
    ctx = await open_deliberation(client, session)
    ok(reopen_results(client, ctx), HTTPStatus.CREATED)
    authenticate(client, ctx.group_manager)

    assert ok(read_deliberation(client, ctx.process_id))['status'] == 'blocked'
    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id),
        HTTPStatus.CONFLICT,
        'invalid_transition',
    )


@pytest.mark.asyncio
async def test_deliberation_opens_again_after_the_reopening(client, session):
    """A execução nova aceita a deliberação depois de refeito o caminho."""
    ctx = await open_deliberation(client, session)
    ok(reopen_results(client, ctx), HTTPStatus.CREATED)
    await confirm_results(session, ctx, 0)
    for evaluator in ctx.evaluators:
        authenticate(client, evaluator)
        ok(save_opinion(client, ctx.process_id))
        ok(submit_opinion(client, ctx.process_id))
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    ok(submit_consolidation(client, ctx.process_id))

    state = ok(read_deliberation(client, ctx.process_id))
    assert state['status'] == 'blocked'
    dispose_samples(client, ctx, 0)
    authenticate(client, ctx.group_manager)

    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)


@pytest.mark.asyncio
async def test_second_deliberation_is_rejected(client, session, rejected):
    ctx = await concluded_process(client, session)

    await rejected(
        ctx,
        lambda: deliberate(client, ctx.process_id, verdict='not_validated'),
        HTTPStatus.CONFLICT,
    )


# --- Encerramento ---


async def _open_work(session, process_id):
    """Execuções e tarefas ainda abertas no processo."""
    runs = (
        select(ActivityRun)
        .join(ActivityInstance)
        .where(ActivityInstance.process_instance_id == process_id)
        .execution_options(populate_existing=True)
    )
    tasks = (
        select(Task)
        .join(ActivityRun, ActivityRun.id == Task.activity_run_id)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            Task.status == 'READY',
        )
    )
    return [
        *(
            run
            for run in await session.scalars(runs)
            if run.status == 'IN_PROGRESS'
        ),
        *(await session.scalars(tasks)),
    ]


@pytest.mark.asyncio
async def test_deliberation_closes_the_process(client, session):
    ctx = await concluded_process(client, session)

    process = ok(client.get(f'/processes/{ctx.process_id}'))
    phases = await session.scalars(
        select(Phase.status).where(Phase.process_instance_id == ctx.process_id)
    )

    assert process['status'] == 'CLOSED'
    assert process['closed_at'] is not None
    assert process['closure_reason'] == 'Deliberação final registrada.'
    assert process['verdict'] == 'validated'
    assert set(phases) == {'COMPLETED'}
    assert await _open_work(session, ctx.process_id) == []


@pytest.mark.asyncio
async def test_open_receipt_problem_is_cancelled(client, session):
    """O problema no recebimento de um laboratório dispensado não abre
    outra atividade, e pode chegar aberto até aqui."""
    ctx = await open_deliberation(client, session)
    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == ctx.process_id,
            ActivityInstance.key == 'sample_receipt_resolution',
        )
    )
    # Direto no banco: só a execução aberta interessa ao teste.
    act.status = 'IN_PROGRESS'
    run = ActivityRun(
        activity_instance_id=act.id, run_number=99, status='IN_PROGRESS'
    )
    session.add(run)
    await session.flush()
    task = Task(activity_run_id=run.id, title='Problema', status='READY')
    session.add(task)
    await session.commit()
    authenticate(client, ctx.group_manager)

    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)

    for item in (act, run, task):
        await session.refresh(item)
    assert (act.status, run.status, task.status) == ('CANCELLED',) * 3
    assert await _open_work(session, ctx.process_id) == []


def _delete(client, ctx):
    authenticate(client, ctx.admin)
    return client.delete(f'/processes/{ctx.process_id}', headers=ORIGIN)


def _consolidate(client, ctx):
    return save_consolidation(client, ctx.process_id)


@pytest.mark.parametrize('write', [reopen_results, _consolidate, _delete])
@pytest.mark.asyncio
async def test_study_is_frozen_after_the_closing(
    client, session, rejected, write
):
    ctx = await concluded_process(client, session)
    ctx.admin = await administrator(session)
    authenticate(client, ctx.group_manager)

    await rejected(ctx, lambda: write(client, ctx), HTTPStatus.CONFLICT)


@pytest.mark.asyncio
async def test_archived_process_keeps_the_verdict(
    client, session, bracvam_user
):
    ctx = await concluded_process(client, session)
    authenticate(client, bracvam_user)

    ok(client.patch(f'/processes/{ctx.process_id}/archive', headers=ORIGIN))

    process = ok(client.get(f'/processes/{ctx.process_id}'))
    assert (process['status'], process['verdict']) == ('ARCHIVED', 'validated')


@pytest.mark.asyncio
async def test_method_is_born_unpublished(client, session):
    ctx = await _ready(client, session)

    recorded = ok(
        deliberate(client, ctx.process_id, is_public='true'),
        HTTPStatus.CREATED,
    )

    assert recorded['deliberation']['is_public'] is False


@pytest.mark.asyncio
async def test_event_brings_only_the_verdict(client, session):
    ctx = await concluded_process(client, session)

    events = [
        event
        for event in timeline(client, ctx.process_id)
        if event['event_type'] == 'FINAL_DELIBERATION_RECORDED'
    ]

    assert [event['context_data'] for event in events] == [
        {'verdict': 'validated'}
    ]


@pytest.mark.parametrize(
    'step',
    [
        'pivma.core.services.conclusion.deliberation._notify',
        'pivma.core.workflow.engine.close_process',
        'commit',
    ],
)
@pytest.mark.asyncio
async def test_failure_after_the_report_undoes_everything(  # noqa: PLR0913, PLR0917
    client, session, attachments, monkeypatch, step
):
    ctx = await _ready(client, session)
    before = await conclusion_snapshot(session, ctx.process_id)
    files = _files(attachments)

    async def fail(*_args, **_kwargs):
        raise RuntimeError('falha provocada')

    if step == 'commit':
        monkeypatch.setattr(session, 'commit', fail)
    else:
        monkeypatch.setattr(step, fail)

    with pytest.raises(RuntimeError, match='falha provocada'):
        deliberate(client, ctx.process_id)

    assert await conclusion_snapshot(session, ctx.process_id) == before
    assert _files(attachments) == files
    assert await session.scalar(select(FinalDeliberation.id)) is None
