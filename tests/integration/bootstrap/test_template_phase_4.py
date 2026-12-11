"""Etapa 4 nos templates: avaliação do Comitê ad hoc (Spec 056, FR-001).

A fase `phase_4_evaluation_conclusion` é igual nos cinco templates e traz a
atividade `adhoc_evaluation`, que depende do envio dos resultados.
"""

import pytest
from sqlalchemy import select

from pivma.bootstrap_process_templates import (
    bootstrap_all_templates,
    load_yaml_template,
)
from pivma.core.access_matrix import ACTIVITY_CARGOS, current_access_matrix
from pivma.core.database.models import (
    ActivityInstance,
    ActivityRun,
    ProcessTemplate,
    ProcessTemplateVersion,
)
from pivma.core.process_engine import (
    instantiate_process,
    validate_execution_scopes,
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
    [evaluation] = _phase_4('pre_validated_method')['activities']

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


@pytest.mark.asyncio
async def test_new_process_starts_with_adhoc_evaluation_blocked(session):
    await bootstrap_all_templates(session)
    creator = UserFactory()
    session.add(creator)
    await session.commit()
    version = await session.scalar(
        select(ProcessTemplateVersion)
        .join(
            ProcessTemplate,
            ProcessTemplate.id == ProcessTemplateVersion.template_id,
        )
        .where(ProcessTemplate.key == 'pre_validated_method')
        .order_by(ProcessTemplateVersion.version_number.desc())
        .limit(1)
    )
    process = await instantiate_process(
        session, version, 'Processo', creator.id
    )

    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process.id,
            ActivityInstance.key == 'adhoc_evaluation',
        )
    )
    assert act.status == 'BLOCKED'
    # Sem execução, também não há tarefa.
    run = await session.scalar(
        select(ActivityRun.id).where(
            ActivityRun.activity_instance_id == act.id
        )
    )
    assert run is None
