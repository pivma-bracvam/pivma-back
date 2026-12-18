"""As rotas respondem o que a matriz de acesso prevê (Spec 051, US2 e US3).

Testes por célula (FR-015, SC-003): para cada cargo do processo de teste e
cada nível, um caso lê a matriz em vigor e confere, em todas as atividades,
a rota real:

- acompanhar: as atividades e as execuções de `GET /processes/{id}/progress`;
- ver: `GET /tasks` e a leitura da tarefa, `GET /tasks/{id}` (`404` sem ver);
- editar: `can_act` de `GET /tasks` e o rascunho do formulário,
  `PUT /processes/{id}/activities/{key}/form` (`403` com ver e sem editar).

Para todas as atividades terem tarefa, o caso abre direto no banco as duas
que o processo de teste não alcança (`submission_return_review` e
`sample_receipt_resolution`). Depois vêm os desvios de cada história.
"""

from datetime import UTC, datetime
from http import HTTPStatus
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from pivma.core.access.access_matrix import current_access_matrix
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    ProcessInstance,
    Task,
)
from tests.ai_eval_helpers import AI_EVAL_CODES
from tests.api.routers.test_rbac_router import authenticate
from tests.conftest import (
    _make_rbac_user,
    bound_test_client,
    module_setup_session,
    nested_test_session,
)
from tests.factories.access_matrix_factory import (
    matrix_process,
)
from tests.factories.participant_factory import (
    ConflictInterestDeclarationFactory,
)
from tests.factories.sample_factory import lab_user
from tests.factories.structure_approval_factory import structure_process
from tests.factories.task_listing_factory import add_task

VIEWERS = [
    'admin',
    'bracvam',
    'proponent',
    'group_manager',
    'study_manager',
    'sponsor',
    'sample_selection_group',
    'statistician',
    'collaborator',
    'adhoc_evaluator',
    'peer_reviewer',
    'regulatory_observer',
    'lab_a',
    'lab_b',
    'lead_laboratory',
]
UNOPENED = ('submission_return_review', 'sample_receipt_resolution')
PLAN = 'statistical_plan'
RECEIPT = 'sample_receipt'
ORIGIN = {'Origin': 'https://testserver'}

pytestmark = pytest.mark.asyncio(loop_scope='module')


@pytest_asyncio.fixture(scope='module', loop_scope='module')
async def _module_state(engine):
    async with module_setup_session(engine) as (conn, mod_session, finalize):
        admin = await _make_rbac_user(
            mod_session,
            system_key='administrator',
            name='Administrador',
            codes=(*AI_EVAL_CODES, 'triage.review'),
        )
        bracvam = await _make_rbac_user(
            mod_session,
            system_key='bracvam',
            name='BraCVAM',
            codes=(
                *AI_EVAL_CODES,
                'triage.review',
                'process.participants.manage',
            ),
        )
        with bound_test_client(mod_session) as mod_client:
            ctx = await matrix_process(mod_session, mod_client, admin, bracvam)
        lead = await lab_user(mod_session, ctx.laboratories[1])
        mod_session.add(
            Assignment(
                process_instance_id=ctx.process_id,
                user_id=lead.id,
                assigned_by=lead.id,
                role_key='lead_laboratory',
                laboratory_id=ctx.laboratories[1].id,
            )
        )
        await mod_session.commit()
        ctx.viewers['lead_laboratory'] = lead
        ctx.cargos['lead_laboratory'] = frozenset({'lead_laboratory'})
        ctx.laboratory_ids['lead_laboratory'] = frozenset()
        process = await mod_session.get(ProcessInstance, ctx.process_id)
        for key in UNOPENED:
            await add_task(mod_session, process, key)
        await finalize()
        yield conn, ctx


@pytest_asyncio.fixture
async def session(_module_state):
    async with nested_test_session(_module_state[0]) as test_session:
        yield test_session


@pytest.fixture
def ctx(_module_state):
    base = _module_state[1]
    return SimpleNamespace(
        **{
            **vars(base),
            'viewers': dict(base.viewers),
            'cargos': dict(base.cargos),
            'laboratory_ids': dict(base.laboratory_ids),
        }
    )


