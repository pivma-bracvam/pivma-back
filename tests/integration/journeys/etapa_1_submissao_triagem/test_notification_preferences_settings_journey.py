"""Jornada: a pessoa confere e guarda as preferências (Spec 058, US3).

Personas:

- Ana, recém-cadastrada. Quer saber o que pode desligar.
- Beto, outra conta. Não deve ser afetado.

Passos:

1. Ana entra e abre as preferências. Espera ver: as quatro categorias
   ligadas, e só designações travada.
2. Desliga bancada, sai e entra de novo. Espera ver: bancada desligada.
3. Beto entra. Espera ver: as quatro ligadas.
"""

import pytest

from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    sign_up,
)
from tests.integration.journeys.sample_steps import ok

URL = '/notification-preferences'


def _categories(client, field='enabled'):
    return {
        item['key']: item[field] for item in ok(client.get(URL))['categories']
    }


@pytest.mark.asyncio
async def test_pessoa_desliga_bancada_e_a_escolha_fica(
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    sign_up(client, 'ana')
    sign_up(client, 'beto')
    all_on = dict.fromkeys(('tasks', 'progress', 'assignments', 'bench'), True)

    # 1. Ana vê tudo ligado.
    log_in(client, 'ana')
    assert _categories(client) == all_on
    mandatory = _categories(client, 'mandatory')
    assert [key for key, value in mandatory.items() if value] == [
        'assignments'
    ]

    # 2. Desliga bancada, e a escolha continua na sessão seguinte.
    ok(client.patch(URL, json={'bench': False}))
    log_out(client)
    log_in(client, 'ana')
    assert _categories(client) == {**all_on, 'bench': False}

    # 3. Beto não é afetado.
    log_out(client)
    log_in(client, 'beto')
    assert _categories(client) == all_on
