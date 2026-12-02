"""Jornada: a equipe muda uma regra num lugar só (Spec 051, US1).

Estado inicial: ambiente novo, com o BraCVAM cadastrado pelo administrador.
O processo do template 1 chega ao Plano Estatístico pela API pública, e o
Estatístico envia o plano.

Passos:

1. O Patrocinador entra e não vê a tarefa do Plano Estatístico.
2. A equipe concede ao Patrocinador o nível ver do Plano Estatístico na
   matriz, como num deploy. O Patrocinador vê a tarefa e os eventos dela na
   linha do tempo do processo já criado.
3. A equipe retira a concessão. Na consulta seguinte, a tarefa e os eventos
   somem.

Os desvios ficam em `tests/api/routers/test_access_matrix_change.py`.
"""

import pytest
from sqlalchemy import select

from pivma.core.database.models import (
    ActivityInstance,
    ActivityRun,
    User,
)
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
)
from tests.integration.journeys.sample_steps import (
    complete_study_team,
    my_tasks,
    ok,
    open_sample_definition,
    study_team,
)

FACTORY_PASSWORD = 'Factory-Passphrase-2026'
PLAN = 'statistical_plan'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _plan_events(client, process_id, plan_runs):
    timeline = ok(
        client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
    )
    return [e for e in timeline['data'] if e['activity_run_id'] in plan_runs]


def _grant_sponsor_view(raw):
    plan = raw['activities'][PLAN]
    plan['view'] = [*plan['view'], 'sponsor']


@pytest.mark.asyncio
async def test_equipe_concede_e_retira_a_visao_do_plano_ao_patrocinador(
    journey_client, session, monkeypatch, use_access_matrix
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'helena')
    helena = await session.scalar(
        select(User).where(User.username == 'helena')
    )
    team = await study_team(session, lab_count=1)
    process_id = open_sample_definition(client, team, helena)
    complete_study_team(client, team, process_id, helena)
    client.cookies.clear()
    plan_runs = {
        str(run_id)
        for run_id in await session.scalars(
            select(ActivityRun.id)
            .join(ActivityInstance)
            .where(ActivityInstance.key == PLAN)
        )
    }

    # 1. O Patrocinador não vê o Plano Estatístico.
    log_in(client, team.sponsor.username, FACTORY_PASSWORD)
    assert PLAN not in my_tasks(client, process_id)
    assert _plan_events(client, process_id, plan_runs) == []
    log_out(client)

    # 2. A equipe concede o ver na matriz; o processo já criado segue.
    use_access_matrix(_grant_sponsor_view)
    log_in(client, team.sponsor.username, FACTORY_PASSWORD)
    assert my_tasks(client, process_id)[PLAN]['can_act'] is False
    assert _plan_events(client, process_id, plan_runs) != []
    log_out(client)

    # 3. A equipe retira a concessão; a tarefa e os eventos somem.
    use_access_matrix(lambda raw: None)
    log_in(client, team.sponsor.username, FACTORY_PASSWORD)
    assert PLAN not in my_tasks(client, process_id)
    assert _plan_events(client, process_id, plan_runs) == []
