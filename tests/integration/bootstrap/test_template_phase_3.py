"""Etapa 3 nos templates: recebimento, resolução e fechamento da bancada.

Specs 040 (FR-017) e 055 (FR-001, FR-002).
"""

from pathlib import Path

import pytest
from sqlalchemy import select

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.bootstrap.templates import (
    bootstrap_all_templates,
    load_yaml_template,
)
from pivma.core.services.processes.processes import instantiate_process
from pivma.core.workflow.definition import validate_execution_scopes
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    ProcessTemplate,
    ProcessTemplateVersion,
)
from tests.factories.user_factory import UserFactory

TEMPLATES_DIR = (
    Path(__file__).parents[3] / 'src/pivma/core/bootstrap/data/templates'
)
TEMPLATE_FILES = {
    'pre_validated_method': '01_pre_validated_method.yaml',
    'scope_extension': '02_scope_extension.yaml',
    'me_too_validation': '03_me_too_validation.yaml',
    'validated_method_dossier': '04_validated_method_dossier.yaml',
    'test_short_form': '05_test_short_form.yaml',
}
PHASE_3 = 'phase_3_validation_execution'


def _phase_3(template_key):
    data = load_yaml_template(TEMPLATES_DIR / TEMPLATE_FILES[template_key])
    return next(p for p in data['phases'] if p['key'] == PHASE_3)


def test_all_templates_share_the_same_phase_3():
    reference = _phase_3('validated_method_dossier')
    for key in TEMPLATE_FILES:
        assert _phase_3(key) == reference, key


def test_phase_3_declares_receipt_and_resolution():
    activities = {
        a['key']: a for a in _phase_3('pre_validated_method')['activities']
    }

    receipt = activities['sample_receipt']
    assert receipt['execution_scope'] == 'per_laboratory'
    matrix = current_access_matrix()
    assert matrix.roles('sample_receipt', 'edit') == {
        'participating_laboratory'
    }
    assert [d['required_activity_key'] for d in receipt['dependencies']] == [
        'structure_approval'
    ]

    resolution = activities['sample_receipt_resolution']
    assert resolution['activity_type'] == 'sample_receipt_resolution'
    assert matrix.roles('sample_receipt_resolution', 'edit') == {
        'sample_selection_group'
    }
    assert resolution['dependencies'] == []


def test_phase_3_declares_results_and_disposal():
    """Spec 055, FR-001: as duas atividades que fecham a bancada."""
    activities = {
        a['key']: a for a in _phase_3('pre_validated_method')['activities']
    }
    matrix = current_access_matrix()

    results = activities['results_upload']
    assert results['execution_scope'] == 'per_laboratory'
    assert results['activity_type'] == 'results_upload'
    assert not results.get('custody')
    assert [
        (d['required_activity_key'], d['required_status'])
        for d in results['dependencies']
    ] == [('sample_receipt', 'COMPLETED')]

    disposal = activities['sample_disposal']
    assert disposal['execution_scope'] == 'per_laboratory'
    assert disposal['activity_type'] == 'sample_disposal'
    assert disposal['custody'] is True
    assert [
        (d['required_activity_key'], d['required_status'])
        for d in disposal['dependencies']
    ] == [('results_upload', 'COMPLETED')]

    for key in ('results_upload', 'sample_disposal'):
        assert matrix.roles(key, 'edit') == {'participating_laboratory'}


@pytest.mark.parametrize(
    ('activity_key', 'reader'),
    [
        ('results_upload', 'statistician'),
        ('sample_disposal', 'sample_selection_group'),
    ],
)
def test_access_matrix_grants_bench_closure_reads(activity_key, reader):
    """Spec 055, FR-002: quem lê cada atividade e de quais laboratórios."""
    matrix = current_access_matrix()
    everywhere = {'admin', 'bracvam', 'group_manager', 'study_manager', reader}

    assert matrix.roles(activity_key, 'view') == {
        *everywhere,
        'participating_laboratory',
    }
    for cargo in everywhere:
        assert matrix.reaches_all_laboratories(
            {cargo}, activity_key, 'view'
        ), cargo
    other = (
        'sample_selection_group'
        if reader == 'statistician'
        else 'statistician'
    )
    for cargo in ('participating_laboratory', 'proponent', other):
        assert not matrix.reaches_all_laboratories(
            {cargo}, activity_key, 'view'
        ), cargo


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_phase_3_passes_execution_scope_validation(template_key):
    data = load_yaml_template(TEMPLATES_DIR / TEMPLATE_FILES[template_key])
    validate_execution_scopes(data)


@pytest.mark.asyncio
async def test_new_process_starts_with_resolution_blocked_and_no_run(
    session,
):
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
    await session.commit()

    acts = {
        a.key: a
        for a in await session.scalars(
            select(ActivityInstance).where(
                ActivityInstance.process_instance_id == process.id,
                ActivityInstance.key.in_([
                    'sample_receipt',
                    'sample_receipt_resolution',
                ]),
            )
        )
    }
    assert acts['sample_receipt'].status == 'BLOCKED'
    assert acts['sample_receipt'].execution_scope == 'per_laboratory'
    assert acts['sample_receipt_resolution'].status == 'BLOCKED'
    runs = await session.scalar(
        select(ActivityRun.id).where(
            ActivityRun.activity_instance_id
            == acts['sample_receipt_resolution'].id
        )
    )
    assert runs is None
