"""Jornada da Etapa 4: consulta pública dos métodos (Spec 057, US4).

Fonte: issue #34.

Personas:

- Um visitante, sem conta. Quer saber quais métodos foram validados.
- Bruno, do BraCVAM. Decide o que aparece na consulta.
- Carla, do Grupo Gestor. Deliberou, mas não publica.

Estado inicial: o estudo deliberado por Bruno e ainda não publicado.

Os desvios ficam em `tests/api/routers/test_public_methods.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.conclusion_factory import (
    DELIBERATION,
    REPORT,
    deliberate,
    publish,
)
from tests.integration.journeys.etapa_4_avaliacao_conclusao.test_deliberation_journey import (  # noqa: E501
    estudo_pronto,
)
from tests.integration.journeys.sample_steps import ok


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _metodos(client):
    """O que o visitante, sem conta, encontra na consulta."""
    client.cookies.clear()
    return ok(client.get('/public/methods'))['data']


@pytest.mark.asyncio
async def test_visitante_consulta_o_metodo_que_o_bracvam_publica(
    session, client, bracvam_user
):
    """Bruno publica o método, o visitante o consulta, e Bruno o recolhe.

    Passos:

    1. O visitante abre a consulta. Espera ver: nada, porque Bruno ainda
       não publicou.
    2. Bruno publica.
    3. O visitante abre a consulta. Espera ver: o método, o resultado e as
       recomendações.
    4. Baixa o relatório. Espera ver: o PDF.
    5. Carla tenta recolher o método. Espera ver: a recusa.
    6. Bruno recolhe. O visitante não encontra mais o método nem o PDF.
    """
    team = await estudo_pronto(session, client, bracvam_user)
    process_id = team.process_id
    authenticate(client, bracvam_user)
    ok(deliberate(client, process_id), HTTPStatus.CREATED)

    # 1. Nada publicado.
    assert _metodos(client) == []

    # 2. Bruno publica.
    authenticate(client, bracvam_user)
    ok(publish(client, process_id))

    # 3. O visitante encontra o método.
    [metodo] = _metodos(client)
    assert metodo['verdict'] == DELIBERATION['verdict']
    assert metodo['recommendations'] == DELIBERATION['recommendations']

    # 4. E baixa o relatório.
    endereco = f'/public/methods/{metodo["code"]}/report'
    relatorio = client.get(endereco)
    assert relatorio.status_code == HTTPStatus.OK
    assert relatorio.content == REPORT

    # 5. Carla não recolhe.
    authenticate(client, team.manager)
    recusa = publish(client, process_id, is_public=False)
    assert recusa.status_code == HTTPStatus.FORBIDDEN

    # 6. Bruno recolhe, e o método some.
    authenticate(client, bracvam_user)
    ok(publish(client, process_id, is_public=False))
    assert _metodos(client) == []
    assert client.get(endereco).status_code == HTTPStatus.NOT_FOUND
