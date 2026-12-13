"""Jornada: a submissão passa pela IA, pelo retorno e pela triagem duas vezes
(Spec 059, US3).

Estado inicial: ambiente novo, com uma avaliação de IA de critério crítico
no campo de método do template 4 (Dossiê). O provedor de IA é o fake, e a
pré-avaliação roda de forma síncrona por `pre_evaluation._execute`.

Passos:

1. O proponente envia a submissão; a IA ainda avalia.
2. A IA reprova; abre a revisão do retorno para o proponente.
3. O proponente contesta a IA (revisão direta); abre a triagem.
4. O BraCVAM pede ajustes; abre de novo a revisão do retorno.
5. O proponente escolhe revisar; a submissão reabre.
6. O proponente reenvia com o critério atendido; a IA aprova e abre a
   triagem.
7. O BraCVAM aprova; a fase de submissão e triagem termina.

Em cada passo, o andamento (`GET /processes/{id}/progress`) e as tarefas
(`GET /tasks`) mostram o que a API mostrava antes da reestruturação do
workflow. A jornada trava esse resultado para as etapas 6 e 7.
"""

from http import HTTPStatus
from uuid import UUID

import pytest

from pivma.core.bootstrap.system import BRACVAM_PROFILE_ID
from pivma.core.services.submission import pre_evaluation as svc
from tests.ai_eval_helpers import (
    FULL_VALUES,
    NON_COMPLIANT_STATEMENT,
    create_and_submit_process,
    publish_evaluation_and_assign,
)
from tests.integration.journeys.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    process_tasks,
    sign_up,
)

FORM = '/processes/{pid}/activities/proposal_submission/form'
WATCHED = (
    'proposal_submission',
    'submission_return_review',
    'triage_evaluation',
)


def _phase_1(client, pid):
    """Status da fase 1 e das atividades acompanhadas, como o andamento
    mostra."""
    response = client.get(f'/processes/{pid}/progress')
    assert response.status_code == HTTPStatus.OK, response.text
    phase = response.json()['phases'][0]
    activities = {a['key']: a['status'] for a in phase['activities']}
    return phase['status'], {key: activities[key] for key in WATCHED}


def _task_status(client, pid):
    """Status da tarefa mais recente de cada atividade acompanhada."""
    tasks = process_tasks(client, pid)
    return {key: tasks[key]['status'] for key in WATCHED if key in tasks}


async def _finish_ai(session, body):
    await svc._execute(session, UUID(body['pre_evaluation']['run_id']))


