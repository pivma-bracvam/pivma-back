# ruff: noqa: PLR2004

"""Spec 017 - roteiro de duas fases e atividade sem formulário.

Cobre a User Story 1 (roteiro completo declarado, incluindo a Fase 2 que
ainda não começou) e a User Story 2 (atividade classificada como algo além
de formulário avança sem gerar ``FormInstance``) usando o método oficial
``validated_method_dossier`` (Spec 011).

A Fase 2 era, até a Spec 017/018 (v3), uma prévia ``placeholder`` sem regra
de negócio real — documentada como estando ali só para provar que o motor
suporta um ``activity_type`` além de ``form``. A Spec 028 (v4) substitui essa
prévia pelo conteúdo real da Etapa 2 (8 atividades ``role_assignment``);
estes testes foram atualizados para a v4 sem perder a cobertura original do
mecanismo genérico de avanço (Spec 017 FR-005).
"""

from http import HTTPStatus

import pytest
from sqlalchemy import select

from pivma.core.bootstrap.templates import bootstrap_all_templates
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    FormInstance,
)
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.submission_factory import submission_values
from tests.factories.user_factory import UserFactory

TRUSTED_ORIGIN = {'Origin': 'https://testserver'}


@pytest.mark.asyncio
async def test_template_detail_declares_both_phases_with_activity_type(
    client, session
):
    await bootstrap_all_templates(session)
    user = UserFactory()
    session.add(user)
    await session.commit()
    authenticate(client, user)

    resp = client.get('/processes/templates/validated_method_dossier')
    assert resp.status_code == HTTPStatus.OK
    definition = resp.json()['definition']

    phases_by_key = {p['key']: p for p in definition['phases']}
    assert set(phases_by_key) == {
        'phase_1_submission_triage',
        'phase_2_role_assignment',
        'phase_3_validation_execution',
        'phase_4_evaluation_conclusion',  # Spec 056
    }

    phase_1_activities = {
        a['key']: a['activity_type']
        for a in phases_by_key['phase_1_submission_triage']['activities']
    }
    assert phase_1_activities == {
        'proposal_submission': 'submission',
        'triage_evaluation': 'triage',
        'submission_return_review': 'return_review',
    }

    phase_2_activities = {
        a['key']: a['activity_type']
        for a in phases_by_key['phase_2_role_assignment']['activities']
    }
    assert phase_2_activities == {
        'assign_sponsor': 'role_assignment',
        'assign_group_manager': 'role_assignment',
        'assign_sample_selection_group': 'role_assignment',
        'assign_lead_laboratory': 'role_assignment',
        'assign_participating_laboratory': 'role_assignment',
        'assign_statistician': 'role_assignment',
        'assign_collaborator': 'role_assignment',
        'assign_adhoc_evaluator': 'role_assignment',
        'sample_definition': 'sample_definition',
        'statistical_plan': 'form',
        'structure_approval': 'structure_approval',
    }

    phase_3_activities = {
        a['key']: a['activity_type']
        for a in phases_by_key['phase_3_validation_execution']['activities']
    }
    # O fechamento da bancada (Spec 055) acrescenta resultados e descarte.
    assert phase_3_activities == {
        'sample_receipt': 'sample_receipt',
        'sample_receipt_resolution': 'sample_receipt_resolution',
        'results_upload': 'results_upload',
        'sample_disposal': 'sample_disposal',
    }


@pytest.mark.asyncio
async def test_template_detail_defaults_activity_type_for_legacy_templates(
    client, session
):
    """Métodos anteriores à Spec 017 não declaram `activity_type` no YAML.

    `GET /processes/templates/{key}` deve preencher o padrão `form` na
    leitura (FR-006), em vez de omitir o campo — do contrário, um cliente
    que exige `activity_type` em toda atividade (como o guia de frontend
    orienta) quebra para os 4 métodos que não foram tocados por esta spec.
    """
    await bootstrap_all_templates(session)
    user = UserFactory()
    session.add(user)
    await session.commit()
    authenticate(client, user)

    for template_key in (
        'pre_validated_method',
        'scope_extension',
        'me_too_validation',
    ):
        resp = client.get(f'/processes/templates/{template_key}')
        assert resp.status_code == HTTPStatus.OK
        for phase in resp.json()['definition']['phases']:
            for activity in phase['activities']:
                # A revisão do retorno (Spec 030), as atribuições de cargo
                # (Spec 028), a atividade de amostras (Spec 031), a
                # homologação (Spec 042), as do recebimento (Spec 040) e as do
                # fechamento da bancada (Spec 055) e a avaliação ad hoc
                # (Spec 056) declaram `activity_type`; as demais recebem o
                # padrão `form`.
                if activity['key'] == 'submission_return_review':
                    expected = 'return_review'
                elif activity['key'] == 'proposal_submission':
                    expected = 'submission'  # Spec 059
                elif activity['key'] == 'triage_evaluation':
                    expected = 'triage'  # Spec 059
                elif activity['key'].startswith('assign_'):
                    expected = 'role_assignment'
                elif activity['key'] in {
                    'sample_definition',
                    'structure_approval',
                    'sample_receipt',
                    'sample_receipt_resolution',
                    'results_upload',
                    'sample_disposal',
                    'adhoc_evaluation',
                    'technical_consolidation',  # Spec 057
                    'final_deliberation',
                }:
                    expected = activity['key']
                else:
                    expected = 'form'
                assert activity['activity_type'] == expected


