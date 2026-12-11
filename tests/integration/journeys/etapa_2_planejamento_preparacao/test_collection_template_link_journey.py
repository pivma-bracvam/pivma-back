"""Jornada do vínculo do template de coleta (Spec 055, US2; FR-003 a FR-005).

Persona: Beatriz, da equipe BraCVAM. Antes de abrir a bancada, ela confere a
estrutura do estudo e precisa garantir que o laboratório saberá quais
colunas preencher no arquivo de resultados.

Estado inicial: ambiente com os templates padrão; um processo do template 1
criado pelo proponente sem template de coleta e percorrido pela API pública
até a definição das amostras concluída, com a equipe da Etapa 2 completa e o
plano estatístico enviado.

Passos e o que Beatriz vê:

1. Abre o painel da homologação e vê, no ponto da definição das amostras, a
   pendência `collection_template_missing`.
2. Tenta aprovar e é recusada com `structure_pending`.
3. Cria um template no catálogo e o vincula ao processo; a resposta traz o
   template, sem anterior.
4. O painel não traz mais a pendência, e a aprovação passa: a Etapa 3 abre.
5. Tenta trocar o template e é recusada com `stage_3_started`.
6. O proponente vê o vínculo na linha do tempo do processo.

Os desvios (cada cargo sem permissão, template inexistente, processo
arquivado, concorrência) ficam nos testes focados de
`tests/api/routers/test_process_collection_template.py`,
`test_structure_approval_pending.py` e
`test_collection_template_concurrency.py`.
"""

from http import HTTPStatus

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.sample_factory import VALID_CAS, substance_payload
from tests.integration.journeys.sample_steps import (
    ORIGIN,
    approve_structure,
    complete_study_team,
    ok,
    open_sample_definition,
    register_substance,
    study_team,
)


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _sample_definition_pending(client, process_id):
    panel = ok(client.get(f'/processes/{process_id}/structure-approval'))
    point = next(
        p for p in panel['points'] if p['activity_key'] == 'sample_definition'
    )
    return [item['code'] for item in point['pending']]


def _link(client, process_id, template_id):
    return client.put(
        f'/processes/{process_id}/collection-template',
        json={'collection_template_id': template_id},
        headers=ORIGIN,
    )


def _new_template(client, name):
    return ok(
        client.post(
            '/collection-templates',
            json={'name': name, 'min_experiments': 2, 'min_replicates': 3},
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )


@pytest.mark.asyncio
async def test_bracvam_links_collection_template_before_stage_3(
    journey_client, session, bracvam_user
):
    client = journey_client
    team = await study_team(session, lab_count=1)
    process_id = open_sample_definition(client, team, bracvam_user, link=False)
    authenticate(client, team.selector)
    register_substance(
        client, process_id, substance_payload(cas_number=VALID_CAS[0])
    )
    ok(client.post(f'/processes/{process_id}/samples/complete'))
    complete_study_team(client, team, process_id, bracvam_user)
    authenticate(client, bracvam_user)

    # 1. Beatriz vê a pendência do template no ponto das amostras.
    assert _sample_definition_pending(client, process_id) == [
        'collection_template_missing'
    ]

    # 2. A aprovação é recusada.
    refused = client.post(
        f'/processes/{process_id}/structure-approval/decision',
        json={'outcome': 'APPROVED', 'justification': 'Tudo conferido.'},
        headers=ORIGIN,
    )
    assert refused.status_code == HTTPStatus.CONFLICT
    assert refused.json()['detail']['code'] == 'structure_pending'

    # 3. Ela cria o template e o vincula.
    template = _new_template(client, 'Ensaio de irritação ocular')
    linked = ok(_link(client, process_id, template['id']))
    assert linked['collection_template'] == {
        'id': template['id'],
        'name': 'Ensaio de irritação ocular',
    }
    assert linked['previous_collection_template'] is None

    # 4. A pendência some e a homologação é aprovada.
    assert _sample_definition_pending(client, process_id) == []
    approved = approve_structure(client, process_id, bracvam_user)
    assert approved['outcome'] == 'APPROVED'

    # 5. Com a Etapa 3 aberta, a troca é recusada.
    other = _new_template(client, 'Outro ensaio')
    late = _link(client, process_id, other['id'])
    assert late.status_code == HTTPStatus.CONFLICT
    assert late.json()['detail']['code'] == 'stage_3_started'

    # 6. O proponente vê o vínculo na linha do tempo.
    authenticate(client, team.proponent)
    events = ok(
        client.get(
            f'/processes/{process_id}/timeline', params={'per_page': 100}
        )
    )['data']
    [event] = [
        e for e in events if e['event_type'] == 'COLLECTION_TEMPLATE_LINKED'
    ]
    assert event['context_data']['collection_template_id'] == template['id']
