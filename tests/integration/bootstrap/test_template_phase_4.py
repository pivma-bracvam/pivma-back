"""Etapa 4 nos templates (Spec 056, FR-001; Spec 057, FR-001 e FR-002).

A fase `phase_4_evaluation_conclusion` é igual nos cinco templates e traz a
avaliação do Comitê ad hoc, a consolidação técnica e a deliberação final.
"""

from copy import deepcopy

import pytest
from sqlalchemy import select

from pivma.core.access.access_matrix import (
    ACTIVITY_CARGOS,
    current_access_matrix,
)
from pivma.core.bootstrap.templates import (
    bootstrap_all_templates,
    load_yaml_template,
    sync_template_from_dict,
)
from pivma.core.services.processes.processes import instantiate_process
from pivma.core.workflow.definition import validate_execution_scopes
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    ProcessTemplate,
    ProcessTemplateVersion,
    Task,
)
from tests.factories.user_factory import UserFactory
from tests.integration.bootstrap.test_template_phase_3 import (
    TEMPLATE_FILES,
    TEMPLATES_DIR,
)

PHASE_4 = 'phase_4_evaluation_conclusion'


def _phase_4(template_key):
    data = load_yaml_template(TEMPLATES_DIR / TEMPLATE_FILES[template_key])
    return next(p for p in data['phases'] if p['key'] == PHASE_4)


def test_all_templates_share_the_same_phase_4():
    reference = _phase_4('pre_validated_method')
    assert reference['name'] == 'Avaliação e Conclusão'
    assert reference['order_index'] == 4  # noqa: PLR2004
    for key in TEMPLATE_FILES:
        assert _phase_4(key) == reference, key


def test_phase_4_declares_adhoc_evaluation():
    # Spec 057: a fase ganhou a consolidação e a deliberação.
    evaluation = _phase_4('pre_validated_method')['activities'][0]

    assert evaluation['key'] == 'adhoc_evaluation'
    assert evaluation['name'] == 'Avaliação Independente do Comitê ad hoc'
    assert evaluation['activity_type'] == 'adhoc_evaluation'
    assert evaluation['assigned_role'] == 'adhoc_evaluator'
    # Escopo de processo: uma execução para todo o comitê.
    assert evaluation.get('execution_scope', 'process') == 'process'
    for absent in ('form_template_key', 'sla_hours', 'custody'):
        assert absent not in evaluation, absent
    assert evaluation['dependencies'] == [
        {
            'required_activity_key': 'results_upload',
            'required_status': 'COMPLETED',
            'condition_type': 'ACTIVITY_COMPLETED',
        }
    ]


def _completed(activity_key):
    return {
        'required_activity_key': activity_key,
        'required_status': 'COMPLETED',
        'condition_type': 'ACTIVITY_COMPLETED',
    }


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_phase_4_declares_consolidation_and_deliberation(template_key):
    _evaluation, *conclusion = _phase_4(template_key)['activities']

    # Sem `execution_scope`: uma execução para o processo inteiro.
    assert conclusion == [
        {
            'key': 'technical_consolidation',
            'name': 'Consolidação Técnica',
            'order_index': 2,
            'assigned_role': 'group_manager',
            'activity_type': 'technical_consolidation',
            'dependencies': [_completed('adhoc_evaluation')],
        },
        {
            'key': 'final_deliberation',
            'name': 'Deliberação Final',
            'order_index': 3,
            'assigned_role': 'bracvam',
            'activity_type': 'final_deliberation',
            'dependencies': [
                _completed('technical_consolidation'),
                _completed('sample_disposal'),
            ],
        },
    ]


