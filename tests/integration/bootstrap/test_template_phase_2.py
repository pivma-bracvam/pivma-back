"""Fase 2 em todos os templates: amostras (Spec 031, US6) e homologação
da estrutura (Spec 042)."""

import copy
from pathlib import Path

import pytest
from sqlalchemy import func, select

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.bootstrap.templates import (
    bootstrap_all_templates,
    load_yaml_template,
    sync_template_from_dict,
)
from pivma.core.services.processes.processes import instantiate_process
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
# Versões publicadas pela Spec 057.
NEW_VERSIONS = {
    'pre_validated_method': 12,
    'scope_extension': 12,
    'me_too_validation': 12,
    'validated_method_dossier': 14,
}
PHASE_2 = 'phase_2_role_assignment'
PLAN = 'statistical_plan'
COMPARED_KEYS = (
    'key',
    'assigned_role',
    'activity_type',
    'target_role_key',
    'dependencies',
)


def _template(key):
    return load_yaml_template(TEMPLATES_DIR / TEMPLATE_FILES[key])


def _phase_2(data):
    return next(p for p in data['phases'] if p['key'] == PHASE_2)


def _assign_activities(data):
    return {
        a['key']: {k: a.get(k) for k in COMPARED_KEYS}
        for a in _phase_2(data)['activities']
        if a['key'].startswith('assign_')
    }


def test_all_templates_share_the_same_phase_2_role_assignments():
    reference = _assign_activities(_template('validated_method_dossier'))
    assert len(reference) == 8  # noqa: PLR2004 (as oito atribuições)

    for key in TEMPLATE_FILES:
        assert _assign_activities(_template(key)) == reference, key


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_all_role_assignments_depend_only_on_triage(template_key):
    """Spec 050, FR-001: as oito atribuições abrem com a triagem."""
    for key, activity in _assign_activities(_template(template_key)).items():
        assert activity['dependencies'] == [
            {
                'required_activity_key': 'triage_evaluation',
                'required_status': 'COMPLETED',
                'condition_type': 'ACTIVITY_COMPLETED',
            }
        ], (template_key, key)


def test_group_manager_edits_the_six_role_assignments():
    """Spec 050, FR-002: Patrocinador e Grupo Gestor só com o BraCVAM.

    A concessão vem da matriz de acesso (Spec 051)."""
    only_bracvam = {'assign_sponsor', 'assign_group_manager'}
    matrix = current_access_matrix()
    for key in _assign_activities(_template('pre_validated_method')):
        expected = {'bracvam'}
        if key not in only_bracvam:
            expected.add('group_manager')
        assert matrix.roles(key, 'edit') == expected, key


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_all_templates_declare_sample_definition_in_phase_2(template_key):
    activities = {
        a['key']: a for a in _phase_2(_template(template_key))['activities']
    }

    sample = activities['sample_definition']
    assert sample['activity_type'] == 'sample_definition'
    assert sample['assigned_role'] == 'sample_selection_group'
    assert current_access_matrix().roles('sample_definition', 'edit') == {
        'bracvam',
        'sample_selection_group',
    }
    assert sorted(
        (
            d['required_activity_key'],
            d['required_status'],
            d['condition_type'],
        )
        for d in sample['dependencies']
    ) == [
        (
            'assign_participating_laboratory',
            'COMPLETED',
            'ACTIVITY_COMPLETED',
        ),
        ('assign_sample_selection_group', 'COMPLETED', 'ACTIVITY_COMPLETED'),
    ]


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_all_templates_end_phase_2_with_structure_approval(template_key):
    activities = _phase_2(_template(template_key))['activities']
    approval = activities[-1]

    assert approval['key'] == 'structure_approval'
    assert approval['activity_type'] == 'structure_approval'
    assert approval['assigned_role'] == 'bracvam'
    assert current_access_matrix().roles('structure_approval', 'edit') == {
        'bracvam',
        'group_manager',
    }
    assert sorted(
        (
            d['required_activity_key'],
            d['required_status'],
            d['condition_type'],
        )
        for d in approval['dependencies']
    ) == sorted(
        (a['key'], 'COMPLETED', 'ACTIVITY_COMPLETED') for a in activities[:-1]
    )
    assert len(approval['dependencies']) == 10  # noqa: PLR2004


def _form(data, key):
    return next(f for f in data['forms'] if f['key'] == key)


@pytest.mark.parametrize('template_key', list(TEMPLATE_FILES))
def test_all_templates_declare_the_statistical_plan_in_phase_2(template_key):
    data = _template(template_key)
    activities = {a['key']: a for a in _phase_2(data)['activities']}

    plan = activities['statistical_plan']
    assert plan['assigned_role'] == 'statistician'
    assert current_access_matrix().roles(PLAN, 'edit') == {'statistician'}
    assert plan['form_template_key'] == 'statistical_plan_v1'
    assert [
        (
            d['required_activity_key'],
            d['required_status'],
            d['condition_type'],
        )
        for d in plan['dependencies']
    ] == [('assign_statistician', 'COMPLETED', 'ACTIVITY_COMPLETED')]
    assert _form(data, 'statistical_plan_v1') == _form(
        _template('pre_validated_method'), 'statistical_plan_v1'
    )