def _ok(response):
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


def _tasks_route(client, process_id):
    return _ok(
        client.get(
            '/tasks',
            params={
                'process_id': str(process_id),
                'current_run': 'false',
                'per_page': 100,
            },
        )
    )['data']


def _progress(client, process_id):
    return _ok(client.get(f'/processes/{process_id}/progress'))


def _timeline(client, process_id):
    return _ok(
        client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
    )['data']


async def _tasks(session, process_id):
    """(tarefa, atividade, laboratório da execução) de todo o processo."""
    rows = await session.execute(
        select(Task.id, ActivityInstance.key, ActivityRun.laboratory_id)
        .join(ActivityRun, ActivityRun.id == Task.activity_run_id)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            Task.deleted_at.is_(None),
        )
    )
    return [(str(task_id), key, lab) for task_id, key, lab in rows]


async def _open_runs(session, process_id):
    rows = await session.execute(
        select(ActivityInstance.key, ActivityRun.laboratory_id)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityRun.status == 'IN_PROGRESS',
        )
    )
    return rows.all()


async def _activity_keys(session, process_id):
    return set(
        await session.scalars(
            select(ActivityInstance.key).where(
                ActivityInstance.process_instance_id == process_id
            )
        )
    )


def _shown_activities(progress):
    return {
        activity['key']
        for phase in progress['phases']
        for activity in phase['activities']
    }


def _shown_runs(progress):
    return sorted(
        (activity['key'], str((run['laboratory'] or {}).get('id')))
        for phase in progress['phases']
        for activity in phase['activities']
        for run in activity['open_runs']
    )


def _allows(ctx, viewer, key, level, laboratory_id=None):
    return current_access_matrix().allows(
        ctx.cargos[viewer],
        key,
        level,
        laboratory_id,
        ctx.laboratory_ids[viewer],
    )


# ------------------------------------------------------- células


@pytest.mark.asyncio
@pytest.mark.parametrize('viewer', VIEWERS)
async def test_celula_acompanhar_decide_o_andamento(
    client, session, ctx, viewer
):
    authenticate(client, ctx.viewers[viewer])

    progress = _progress(client, ctx.process_id)

    keys = await _activity_keys(session, ctx.process_id)
    assert _shown_activities(progress) == {
        key for key in keys if _allows(ctx, viewer, key, 'track')
    }
    assert _shown_runs(progress) == sorted(
        (key, str(lab))
        for key, lab in await _open_runs(session, ctx.process_id)
        if _allows(ctx, viewer, key, 'track', lab)
    )


@pytest.mark.asyncio
@pytest.mark.parametrize('viewer', VIEWERS)
async def test_celula_ver_decide_a_tarefa_e_a_leitura(
    client, session, ctx, viewer
):
    authenticate(client, ctx.viewers[viewer])
    tasks = await _tasks(session, ctx.process_id)
    expected = {
        task_id
        for task_id, key, lab in tasks
        if _allows(ctx, viewer, key, 'view', lab)
    }

    listed = {task['id'] for task in _tasks_route(client, ctx.process_id)}

    assert listed == expected
    for task_id, key, _ in tasks:
        status = client.get(f'/tasks/{task_id}').status_code
        assert status == (
            HTTPStatus.OK if task_id in expected else HTTPStatus.NOT_FOUND
        ), key


@pytest.mark.asyncio
@pytest.mark.parametrize('viewer', VIEWERS)
async def test_celula_editar_decide_can_act_e_a_acao(
    client, session, ctx, viewer
):
    authenticate(client, ctx.viewers[viewer])
    tasks = await _tasks(session, ctx.process_id)
    by_id = {task_id: (key, lab) for task_id, key, lab in tasks}

    for task in _tasks_route(client, ctx.process_id):
        key, lab = by_id[task['id']]
        assert task['can_act'] is _allows(ctx, viewer, key, 'edit', lab), key
    for key in sorted(await _activity_keys(session, ctx.process_id)):
        status = client.put(
            f'/processes/{ctx.process_id}/activities/{key}/form',
            json={'values': {}},
            headers=ORIGIN,
        ).status_code
        if not _allows(ctx, viewer, key, 'view'):
            assert status == HTTPStatus.NOT_FOUND, key
        elif not _allows(ctx, viewer, key, 'edit'):
            assert status == HTTPStatus.FORBIDDEN, key
        else:
            # Quem edita passa da concessão; o resto depende do formulário.
            assert status != HTTPStatus.FORBIDDEN, key


