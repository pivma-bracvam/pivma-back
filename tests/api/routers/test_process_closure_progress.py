"""Caracterização dos três encerramentos de processo (Spec 059, T039a-c).

Depois de cada encerramento, `GET /processes/{id}/progress` mostra o status
de cada fase e atividade. Na rejeição pela triagem e na desistência (issue
#111), fases e atividades não concluídas ficam `CANCELLED`; na deliberação
final, as fases concluem. A referência em `data/process_closure_progress.json`
registra o resultado esperado de cada encerramento.
"""

import json
from http import HTTPStatus
from pathlib import Path

import pytest

from pivma.core.bootstrap.templates import bootstrap_all_templates
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.collection_template_factory import ORIGIN
from tests.factories.conclusion_factory import (
    deliberate,
    ok,
    open_deliberation,
)
from tests.factories.submission_factory import submission_values
from tests.factories.user_factory import UserFactory

REFERENCE = json.loads(
    (
        Path(__file__).parent / 'data' / 'process_closure_progress.json'
    ).read_text(encoding='utf-8')
)


@pytest.fixture(autouse=True)
def attachments(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _progress(client, pid):
    """Fases e atividades com o status que o andamento mostra."""
    body = ok(client.get(f'/processes/{pid}/progress'))
    assert body['process_id'] == str(pid)
    return [
        {
            'key': phase['key'],
            'status': phase['status'],
            'activities': {
                activity['key']: activity['status']
                for activity in phase['activities']
            },
        }
        for phase in body['phases']
    ]


async def _triage_decision(client, session, bracvam_user, outcome):
    """O proponente envia a submissão e a triagem decide `outcome`."""
    await bootstrap_all_templates(session)
    proponent = UserFactory()
    session.add(proponent)
    await session.commit()
    authenticate(client, proponent)
    pid = ok(
        client.post(
            '/processes',
            json={
                'template_key': 'pre_validated_method',
                'title': 'Processo 1',
            },
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )['id']
    ok(
        client.post(
            f'/processes/{pid}/activities/proposal_submission/form',
            json={'values': submission_values()},
            headers=ORIGIN,
        )
    )
    authenticate(client, bracvam_user)
    ok(
        client.post(
            f'/processes/{pid}/triage/decision',
            json={'outcome': outcome, 'justification': 'Decisão.'},
            headers=ORIGIN,
        )
    )
    return proponent, pid


@pytest.mark.asyncio
async def test_rejection_in_triage_cancels_open_phases_and_activities(
    client, session, bracvam_user
):
    _, pid = await _triage_decision(client, session, bracvam_user, 'REJECTED')

    assert _progress(client, pid) == REFERENCE['triage_rejection']


@pytest.mark.asyncio
async def test_withdrawal_keeps_the_phases_of_today(
    client, session, bracvam_user
):
    proponent, pid = await _triage_decision(
        client, session, bracvam_user, 'NEEDS_REVISION'
    )
    authenticate(client, proponent)
    withdrawn = ok(
        client.post(
            f'/processes/{pid}/return-review',
            json={'choice': 'WITHDRAW', 'justification': 'Desisto.'},
            headers=ORIGIN,
        )
    )
    assert withdrawn['process_status'] == 'CLOSED'

    assert _progress(client, pid) == REFERENCE['withdrawal']


@pytest.mark.asyncio
async def test_final_deliberation_keeps_the_phases_of_today(client, session):
    ctx = await open_deliberation(client, session)
    authenticate(client, ctx.group_manager)
    ok(deliberate(client, ctx.process_id), HTTPStatus.CREATED)

    assert _progress(client, ctx.process_id) == REFERENCE['final_deliberation']