async def _creator(session):
    user = UserFactory()
    session.add(user)
    await session.commit()
    return user


async def _latest_version(session, template_key):
    return await session.scalar(
        select(ProcessTemplateVersion)
        .join(
            ProcessTemplate,
            ProcessTemplate.id == ProcessTemplateVersion.template_id,
        )
        .where(ProcessTemplate.key == template_key)
        .order_by(ProcessTemplateVersion.version_number.desc())
        .limit(1)
    )


@pytest.mark.asyncio
async def test_sample_definition_instantiates_blocked(session):
    await bootstrap_all_templates(session)
    creator = await _creator(session)

    for template_key in TEMPLATE_FILES:
        version = await _latest_version(session, template_key)
        process = await instantiate_process(
            session, version, f'Processo {template_key}', creator.id
        )
        await session.commit()
        act = await session.scalar(
            select(ActivityInstance).where(
                ActivityInstance.process_instance_id == process.id,
                ActivityInstance.key == 'sample_definition',
            )
        )
        assert act.status == 'BLOCKED', template_key


@pytest.mark.asyncio
async def test_structure_approval_instantiates_blocked_for_bracvam(session):
    await bootstrap_all_templates(session)
    creator = await _creator(session)

    for template_key in TEMPLATE_FILES:
        version = await _latest_version(session, template_key)
        process = await instantiate_process(
            session, version, f'Processo {template_key}', creator.id
        )
        await session.commit()
        act = await session.scalar(
            select(ActivityInstance).where(
                ActivityInstance.process_instance_id == process.id,
                ActivityInstance.key == 'structure_approval',
            )
        )
        runs = await session.scalar(
            select(func.count())
            .select_from(ActivityRun)
            .where(ActivityRun.activity_instance_id == act.id)
        )
        assert act.status == 'BLOCKED', template_key
        assert runs == 0


@pytest.mark.asyncio
async def test_new_process_keeps_no_grant_in_its_activities(session):
    """Spec 051, FR-006: a atividade criada não guarda concessão, e a
    criação funciona nos cinco templates."""
    assert {'view_roles', 'edit_roles'}.isdisjoint(
        ActivityInstance.__table__.columns.keys()
    )
    await bootstrap_all_templates(session)
    creator = await _creator(session)

    for template_key in TEMPLATE_FILES:
        version = await _latest_version(session, template_key)
        process = await instantiate_process(
            session, version, f'Processo {template_key}', creator.id
        )
        await session.commit()
        count = await session.scalar(
            select(func.count())
            .select_from(ActivityInstance)
            .where(ActivityInstance.process_instance_id == process.id)
        )
        assert count == len(_activities_of(_template(template_key))), (
            template_key
        )


def _activities_of(data):
    return [a for phase in data['phases'] for a in phase['activities']]


def _previous_version(template_key):
    data = copy.deepcopy(_template(template_key))
    data['process_template']['version'] = NEW_VERSIONS[template_key] - 1
    # A versão anterior à Spec 031 não tinha a Fase 2 nem a Etapa 3, que
    # depende dela (Spec 040).
    data['phases'] = [p for p in data['phases'] if p['order_index'] == 1]
    return data


@pytest.mark.asyncio
async def test_bootstrap_publishes_new_versions_and_keeps_previous(session):
    for template_key in NEW_VERSIONS:
        await sync_template_from_dict(session, _previous_version(template_key))

    await bootstrap_all_templates(session)

    for template_key, new_version in NEW_VERSIONS.items():
        versions = {
            v.version_number: v
            for v in await session.scalars(
                select(ProcessTemplateVersion)
                .join(
                    ProcessTemplate,
                    ProcessTemplate.id == ProcessTemplateVersion.template_id,
                )
                .where(ProcessTemplate.key == template_key)
            )
        }
        assert new_version in versions, template_key
        previous = versions[new_version - 1]
        assert previous.deleted_at is None
        assert PHASE_2 not in {
            p['key'] for p in previous.definition_payload['phases']
        }


@pytest.mark.asyncio
async def test_existing_process_keeps_its_template_version_structure(
    session,
):
    _, old_version, _ = await sync_template_from_dict(
        session, _previous_version('pre_validated_method')
    )
    creator = await _creator(session)
    process = await instantiate_process(
        session, old_version, 'Processo antigo', creator.id
    )
    await session.commit()

    await bootstrap_all_templates(session)

    keys = set(
        await session.scalars(
            select(ActivityInstance.key).where(
                ActivityInstance.process_instance_id == process.id
            )
        )
    )
    assert 'sample_definition' not in keys
    assert not any(key.startswith('assign_') for key in keys)