# ------------------------------------------------- desvios da US2


async def _task_of(session, process_id, key, laboratory_id=None):
    for task_id, task_key, lab in await _tasks(session, process_id):
        if task_key == key and lab == laboratory_id:
            return task_id
    raise AssertionError(key)


async def _run_ids(session, process_id, key):
    return {
        str(run_id)
        for run_id in await session.scalars(
            select(ActivityRun.id)
            .join(ActivityInstance)
            .where(
                ActivityInstance.process_instance_id == process_id,
                ActivityInstance.key == key,
            )
        )
    }


def _labs(ctx):
    return sorted(str(lab.id) for lab in ctx.laboratories)


@pytest.mark.asyncio
async def test_patrocinador_acompanha_os_dois_laboratorios_sem_tarefa(
    client, ctx
):
    authenticate(client, ctx.viewers['sponsor'])

    progress = _progress(client, ctx.process_id)

    receipts = [lab for key, lab in _shown_runs(progress) if key == RECEIPT]
    assert receipts == _labs(ctx)
    assert _tasks_route(client, ctx.process_id) == []


@pytest.mark.asyncio
async def test_laboratorio_a_nao_alcanca_a_execucao_de_b(client, session, ctx):
    lab_b = ctx.laboratories[1].id
    task_b = await _task_of(session, ctx.process_id, RECEIPT, lab_b)
    runs_b = {
        str(run_id)
        for run_id in await session.scalars(
            select(ActivityRun.id).where(ActivityRun.laboratory_id == lab_b)
        )
    }
    authenticate(client, ctx.viewers['lab_a'])

    listed = [t['id'] for t in _tasks_route(client, ctx.process_id)]
    timeline = _timeline(client, ctx.process_id)
    progress = _progress(client, ctx.process_id)
    detail = client.get(f'/tasks/{task_b}')

    assert task_b not in listed
    assert not runs_b & {e['activity_run_id'] for e in timeline}
    assert str(lab_b) not in str(progress)
    assert detail.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_avaliador_ad_hoc_nao_identifica_o_proponente(client, ctx):
    proponent = str(ctx.viewers['proponent'].id)
    authenticate(client, ctx.viewers['adhoc_evaluator'])

    progress = _progress(client, ctx.process_id)
    timeline = _timeline(client, ctx.process_id)

    assert 'proponent' not in {r['role_key'] for r in progress['roles']}
    [created] = [e for e in timeline if e['event_type'] == 'PROCESS_CREATED']
    assert created['user_id'] is None
    assert proponent not in str(timeline)


@pytest.mark.asyncio
async def test_admin_ve_a_definicao_das_amostras_e_recebe_403_nas_amostras(
    client, ctx
):
    assert current_access_matrix().allows(
        {'admin'}, 'sample_definition', 'view'
    )
    authenticate(client, ctx.viewers['admin'])

    response = client.get(f'/processes/{ctx.process_id}/samples')

    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_conflito_de_interesse_bloqueia_a_edicao_da_matriz(
    client, session, ctx
):
    statistician = ctx.viewers['statistician']
    assignment = await session.scalar(
        select(Assignment).where(
            Assignment.process_instance_id == ctx.process_id,
            Assignment.user_id == statistician.id,
        )
    )
    session.add(
        ConflictInterestDeclarationFactory(
            assignment=assignment, has_conflict=True
        )
    )
    await session.commit()
    assert current_access_matrix().allows({'statistician'}, PLAN, 'edit')
    authenticate(client, statistician)

    [task] = _tasks_route(client, ctx.process_id)
    response = client.put(
        f'/processes/{ctx.process_id}/activities/{PLAN}/form',
        json={'values': {}},
        headers=ORIGIN,
    )

    assert task['activity_key'] == PLAN
    assert task['can_act'] is False
    assert response.status_code == HTTPStatus.FORBIDDEN


