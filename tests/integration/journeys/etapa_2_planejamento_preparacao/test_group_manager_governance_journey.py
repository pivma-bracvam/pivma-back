"""Jornada da composição da Fase 2 com o Grupo Gestor (Spec 050).

Personas:

- Helena, do BraCVAM. Aprova a triagem, designa o Grupo Gestor e o
  Patrocinador e prepara as amostras com o Grupo de Seleção.
- Marcos, do Grupo Gestor. Designa os outros seis cargos, acompanha todos
  os participantes e homologa a estrutura do estudo.
- Estela, a estatística. Envia o plano estatístico.
- Thiago, analista do laboratório participante. Só começa o recebimento
  depois da homologação.
- A líder, do mesmo laboratório, designada como Laboratório Líder.

Estado inicial: deploy novo com perfis, permissões, templates e
administrador canônicos. Os atores se cadastram pela API; o administrador
concede o perfil BraCVAM a Helena e cadastra o laboratório e os vínculos de
Thiago e da líder. Cada troca de ator usa logout/login públicos.

Passos:

1. O proponente envia a proposta e Helena aprova a triagem: as oito
   designações aparecem abertas para Helena ao mesmo tempo (US1).
2. Helena designa a Estatística antes do Grupo Gestor, e o plano
   estatístico abre para Estela (US1).
3. Helena designa Marcos no Grupo Gestor e Patricia no Patrocinador.
4. Marcos designa Grupo de Seleção, laboratórios, Colaboradora e
   avaliadora ad hoc. Não consegue designar o Patrocinador (US2).
5. Marcos lista os participantes e vê todos, inclusive a Patrocinadora
   que Helena designou (US2).
6. Estela envia o plano. Helena cadastra a substância com SDS, baixa a
   SDS e conclui a definição das amostras (US3).
7. Marcos aprova a homologação e o recebimento abre para Thiago (US2).

Os desvios de cada passo ficam em
`tests/api/routers/test_group_manager_governance.py` e
`tests/api/routers/test_samples_access.py`.
"""

from http import HTTPStatus
from types import SimpleNamespace

import pytest

from pivma.core.bootstrap.system import BRACVAM_PROFILE_ID
from tests.factories.sample_factory import VALID_CAS, substance_payload
from tests.factories.submission_factory import submission_values
from tests.integration.journeys.conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    sign_up,
)
from tests.integration.journeys.sample_steps import (
    ORIGIN,
    PDF,
    designate,
    link_new_collection_template,
    ok,
    register_substance,
)

ROLE_ASSIGNMENTS = {
    'assign_sponsor',
    'assign_group_manager',
    'assign_sample_selection_group',
    'assign_lead_laboratory',
    'assign_participating_laboratory',
    'assign_statistician',
    'assign_collaborator',
    'assign_adhoc_evaluator',
}
SECRET_NAME = 'Substância secreta'


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _entrar(client, user):
    if client.cookies.get('access_token'):
        log_out(client)
    log_in(client, user.username)


def _administrador(client):
    if client.cookies.get('access_token'):
        log_out(client)
    log_in(client, ADMIN_EMAIL, ADMIN_PASSWORD)


def _tarefas(client, process_id):
    data = ok(
        client.get(
            '/tasks', params={'process_id': process_id, 'per_page': 100}
        )
    )['data']
    return {task['activity_key']: task for task in data}


def _laboratorio_de(client, *users):
    """O administrador cadastra o laboratório e o vínculo de cada pessoa."""
    _administrador(client)
    institution = ok(
        client.post('/institutional/institutions', json={'name': 'Lab A'}),
        HTTPStatus.CREATED,
    )
    laboratory = SimpleNamespace(
        **ok(
            client.post(
                '/institutional/laboratories',
                json={'name': 'Lab A', 'institution_id': institution['id']},
            ),
            HTTPStatus.CREATED,
        )
    )
    for user in users:
        ok(
            client.post(
                f'/institutional/users/{user.id}/affiliations',
                json={
                    'institution_id': institution['id'],
                    'laboratory_id': laboratory.id,
                },
            ),
            HTTPStatus.CREATED,
        )
    return laboratory