@pytest.mark.asyncio
async def test_submissao_passa_pela_ia_pelo_retorno_e_pela_triagem(
    journey_client, session, monkeypatch, fake_provider
):
    del fake_provider
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    triador = sign_up(client, 'triador')
    log_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    publish_evaluation_and_assign(
        client, severity='critical', statement=NON_COMPLIANT_STATEMENT
    )
    granted = client.post(
        f'/rbac/users/{triador["id"]}/profiles/{BRACVAM_PROFILE_ID}'
    )
    assert granted.status_code == HTTPStatus.CREATED, granted.text
    log_out(client)

    # 1. O proponente envia a submissão; a IA ainda avalia.
    sign_up(client, 'proponente')
    log_in(client, 'proponente')
    first = create_and_submit_process(client)
    assert first['status_code'] == HTTPStatus.OK, first['body']
    pid = first['process_id']
    assert _phase_1(client, pid) == (
        'IN_PROGRESS',
        {
            'proposal_submission': 'COMPLETED',
            'submission_return_review': 'BLOCKED',
            'triage_evaluation': 'BLOCKED',
        },
    )
    assert _task_status(client, pid) == {'proposal_submission': 'COMPLETED'}

    # 2. A IA reprova; abre a revisão do retorno para o proponente.
    await _finish_ai(session, first['body'])
    assert _phase_1(client, pid) == (
        'IN_PROGRESS',
        {
            'proposal_submission': 'COMPLETED',
            'submission_return_review': 'IN_PROGRESS',
            'triage_evaluation': 'BLOCKED',
        },
    )
    assert _task_status(client, pid) == {
        'proposal_submission': 'COMPLETED',
        'submission_return_review': 'READY',
    }

    # 3. O proponente contesta a IA (revisão direta); abre a triagem.
    contest = client.post(
        f'/processes/{pid}/return-review',
        json={'choice': 'CONTEST_AI', 'justification': 'A IA errou.'},
    )
    assert contest.status_code == HTTPStatus.OK, contest.text
    assert _phase_1(client, pid) == (
        'IN_PROGRESS',
        {
            'proposal_submission': 'COMPLETED',
            'submission_return_review': 'BLOCKED',
            'triage_evaluation': 'IN_PROGRESS',
        },
    )
    assert _task_status(client, pid) == {
        'proposal_submission': 'COMPLETED',
        'submission_return_review': 'COMPLETED',
        'triage_evaluation': 'READY',
    }
    log_out(client)

    # 4. O BraCVAM pede ajustes; abre de novo a revisão do retorno.
    log_in(client, 'triador')
    revision = client.post(
        f'/processes/{pid}/triage/decision',
        json={'outcome': 'NEEDS_REVISION', 'justification': 'Ajustar.'},
    )
    assert revision.status_code == HTTPStatus.OK, revision.text
    assert revision.json()['return_review_run'] == 2  # noqa: PLR2004
    assert _phase_1(client, pid) == (
        'IN_PROGRESS',
        {
            'proposal_submission': 'COMPLETED',
            'submission_return_review': 'IN_PROGRESS',
            'triage_evaluation': 'BLOCKED',
        },
    )
    log_out(client)

    # 5. O proponente escolhe revisar; a submissão reabre.
    log_in(client, 'proponente')
    revise = client.post(
        f'/processes/{pid}/return-review', json={'choice': 'REVISE'}
    )
    assert revise.status_code == HTTPStatus.OK, revise.text
    assert _phase_1(client, pid) == (
        'IN_PROGRESS',
        {
            'proposal_submission': 'IN_PROGRESS',
            'submission_return_review': 'BLOCKED',
            'triage_evaluation': 'BLOCKED',
        },
    )
    assert _task_status(client, pid) == {
        'proposal_submission': 'READY',
        'submission_return_review': 'COMPLETED',
        'triage_evaluation': 'COMPLETED',
    }

    # 6. O proponente reenvia com o critério atendido; a IA aprova e abre a
    #    triagem.
    values = {
        **FULL_VALUES,
        'method_description': (
            f'{FULL_VALUES["method_description"]} Inclui cronograma '
            'financeiro aprovado.'
        ),
    }
    second = client.post(FORM.format(pid=pid), json={'values': values})
    assert second.status_code == HTTPStatus.OK, second.text
    assert second.json()['run_number'] == 2  # noqa: PLR2004
    await _finish_ai(session, second.json())
    assert _phase_1(client, pid) == (
        'IN_PROGRESS',
        {
            'proposal_submission': 'COMPLETED',
            'submission_return_review': 'BLOCKED',
            'triage_evaluation': 'IN_PROGRESS',
        },
    )
    assert _task_status(client, pid) == {
        'proposal_submission': 'COMPLETED',
        'submission_return_review': 'COMPLETED',
        'triage_evaluation': 'READY',
    }
    log_out(client)

    # 7. O BraCVAM aprova; a fase de submissão e triagem termina.
    log_in(client, 'triador')
    approved = client.post(
        f'/processes/{pid}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Aprovado.'},
    )
    assert approved.status_code == HTTPStatus.OK, approved.text
    assert approved.json()['process_status'] == 'OPEN'
    assert _phase_1(client, pid) == (
        'COMPLETED',
        {
            'proposal_submission': 'COMPLETED',
            'submission_return_review': 'BLOCKED',
            'triage_evaluation': 'COMPLETED',
        },
    )
    assert _task_status(client, pid) == {
        'proposal_submission': 'COMPLETED',
        'submission_return_review': 'COMPLETED',
        'triage_evaluation': 'COMPLETED',
    }
