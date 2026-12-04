"""Jornada: atividade fora da matriz não entra (Spec 051, US3).

Estado inicial: ambiente novo, com os templates padrão carregados.

Passos:

1. A equipe tenta carregar um template com uma atividade nova, sem linha na
   matriz de acesso. A carga falha e nomeia a atividade, sem gravar nada.
2. A equipe inclui a linha da atividade na matriz e carrega o template de
   novo. A carga passa.
3. O proponente se cadastra, entra e cria um processo do template novo. O
   andamento mostra a atividade nova, que a matriz deixa acompanhar.

Os desvios ficam em
`tests/integration/bootstrap/test_access_matrix_bootstrap.py`.
"""

from http import HTTPStatus

import pytest
from sqlalchemy import func, select

from pivma.bootstrap_process_templates import sync_template_from_dict
from pivma.core.database.models import ProcessTemplate
from pivma.core.process_engine import ValidationError
from tests.factories.access_matrix_factory import (
    NEW_KEY,
    new_activity_row,
    template_with_new_activity,
)
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    sign_up,
)
from tests.integration.journeys.sample_steps import ok


@pytest.mark.asyncio
async def test_template_com_atividade_fora_da_matriz_so_carrega_com_a_linha(
    journey_client, session, monkeypatch, use_access_matrix
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    data = template_with_new_activity()

    # 1. Sem a linha na matriz, a carga falha e nomeia a atividade.
    with pytest.raises(ValidationError, match=NEW_KEY):
        await sync_template_from_dict(session, data)
    await session.rollback()
    loaded = await session.scalar(
        select(func.count())
        .select_from(ProcessTemplate)
        .where(ProcessTemplate.key == data['process_template']['key'])
    )
    assert loaded == 0

    # 2. Com a linha, a carga passa.
    use_access_matrix(new_activity_row)
    await sync_template_from_dict(session, data)

    # 3. O proponente cria o processo e acompanha a atividade nova.
    sign_up(client, 'proponente')
    log_in(client, 'proponente')
    process_id = ok(
        client.post(
            '/processes',
            json={
                'template_key': data['process_template']['key'],
                'title': 'Piloto da matriz',
            },
        ),
        HTTPStatus.CREATED,
    )['id']
    progress = ok(client.get(f'/processes/{process_id}/progress'))
    assert NEW_KEY in {
        activity['key']
        for phase in progress['phases']
        for activity in phase['activities']
    }