@pytest.mark.asyncio
async def test_grupo_gestor_compoe_a_equipe_e_homologa_a_estrutura(  # noqa: PLR0914, PLR0915
    journey_client, session, monkeypatch
):
    client = journey_client
    await bootstrap_fresh_deploy(session, monkeypatch)
    team = SimpleNamespace(**{
        role: SimpleNamespace(**sign_up(client, name))
        for role, name in (
            ('proponent', 'proponente'),
            ('helena', 'helena'),
            ('marcos', 'marcos'),
            ('patricia', 'patricia'),
            ('ricardo', 'ricardo'),
            ('estela', 'estela'),
            ('colaboradora', 'colaboradora'),
            ('avaliadora', 'avaliadora'),
            ('thiago', 'thiago'),
            ('lider', 'lider'),
        )
    })
    _administrador(client)
    granted = client.post(
        f'/rbac/users/{team.helena.id}/profiles/{BRACVAM_PROFILE_ID}'
    )
    assert granted.status_code == HTTPStatus.CREATED, granted.text
    laboratory = _laboratorio_de(client, team.thiago, team.lider)

    # 1. O proponente envia a proposta e Helena aprova a triagem: as oito
    #    designações abrem juntas.
    _entrar(client, team.proponent)
    process_id = ok(
        client.post(
            '/processes',
            json={
                'template_key': 'pre_validated_method',
                'title': 'Estudo cego de irritação ocular',
            },
        ),
        HTTPStatus.CREATED,
    )['id']
    ok(
        client.post(
            f'/processes/{process_id}/activities/proposal_submission/form',
            json={'values': submission_values('Ensaio RhCE')},
        )
    )
    _entrar(client, team.helena)
    ok(
        client.post(
            f'/processes/{process_id}/triage/decision',
            json={'outcome': 'APPROVED', 'justification': 'Aderente.'},
        )
    )
    # A homologação exige o template de coleta vinculado (Spec 055).
    link_new_collection_template(client, process_id)
    tasks = _tarefas(client, process_id)
    assert ROLE_ASSIGNMENTS <= tasks.keys()
    assert {tasks[key]['status'] for key in ROLE_ASSIGNMENTS} == {'READY'}

    # 2. Helena designa a Estatística antes do Grupo Gestor; o plano abre
    #    para Estela.
    designate(client, process_id, team.estela, 'statistician')
    assert _tarefas(client, process_id)['assign_group_manager']['status'] == (
        'READY'
    )
    _entrar(client, team.estela)
    assert _tarefas(client, process_id)['statistical_plan']['status'] == (
        'READY'
    )

    # 3. Helena designa Marcos no Grupo Gestor e Patricia no Patrocinador.
    _entrar(client, team.helena)
    designate(client, process_id, team.marcos, 'group_manager')
    designate(client, process_id, team.patricia, 'sponsor')

    # 4. Marcos designa os cargos que lhe cabem; o Patrocinador não.
    _entrar(client, team.marcos)
    for user, role in (
        (team.ricardo, 'sample_selection_group'),
        (team.colaboradora, 'collaborator'),
        (team.avaliadora, 'adhoc_evaluator'),
    ):
        designate(client, process_id, user, role)
    # Um cargo por pessoa no processo (Spec 052): Thiago representa o
    # laboratório como participante, e outra pessoa dele é a líder.
    for user, role in (
        (team.thiago, 'participating_laboratory'),
        (team.lider, 'lead_laboratory'),
    ):
        designate(client, process_id, user, role, laboratory)
    refused = client.post(
        f'/processes/{process_id}/participants',
        json={'user_id': str(team.ricardo.id), 'role_key': 'sponsor'},
        headers=ORIGIN,
    )
    assert refused.status_code == HTTPStatus.FORBIDDEN

    # 5. Marcos vê todos os participantes, inclusive a Patrocinadora.
    participants = ok(
        client.get(
            f'/processes/{process_id}/participants', params={'per_page': 100}
        )
    )['data']
    assert {p['user']['id'] for p in participants} >= {
        team.patricia.id,
        team.estela.id,
        team.marcos.id,
    }

    # 6. Estela envia o plano. Helena prepara as amostras: cadastra a
    #    substância com SDS, baixa a SDS e conclui.
    _entrar(client, team.estela)
    form = f'/processes/{process_id}/activities/statistical_plan/form'
    ok(
        client.post(
            f'{form}/fields/plan_file/attachment',
            files={'file': ('plano.pdf', PDF, 'application/pdf')},
            headers=ORIGIN,
        )
    )
    ok(client.post(form, json={'values': {}}, headers=ORIGIN))
    _entrar(client, team.helena)
    assert _tarefas(client, process_id)['sample_definition']['status'] == (
        'READY'
    )
    substance = register_substance(
        client,
        process_id,
        substance_payload(chemical_name=SECRET_NAME, cas_number=VALID_CAS[0]),
    )
    samples = ok(client.get(f'/processes/{process_id}/samples'))
    assert [s['chemical_name'] for s in samples['substances']] == [SECRET_NAME]
    sds = client.get(f'/processes/{process_id}/samples/{substance["id"]}/sds')
    assert sds.status_code == HTTPStatus.OK
    ok(
        client.post(
            f'/processes/{process_id}/samples/complete', headers=ORIGIN
        )
    )

    # 7. Marcos aprova a homologação e o recebimento abre para Thiago.
    _entrar(client, team.marcos)
    assert _tarefas(client, process_id)['structure_approval']['status'] == (
        'READY'
    )
    approved = ok(
        client.post(
            f'/processes/{process_id}/structure-approval/decision',
            json={
                'outcome': 'APPROVED',
                'justification': 'Equipe e amostras conferidas.',
            },
            headers=ORIGIN,
        )
    )
    assert approved['outcome'] == 'APPROVED'
    _entrar(client, team.thiago)
    assert _tarefas(client, process_id)['sample_receipt']['status'] == 'READY'
