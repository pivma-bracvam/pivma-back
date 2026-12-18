"""Uma mudança da matriz alcança o processo já criado (Spec 051, US1).

Cada caso cria o processo com a matriz do repositório, troca a matriz com
`use_access_matrix`, como um deploy faria, e confere a consulta seguinte,
sem migração e sem versão nova de template.
"""

from http import HTTPStatus

import pytest
from sqlalchemy import select

from pivma.core.services.notifications import alerts as alert_service
from pivma.infra.db.models import ActivityInstance, ActivityRun, Task
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.access_matrix_factory import matrix_process
from tests.factories.alert_factory import alerts_for
from tests.factories.structure_approval_factory import (
    designate,
    planning_process,
    structure_process,
)

ORIGIN = {'Origin': 'https://testserver'}
PLAN = 'statistical_plan'
TRIAGE = 'triage_evaluation'
APPROVAL = 'structure_approval'
ROLE_ASSIGNMENTS = (
    'assign_sample_selection_group',
    'assign_lead_laboratory',
    'assign_participating_laboratory',
    'assign_statistician',
    'assign_collaborator',
    'assign_adhoc_evaluator',
)


def _ok(response):
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()


def _tasks(client, process_id):
    data = _ok(
        client.get(
            '/tasks', params={'process_id': str(process_id), 'per_page': 100}
        )
    )['data']
    return {task['activity_key']: task for task in data}


def _timeline_runs(client, process_id):
    data = _ok(
        client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
    )['data']
    return {event['activity_run_id'] for event in data}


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


async def _task_id(session, process_id, key):
    return str(
        await session.scalar(
            select(Task.id)
            .join(ActivityRun)
            .join(ActivityInstance)
            .where(
                ActivityInstance.process_instance_id == process_id,
                ActivityInstance.key == key,
            )
        )
    )


def _grant(key, level, cargo):
    def change(raw):
        row = raw['activities'][key]
        row[level] = [*row.get(level, []), cargo]

    return change


def _revoke(key, level, cargo):
    def change(raw):
        row = raw['activities'][key]
        row[level] = [c for c in row[level] if c != cargo]

    return change


def _designate(client, process_id, user_id, role_key):
    return client.post(
        f'/processes/{process_id}/participants',
        json={'user_id': str(user_id), 'role_key': role_key},
        headers=ORIGIN,
    )


@pytest.mark.asyncio
async def test_nova_concessao_de_ver_aparece_no_processo_ja_criado(
    client, session, bracvam_user, use_access_matrix
):
    ctx = await structure_process(session, bracvam_user)
    plan_runs = await _run_ids(session, ctx.process_id, PLAN)
    authenticate(client, ctx.sponsor)
    assert PLAN not in _tasks(client, ctx.process_id)

    use_access_matrix(_grant(PLAN, 'view', 'sponsor'))

    assert PLAN in _tasks(client, ctx.process_id)
    assert plan_runs <= _timeline_runs(client, ctx.process_id)


@pytest.mark.asyncio
async def test_concessao_de_ver_retirada_some_do_processo_ja_criado(
    client, session, bracvam_user, use_access_matrix
):
    ctx = await structure_process(session, bracvam_user)
    triage_runs = await _run_ids(session, ctx.process_id, TRIAGE)
    task_id = await _task_id(session, ctx.process_id, TRIAGE)
    authenticate(client, ctx.proponent)
    assert TRIAGE in _tasks(client, ctx.process_id)

    use_access_matrix(_revoke(TRIAGE, 'view', 'proponent'))

    assert TRIAGE not in _tasks(client, ctx.process_id)
    assert not triage_runs & _timeline_runs(client, ctx.process_id)
    detail = client.get(f'/tasks/{task_id}')
    assert detail.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.asyncio
async def test_nova_concessao_de_editar_deixa_o_grupo_gestor_agir(
    client, session, bracvam_user, use_access_matrix
):
    ctx = await structure_process(session, bracvam_user, send_plan=False)
    form = f'/processes/{ctx.process_id}/activities/{PLAN}/form'
    authenticate(client, ctx.manager)
    assert client.put(
        form, json={'values': {}}, headers=ORIGIN
    ).status_code == (HTTPStatus.NOT_FOUND)

    use_access_matrix(_grant(PLAN, 'edit', 'group_manager'))

    assert _tasks(client, ctx.process_id)[PLAN]['can_act'] is True
    _ok(client.put(form, json={'values': {}}, headers=ORIGIN))


@pytest.mark.asyncio
async def test_nova_concessao_de_editar_inclui_o_grupo_gestor_no_alert(
    client, session, ai_eval_admin, bracvam_user, use_access_matrix
):
    use_access_matrix(_grant(PLAN, 'edit', 'group_manager'))

    ctx = await matrix_process(session, client, ai_eval_admin, bracvam_user)

    alerts = await alerts_for(
        session, ctx.viewers['group_manager'], alert_service.TASK_OPENED
    )
    assert PLAN in {alert.params['activity_key'] for alert in alerts}


@pytest.mark.asyncio
async def test_sem_editar_a_atribuicao_o_grupo_gestor_nao_designa(
    client, session, bracvam_user, use_access_matrix
):
    ctx = await planning_process(session, bracvam_user)
    await designate(session, ctx, ctx.manager, 'group_manager')
    await designate(session, ctx, ctx.sponsor, 'sponsor')
    use_access_matrix(_revoke('assign_statistician', 'edit', 'group_manager'))
    authenticate(client, ctx.manager)

    refused = _designate(
        client, ctx.process_id, ctx.statistician.id, 'statistician'
    )
    participants = _ok(client.get(f'/processes/{ctx.process_id}/participants'))

    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert {p['user']['id'] for p in participants['data']} >= {
        str(ctx.proponent.id),
        str(ctx.manager.id),
        str(ctx.sponsor.id),
    }


@pytest.mark.asyncio
async def test_sem_editar_atribuicao_alguma_ve_so_a_propria_designacao(
    client, session, bracvam_user, use_access_matrix
):
    ctx = await planning_process(session, bracvam_user)
    await designate(session, ctx, ctx.manager, 'group_manager')
    await designate(session, ctx, ctx.sponsor, 'sponsor')

    def without_group_manager(raw):
        for key in ROLE_ASSIGNMENTS:
            _revoke(key, 'edit', 'group_manager')(raw)

    use_access_matrix(without_group_manager)
    authenticate(client, ctx.manager)

    participants = _ok(client.get(f'/processes/{ctx.process_id}/participants'))

    assert {p['user']['id'] for p in participants['data']} == {
        str(ctx.manager.id)
    }


@pytest.mark.asyncio
async def test_mudar_quem_acompanha_nao_muda_quem_recebe_o_alert(
    client, session, ai_eval_admin, bracvam_user, use_access_matrix
):
    use_access_matrix(
        lambda raw: raw['activities'][APPROVAL].update(track=[], view=[])
    )

    ctx = await matrix_process(session, client, ai_eval_admin, bracvam_user)

    receivers = {
        label
        for label, user in ctx.viewers.items()
        for alert in await alerts_for(session, user, alert_service.TASK_OPENED)
        if alert.params['activity_key'] == APPROVAL
    }
    assert receivers == {'bracvam', 'group_manager'}
