"""Jornada: com tudo desligado, o obrigatório chega (Spec 058, US2).

Personas:

- Lia, analista do primeiro laboratório. Desliga todos os avisos que pode.
- Carla, do Grupo Gestor. Pede um esclarecimento a Lia.
- Bruno, do BraCVAM. Delibera e, em outro estudo, designa Lia.

Estado inicial: a avaliação do Comitê ad hoc encerrada. A ordem dos avisos não
importa: os do teste têm o mesmo `created_at`, porque rodam numa transação só.

Passos:

1. Lia desliga tarefas, andamento e bancada.
2. Carla pede um esclarecimento. Lia espera ver: o aviso do pedido.
3. Carla envia a síntese, os laboratórios destinam as amostras e Bruno
   delibera. Lia espera ver: o aviso do resultado, e só mais ele.
4. Bruno designa Lia em outro estudo. Lia espera ver: o aviso da
   designação.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_participant_router import (
    _process_in_planning_phase,  # noqa: PLC2701
)
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.conclusion_factory import (
    deliberate,
    request_clarification,
)
from tests.integration.journeys.etapa_4_avaliacao_conclusao.test_deliberation_journey import (  # noqa: E501
    avaliacao_encerrada,
    preparar_deliberacao,
)
from tests.integration.journeys.sample_steps import ORIGIN, designate, ok


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest.mark.asyncio
async def test_lia_desliga_tudo_e_recebe_o_obrigatorio(
    session, client, bracvam_user
):
    team = await avaliacao_encerrada(session, client, bracvam_user)
    lia = team.lab_users[0]

    # 1. Lia desliga tudo o que pode.
    authenticate(client, lia)
    antigos = {aviso['id'] for aviso in ok(client.get('/alerts'))['data']}
    ok(
        client.patch(
            '/notification-preferences',
            json={'tasks': False, 'progress': False, 'bench': False},
            headers=ORIGIN,
        )
    )

    def novos():
        """Avisos de Lia desde que desligou."""
        authenticate(client, lia)
        return [
            aviso['kind']
            for aviso in ok(client.get('/alerts'))['data']
            if aviso['id'] not in antigos
        ]

    # 2. O pedido de esclarecimento chega.
    authenticate(client, team.manager)
    ok(
        request_clarification(client, team.process_id, lia),
        HTTPStatus.CREATED,
    )
    assert set(novos()) == {'clarification_requested'}

    # 3. A deliberação chega, e as tarefas abertas até ela, não.
    preparar_deliberacao(client, team)
    authenticate(client, bracvam_user)
    ok(deliberate(client, team.process_id), HTTPStatus.CREATED)
    assert set(novos()) == {
        'clarification_requested',
        'final_deliberation_recorded',
    }

    # 4. A designação em outro estudo chega.
    outro, _ = await _process_in_planning_phase(client, session, bracvam_user)
    authenticate(client, bracvam_user)
    designate(client, outro, lia, 'sponsor')
    assert set(novos()) == {
        'clarification_requested',
        'final_deliberation_recorded',
        'assignment_created',
    }
