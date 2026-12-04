"""Jornada: cada cargo continua vendo o que via (Spec 051, US2).

A matriz de acesso troca a fonte das concessões. Esta jornada passa no
código anterior à matriz e continua passando depois da troca.

Estado inicial: ambiente novo, com o BraCVAM cadastrado pelo administrador.
O processo do template 1 chega à Fase 3 pela API pública, com os
laboratórios A e B e o recebimento aberto nos dois.

Passos:

1. O Patrocinador entra: vê no andamento os recebimentos de A e B, e o
   `/tasks` vem vazio.
2. O laboratório A entra: vê só o próprio recebimento, no `/tasks` e no
   andamento, e só as pessoas do próprio laboratório.
3. O avaliador ad hoc entra: não vê o proponente no andamento, e os eventos
   do proponente chegam sem autor na linha do tempo.
4. O proponente entra: abre a tarefa da triagem e recebe `403` ao tentar
   decidi-la.

Os desvios ficam em `tests/api/routers/test_access_matrix_cells.py`.
"""

from http import HTTPStatus

import pytest
from sqlalchemy import select

from pivma.core.database.models import User
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.sample_factory import substance_payload
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
)
from tests.integration.journeys.sample_steps import (
    ORIGIN,
    approve_structure,
    complete_study_team,
    my_tasks,
    ok,
    open_sample_definition,
    register_substance,
    study_team,
)

FACTORY_PASSWORD = 'Factory-Passphrase-2026'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _enter(client, user):
    log_in(client, user.username, FACTORY_PASSWORD)


def _progress(client, process_id):
    return ok(client.get(f'/processes/{process_id}/progress'))


def _receipt_labs(progress):
    return [
        run['laboratory']['id']
        for phase in progress['phases']
        for activity in phase['activities']
        if activity['key'] == 'sample_receipt'
        for run in activity['open_runs']
    ]


def _people(progress):
    return {
        role['role_key']: [p['user']['id'] for p in role['people']]
        for role in progress['roles']
    }


@pytest.mark.asyncio
async def test_cada_cargo_ve_na_fase_3_o_que_via_antes_da_matriz(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'helena')
    helena = await session.scalar(
        select(User).where(User.username == 'helena')
    )
    team = await study_team(session, lab_count=2)
    lab_a, lab_b = (str(lab.id) for lab in team.laboratories)
    process_id = open_sample_definition(client, team, helena)
    complete_study_team(client, team, process_id, helena)
    authenticate(client, team.selector)
    register_substance(client, process_id, substance_payload())
    ok(
        client.post(
            f'/processes/{process_id}/samples/complete', headers=ORIGIN
        )
    )
    approve_structure(client, process_id, helena)
    client.cookies.clear()

    # 1. O Patrocinador acompanha os dois laboratórios e não tem tarefa.
    _enter(client, team.sponsor)
    assert sorted(_receipt_labs(_progress(client, process_id))) == sorted([
        lab_a,
        lab_b,
    ])
    assert my_tasks(client, process_id) == {}
    log_out(client)

    # 2. O laboratório A vê só o próprio recebimento e a própria equipe.
    _enter(client, team.lab_users[0])
    tasks = my_tasks(client, process_id)
    assert list(tasks) == ['sample_receipt']
    assert tasks['sample_receipt']['laboratory']['id'] == lab_a
    progress = _progress(client, process_id)
    assert _receipt_labs(progress) == [lab_a]
    assert _people(progress)['participating_laboratory'] == [
        str(team.lab_users[0].id)
    ]
    assert lab_b not in str(progress)
    log_out(client)

    # 3. O avaliador ad hoc não identifica o proponente.
    _enter(client, team.adhoc)
    assert 'proponent' not in _people(_progress(client, process_id))
    timeline = ok(
        client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
    )
    [created] = [
        e for e in timeline['data'] if e['event_type'] == 'PROCESS_CREATED'
    ]
    assert created['user_id'] is None
    assert str(team.proponent.id) not in str(timeline)
    log_out(client)

    # 4. O proponente abre a triagem e não a decide.
    _enter(client, team.proponent)
    triage = my_tasks(client, process_id)['triage_evaluation']
    assert triage['can_act'] is False
    ok(client.get(f'/tasks/{triage["id"]}'))
    decided = client.post(
        f'/processes/{process_id}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Aderente.'},
    )
    assert decided.status_code == HTTPStatus.FORBIDDEN, decided.text