@pytest.mark.asyncio
async def test_designacao_encerrada_entre_duas_consultas(client, session, ctx):
    statistician = ctx.viewers['statistician']
    task_id = await _task_of(session, ctx.process_id, PLAN)
    authenticate(client, statistician)
    assert [t['id'] for t in _tasks_route(client, ctx.process_id)] == [task_id]

    assignment = await session.scalar(
        select(Assignment).where(
            Assignment.process_instance_id == ctx.process_id,
            Assignment.user_id == statistician.id,
        )
    )
    assignment.revoked_at = datetime.now(UTC)
    await session.commit()

    assert _tasks_route(client, ctx.process_id) == []
    assert client.get(f'/tasks/{task_id}').status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_atividade_por_laboratorio_sem_execucao_aparece_sem_execucao(
    client, session, bracvam_user
):
    ctx = await structure_process(session, bracvam_user)
    authenticate(client, ctx.sponsor)

    progress = _progress(client, ctx.process_id)

    [receipt] = [
        activity
        for phase in progress['phases']
        for activity in phase['activities']
        if activity['key'] == RECEIPT
    ]
    assert receipt['status'] == 'BLOCKED'
    assert receipt['open_runs'] == []


# ------------------------------------------------- desvios da US3


@pytest.mark.asyncio
async def test_cargo_que_so_acompanha_nao_abre_a_atividade(
    client, session, ctx
):
    matrix = current_access_matrix()
    assert matrix.allows({'sponsor'}, PLAN, 'track')
    assert not matrix.allows({'sponsor'}, PLAN, 'view')
    task_id = await _task_of(session, ctx.process_id, PLAN)
    authenticate(client, ctx.viewers['sponsor'])

    listed = [t['id'] for t in _tasks_route(client, ctx.process_id)]
    detail = client.get(f'/tasks/{task_id}')

    assert task_id not in listed
    assert detail.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_atividade_fora_da_matriz_some_para_todos(
    client, session, ctx, use_access_matrix
):
    plan_runs = await _run_ids(session, ctx.process_id, PLAN)
    use_access_matrix(lambda raw: raw['activities'].pop(PLAN))

    for viewer in VIEWERS:
        authenticate(client, ctx.viewers[viewer])
        progress = _progress(client, ctx.process_id)
        tasks = _tasks_route(client, ctx.process_id)
        timeline = _timeline(client, ctx.process_id)

        assert PLAN not in _shown_activities(progress), viewer
        assert PLAN not in {t['activity_key'] for t in tasks}, viewer
        assert not plan_runs & {e['activity_run_id'] for e in timeline}, viewer


@pytest.mark.asyncio
async def test_cargo_sem_concessao_nao_ve_a_atividade_em_rota_nenhuma(
    client, session, ctx, use_access_matrix
):
    def drop_collaborator(raw):
        plan = raw['activities'][PLAN]
        plan['track'] = [c for c in plan['track'] if c != 'collaborator']

    plan_runs = await _run_ids(session, ctx.process_id, PLAN)
    task_id = await _task_of(session, ctx.process_id, PLAN)
    use_access_matrix(drop_collaborator)
    authenticate(client, ctx.viewers['collaborator'])

    progress = _progress(client, ctx.process_id)
    tasks = _tasks_route(client, ctx.process_id)
    timeline = _timeline(client, ctx.process_id)
    detail = client.get(f'/tasks/{task_id}')

    assert PLAN not in _shown_activities(progress)
    assert PLAN not in {t['activity_key'] for t in tasks}
    assert not plan_runs & {e['activity_run_id'] for e in timeline}
    assert detail.status_code == HTTPStatus.NOT_FOUND
