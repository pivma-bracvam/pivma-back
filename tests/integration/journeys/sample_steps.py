"""Passos comuns às jornadas de amostras (Specs 031, 040 e 042).

Leva um processo do template 1 da submissão até a definição das amostras
aberta para o Grupo de Seleção, pela API pública, como a jornada da Spec 031.
Depois completa a equipe, envia o plano estatístico e aprova a homologação,
que abre a Etapa 3.
"""

from http import HTTPStatus
from types import SimpleNamespace

from pivma.bootstrap_process_templates import bootstrap_all_templates
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.collection_template_factory import (
    ensure_catalog_permission,
)
from tests.factories.sample_factory import lab_user, new_laboratory
from tests.factories.submission_factory import submission_values
from tests.factories.user_factory import UserFactory

ORIGIN = {'Origin': 'https://testserver'}
PDF = b'%PDF-1.4 ficha'


def ok(response, status=HTTPStatus.OK):
    assert response.status_code == status, response.text
    return response.json()


async def _user(session):
    user = UserFactory()
    session.add(user)
    await session.commit()
    return user


async def study_team(session, *, lab_count: int) -> SimpleNamespace:
    """Templates carregados e as pessoas dos oito cargos da Etapa 2.

    O líder do primeiro laboratório é uma pessoa à parte: cada pessoa ocupa
    um cargo no processo (Spec 052).
    """
    await bootstrap_all_templates(session)
    await ensure_catalog_permission(session)
    laboratories = [await new_laboratory(session) for _ in range(lab_count)]
    return SimpleNamespace(
        proponent=await _user(session),
        manager=await _user(session),
        selector=await _user(session),
        sponsor=await _user(session),
        statistician=await _user(session),
        collaborator=await _user(session),
        adhoc=await _user(session),
        laboratories=laboratories,
        lab_users=[await lab_user(session, lab) for lab in laboratories],
        lead_user=await lab_user(session, laboratories[0]),
    )


def designate(client, process_id, user, role_key, laboratory=None) -> dict:
    return ok(
        client.post(
            f'/processes/{process_id}/participants',
            json={
                'user_id': str(user.id),
                'role_key': role_key,
                'laboratory_id': str(laboratory.id) if laboratory else None,
            },
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )


def open_sample_definition(
    client, team, bracvam_user, collection_template_id=None, *, link=True
) -> str:
    """Submissão, triagem aprovada e designações pelo BraCVAM: amostras em
    andamento.

    Com `collection_template_id`, o proponente vincula o template de coleta
    ao criar o processo (Spec 041). Sem ele e com `link`, o BraCVAM cria um
    template no catálogo e o vincula ao processo, como a homologação exige
    (Spec 055).
    """
    authenticate(client, team.proponent)
    body = {
        'template_key': 'pre_validated_method',
        'title': 'Estudo cego de irritação ocular',
    }
    if collection_template_id is not None:
        body['collection_template_id'] = collection_template_id
    process_id = ok(
        client.post('/processes', json=body, headers=ORIGIN),
        HTTPStatus.CREATED,
    )['id']
    ok(
        client.post(
            f'/processes/{process_id}/activities/proposal_submission/form',
            json={'values': submission_values('Ensaio RhCE')},
            headers=ORIGIN,
        )
    )
    authenticate(client, bracvam_user)
    ok(
        client.post(
            f'/processes/{process_id}/triage/decision',
            json={'outcome': 'APPROVED', 'justification': 'Aderente.'},
            headers=ORIGIN,
        )
    )
    if collection_template_id is None and link:
        link_new_collection_template(client, process_id)
    designate(client, process_id, team.manager, 'group_manager')
    designate(client, process_id, team.selector, 'sample_selection_group')
    for laboratory, user in zip(
        team.laboratories, team.lab_users, strict=True
    ):
        designate(
            client, process_id, user, 'participating_laboratory', laboratory
        )
    return process_id


def link_new_collection_template(
    client, process_id, columns=(), *, min_replicates: int = 1
) -> dict:
    """O usuário logado (BraCVAM) cria um template e o vincula (Spec 055)."""
    template = ok(
        client.post(
            '/collection-templates',
            json={
                'name': 'Ensaio de irritação ocular',
                'min_experiments': 1,
                'min_replicates': min_replicates,
            },
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )
    for column in columns:
        ok(
            client.post(
                f'/collection-templates/{template["id"]}/columns',
                json=column,
                headers=ORIGIN,
            ),
            HTTPStatus.CREATED,
        )
    ok(
        client.put(
            f'/processes/{process_id}/collection-template',
            json={'collection_template_id': template['id']},
            headers=ORIGIN,
        )
    )
    return template


def send_statistical_plan(client, process_id, statistician) -> None:
    """O Estatístico anexa o plano e envia o formulário (Spec 042, US4)."""
    authenticate(client, statistician)
    form = f'/processes/{process_id}/activities/statistical_plan/form'
    ok(
        client.post(
            f'{form}/fields/plan_file/attachment',
            files={'file': ('plano.pdf', PDF, 'application/pdf')},
            headers=ORIGIN,
        )
    )
    ok(client.post(form, json={'values': {}}, headers=ORIGIN))


def complete_study_team(client, team, process_id, bracvam_user) -> None:
    """Designa os cargos que faltam depois de `open_sample_definition`.

    O BraCVAM designa todos os cargos; o Estatístico envia o plano.
    """
    authenticate(client, bracvam_user)
    designate(client, process_id, team.sponsor, 'sponsor')
    designate(client, process_id, team.statistician, 'statistician')
    designate(client, process_id, team.collaborator, 'collaborator')
    designate(client, process_id, team.adhoc, 'adhoc_evaluator')
    designate(
        client,
        process_id,
        team.lead_user,
        'lead_laboratory',
        team.laboratories[0],
    )
    send_statistical_plan(client, process_id, team.statistician)


def approve_structure(client, process_id, bracvam_user) -> dict:
    """O BraCVAM aprova a homologação da estrutura (Spec 042)."""
    authenticate(client, bracvam_user)
    return ok(
        client.post(
            f'/processes/{process_id}/structure-approval/decision',
            json={
                'outcome': 'APPROVED',
                'justification': 'Equipe e amostras conferidas.',
            },
            headers=ORIGIN,
        )
    )


def register_substance(client, process_id, payload) -> dict:
    """O Grupo de Seleção cadastra a substância e anexa a SDS."""
    samples = f'/processes/{process_id}/samples'
    substance = ok(
        client.post(samples, json=payload, headers=ORIGIN),
        HTTPStatus.CREATED,
    )
    ok(
        client.put(
            f'{samples}/{substance["id"]}/sds',
            files={'file': ('sds.pdf', PDF, 'application/pdf')},
            headers=ORIGIN,
        )
    )
    return substance


def my_tasks(client, process_id) -> dict:
    """Tarefas visíveis ao usuário, por atividade: a última de cada uma."""
    params = {'process_id': process_id, 'per_page': 100}
    data = ok(client.get('/tasks', params=params))['data']
    return {task['activity_key']: task for task in data}