@pytest.mark.parametrize(
    ('activity_key', 'edit', 'view'),
    [
        (
            'technical_consolidation',
            {'group_manager'},
            {'admin', 'bracvam', 'study_manager', 'group_manager'},
        ),
        (
            'final_deliberation',
            {'bracvam', 'group_manager'},
            {'admin', 'bracvam', 'study_manager', 'group_manager'},
        ),
    ],
)
def test_access_matrix_grants_conclusion(activity_key, edit, view):
    """Spec 057, FR-002: os demais cargos só acompanham."""
    matrix = current_access_matrix()

    assert matrix.roles(activity_key, 'edit') == edit
    assert matrix.roles(activity_key, 'view') == view
    assert matrix.roles(activity_key, 'track') == set(ACTIVITY_CARGOS)


def test_access_matrix_grants_adhoc_evaluation():
    """FR-002: só o comitê edita; a gestão lê; todos acompanham."""
    matrix = current_access_matrix()

    assert matrix.roles('adhoc_evaluation', 'edit') == {'adhoc_evaluator'}
    assert matrix.roles('adhoc_evaluation', 'view') == {
        'admin',
        'bracvam',
        'group_manager',
        'study_manager',
        'adhoc_evaluator',
    }
    assert matrix.roles('adhoc_evaluation', 'track') == set(ACTIVITY_CARGOS)
    for cargo in ('sponsor', 'statistician', 'proponent'):
        assert cargo not in matrix.roles('adhoc_evaluation', 'view'), cargo


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_phase_4_passes_execution_scope_validation(template_key):
    data = load_yaml_template(TEMPLATES_DIR / TEMPLATE_FILES[template_key])
    validate_execution_scopes(data)


async def _new_process(session, version_number=None):
    """Processo do template 1 na versão pedida ou na mais recente."""
    creator = UserFactory()
    session.add(creator)
    await session.commit()
    stmt = (
        select(ProcessTemplateVersion)
        .join(
            ProcessTemplate,
            ProcessTemplate.id == ProcessTemplateVersion.template_id,
        )
        .where(ProcessTemplate.key == 'pre_validated_method')
        .order_by(ProcessTemplateVersion.version_number.desc())
        .limit(1)
    )
    if version_number is not None:
        stmt = stmt.where(
            ProcessTemplateVersion.version_number == version_number
        )
    version = await session.scalar(stmt)
    result = await instantiate_process(
        session, version, 'Processo', creator.id
    )
    await session.commit()
    return result


async def _activity(session, process, key):
    return await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process.id,
            ActivityInstance.key == key,
        )
    )


@pytest.mark.parametrize(
    'activity_key',
    ['adhoc_evaluation', 'technical_consolidation', 'final_deliberation'],
)
@pytest.mark.asyncio
async def test_new_process_starts_with_phase_4_blocked(session, activity_key):
    await bootstrap_all_templates(session)
    process = await _new_process(session)

    act = await _activity(session, process, activity_key)

    assert act.status == 'BLOCKED'
    runs = await session.scalars(
        select(ActivityRun.id).where(
            ActivityRun.activity_instance_id == act.id
        )
    )
    tasks = await session.scalars(
        select(Task.id)
        .join(ActivityRun)
        .where(ActivityRun.activity_instance_id == act.id)
    )
    assert runs.all() == []
    assert tasks.all() == []


@pytest.mark.asyncio
async def test_process_of_the_previous_version_keeps_its_activities(session):
    """Spec 057: o processo fica na versão do template em que nasceu."""
    previous = deepcopy(
        load_yaml_template(
            TEMPLATES_DIR / TEMPLATE_FILES['pre_validated_method']
        )
    )
    number = previous['process_template']['version'] - 1
    previous['process_template']['version'] = number
    phase = next(p for p in previous['phases'] if p['key'] == PHASE_4)
    phase['activities'] = phase['activities'][:1]
    await sync_template_from_dict(session, previous)
    process = await _new_process(session, number)

    await bootstrap_all_templates(session)

    assert await _activity(session, process, 'adhoc_evaluation') is not None
    for key in ('technical_consolidation', 'final_deliberation'):
        assert await _activity(session, process, key) is None, key