@pytest.mark.asyncio
async def test_role_assignment_activities_unlock_on_triage_approval(
    client, session, bracvam_user
):
    await bootstrap_all_templates(session)
    proponente = UserFactory()
    triador = bracvam_user
    session.add(proponente)
    await session.commit()

    # 1. Proponente cria e envia a submissão
    authenticate(client, proponente)
    resp = client.post(
        '/processes',
        json={
            'template_key': 'validated_method_dossier',
            'title': 'Dossiê com Fase 2 de atribuição de cargo',
        },
        headers=TRUSTED_ORIGIN,
    )
    assert resp.status_code == HTTPStatus.CREATED
    process_id = resp.json()['id']
    # A Spec 059 publicou a versão 14 do template 4 (tipos da fase 1).
    assert resp.json()['template']['version'] == 14

    client.post(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json={
            'values': {
                **submission_values(),
                'method_title': 'Método com roteiro de duas fases',
                'method_description': (
                    'Conceito descrito com nomenclatura atual e '
                    'detalhamento suficiente para avaliação.'
                ),
            }
        },
        headers=TRUSTED_ORIGIN,
    )

    # 2. A Fase 2 ainda não existe como tarefa (dependência não satisfeita).
    tasks_before = client.get(
        '/tasks', params={'process_id': process_id}
    ).json()['data']
    assert not [
        t for t in tasks_before if t['title'] == 'Definir o Patrocinador'
    ]

    # 3. Triador aprova a triagem
    authenticate(client, triador)
    approve_resp = client.post(
        f'/processes/{process_id}/triage/decision',
        json={'outcome': 'APPROVED', 'justification': 'Aprovado.'},
        headers={'Origin': 'https://testserver'},
    )
    assert approve_resp.status_code == HTTPStatus.OK
    assert approve_resp.json()['process_status'] == 'OPEN'

    # 4. As oito atribuições dependem só da triagem (Spec 050) e aparecem
    #    prontas, sem exigir formulário. O teste confere as duas que só o
    #    BraCVAM executa.
    tasks_after = client.get(
        '/tasks', params={'process_id': process_id}
    ).json()['data']
    ready_titles = {
        t['title']
        for t in tasks_after
        if t['title']
        in {'Definir o Patrocinador', 'Definir os integrantes do Grupo Gestor'}
    }
    assert ready_titles == {
        'Definir o Patrocinador',
        'Definir os integrantes do Grupo Gestor',
    }
    for t in tasks_after:
        if t['title'] == 'Definir o Patrocinador':
            assert t['status'] == 'READY'
            assert t['assigned_role'] == 'bracvam'

    # 5. Confirmação direta no banco: atividade ativada com o tipo declarado
    #    e nenhum FormInstance criado para ela (Spec 017 FR-005).
    act_stmt = select(ActivityInstance).where(
        ActivityInstance.process_instance_id == process_id,
        ActivityInstance.key == 'assign_sponsor',
    )
    sponsor_act = (await session.execute(act_stmt)).scalar_one()
    assert sponsor_act.activity_type == 'role_assignment'
    assert sponsor_act.status == 'IN_PROGRESS'

    form_stmt = (
        select(FormInstance)
        .join(ActivityRun, FormInstance.activity_run_id == ActivityRun.id)
        .where(ActivityRun.activity_instance_id == sponsor_act.id)
    )
    orphan_forms = (await session.execute(form_stmt)).scalars().all()
    assert orphan_forms == []
