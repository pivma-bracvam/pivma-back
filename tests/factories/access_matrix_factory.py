"""Processo de teste da matriz de acesso (Spec 051, tasks.md).

Processo do template 1 na Fase 3, com dois laboratórios (A e B) e todos os
cargos designados. Parte de `structure_process`, conclui a homologação pela
rota, como o BraCVAM faria, e abre o recebimento em A e B. A caracterização,
os testes por célula e a equivalência usam este mesmo processo.
"""

from copy import deepcopy
from http import HTTPStatus
from types import SimpleNamespace

from sqlalchemy import select

from pivma.core.access.access_matrix import (
    ACTIVITY_CARGOS,
    read_access_matrix_file,
)
from pivma.core.bootstrap.templates import load_yaml_template
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    AuditEvent,
    Institution,
    ProcessInstance,
    Task,
)
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user  # noqa: PLC2701
from tests.factories.structure_approval_factory import (
    TEMPLATE_FILE,
    decide,
    structure_process,
)

# Regras de antes da matriz (Spec 030 e 036), para as atividades dos
# templates de sondagem: todos acompanham, Admin e BraCVAM veem, e quem
# gere o processo alcança todos os laboratórios.
_TRACK_ALL_LABORATORIES = [
    'admin',
    'bracvam',
    'group_manager',
    'study_manager',
    'sponsor',
]


def probe_grant(edit, view=(), *, per_laboratory=False) -> dict:
    """Linha da matriz para uma atividade de template de sondagem."""
    seen = {'admin', 'bracvam', *view, *edit}
    row = {'track': sorted(ACTIVITY_CARGOS), 'view': sorted(seen)}
    row['edit'] = sorted(edit)
    if per_laboratory:
        row['all_laboratories'] = {
            'track': _TRACK_ALL_LABORATORIES,
            'view': sorted(seen & {'admin', 'bracvam', 'group_manager'}),
            'edit': sorted(set(edit) & {'admin', 'bracvam'}),
        }
    return row


_LAB = 'participating_laboratory'
# Atividades que só os templates de sondagem dos testes têm.
PROBE_ACTIVITIES = {
    'act_1': probe_grant(['proponent']),
    'legacy_activity': probe_grant(['proponent']),
    'typed_activity': probe_grant(['bracvam']),
    'statistics_plan': probe_grant(['statistician']),
    'peer_review': probe_grant(['peer_reviewer']),
    'lab_bench': probe_grant([_LAB]),
    'stats_review': probe_grant(['statistician']),
    'statistics': probe_grant(['statistician']),
    'receipt': probe_grant(
        [_LAB, 'group_manager', 'admin'],
        ['statistician', 'lead_laboratory'],
        per_laboratory=True,
    ),
    'upload': probe_grant([_LAB], ['group_manager'], per_laboratory=True),
    'material_return': probe_grant(
        [_LAB], ['group_manager'], per_laboratory=True
    ),
    'lab_feedback': probe_grant(
        [_LAB], ['group_manager'], per_laboratory=True
    ),
}


def probe_matrix_file() -> dict:
    """O arquivo da matriz com as atividades de sondagem."""
    raw = read_access_matrix_file()
    raw['activities'].update(deepcopy(PROBE_ACTIVITIES))
    return raw


NEW_KEY = 'atividade_nova'


def template_with_new_activity(**extra) -> dict:
    """O template 1 como `piloto_matriz`, com uma atividade nova no fim da
    Fase 1."""
    data = deepcopy(load_yaml_template(TEMPLATE_FILE))
    data['process_template'] = {
        **data['process_template'],
        'key': 'piloto_matriz',
        'version': 1,
    }
    data['phases'][0]['activities'].append({
        'key': NEW_KEY,
        'name': 'Atividade nova',
        'order_index': 9,
        'assigned_role': 'proponent',
        'dependencies': [],
        **extra,
    })
    return data


def new_activity_row(raw) -> None:
    """Linha da matriz para a atividade nova: o proponente edita."""
    raw['activities'][NEW_KEY] = {
        'track': ['proponent'],
        'edit': ['proponent'],
    }


APPROVE = {'outcome': 'APPROVED', 'justification': 'Estrutura conferida.'}
# Cargos sem atividade de atribuição em nenhum template.
UNASSIGNABLE_ROLES = ('study_manager', 'peer_reviewer', 'regulatory_observer')
LABORATORY_LABELS = ('lab_a', 'lab_b')
LAB_ROLE = 'participating_laboratory'


async def _rename_laboratories(session, ctx) -> None:
    """Nomes fixos: o andamento ordena as execuções pelo nome do
    laboratório, e a sequência da fábrica muda com a ordem dos testes."""
    for label, laboratory in zip(
        LABORATORY_LABELS, ctx.laboratories, strict=True
    ):
        laboratory.name = f'Laboratório {label[-1].upper()}'
        institution = await session.get(Institution, laboratory.institution_id)
        institution.name = f'Instituição {label[-1].upper()}'
    await session.commit()


async def matrix_process(session, client, admin, bracvam) -> SimpleNamespace:
    """O processo de teste e quem vê o quê nele, por rótulo de cargo.

    `lead_laboratory` é o laboratório líder em A, `lab_a` e `lab_b` são os
    participantes em A e B, como na fábrica. `admin` e `bracvam` vêm do
    perfil.
    """
    ctx = await structure_process(session, bracvam)
    await _rename_laboratories(session, ctx)
    authenticate(client, bracvam)
    approved = decide(client, ctx.process_id, **APPROVE)
    assert approved.status_code == HTTPStatus.OK, approved.text

    ctx.viewers = {
        'admin': admin,
        'bracvam': bracvam,
        'proponent': ctx.proponent,
        'group_manager': ctx.manager,
        'sponsor': ctx.sponsor,
        'sample_selection_group': ctx.selector,
        'statistician': ctx.statistician,
        'collaborator': ctx.collaborator,
        'adhoc_evaluator': ctx.adhoc,
        'lead_laboratory': ctx.lead_user,
        'lab_a': ctx.lab_users[0],
        'lab_b': ctx.lab_users[1],
    }
    # Direto no banco: nenhum template tem atividade que designe estes
    # cargos, então não há rota que os designe.
    for role_key in UNASSIGNABLE_ROLES:
        user = await _user(session)
        await grant_cargo(
            session, process_id=ctx.process_id, user=user, role_key=role_key
        )
        ctx.viewers[role_key] = user
    # Cargos e laboratórios de cada um, para a matriz prever a resposta.
    ctx.cargos = {label: frozenset({label}) for label in ctx.viewers}
    ctx.cargos['lab_a'] = frozenset({LAB_ROLE})
    ctx.cargos['lab_b'] = frozenset({LAB_ROLE})
    ctx.laboratory_ids = {label: frozenset() for label in ctx.viewers}
    for label, laboratory in zip(
        LABORATORY_LABELS, ctx.laboratories, strict=True
    ):
        ctx.laboratory_ids[label] = frozenset({laboratory.id})
    ctx.laboratory_ids['lead_laboratory'] = frozenset({ctx.laboratories[0].id})
    return ctx


async def matrix_labels(session, ctx) -> dict[str, str]:
    """Rótulo legível de cada id e nome variável do processo de teste."""
    process = await session.get(ProcessInstance, ctx.process_id)
    labels = {str(process.id): 'process', process.code: 'process_code'}
    for label, user in ctx.viewers.items():
        for value in (user.id, user.username, user.email, user.full_name):
            labels[str(value)] = label
    for label, laboratory in zip(
        LABORATORY_LABELS, ctx.laboratories, strict=True
    ):
        labels[str(laboratory.id)] = label
        labels[str(laboratory.institution_id)] = f'institution_{label[-1]}'
    runs = await session.execute(
        select(
            ActivityRun.id,
            ActivityInstance.key,
            ActivityRun.laboratory_id,
            ActivityRun.run_number,
        )
        .join(ActivityInstance)
        .where(ActivityInstance.process_instance_id == ctx.process_id)
    )
    for run_id, key, laboratory_id, number in runs:
        label = f'run_{key}'
        if laboratory_id is not None:
            label += f'_{labels[str(laboratory_id)]}'
        labels[str(run_id)] = label if number == 1 else f'{label}_{number}'
    tasks = await session.execute(
        select(Task.id, Task.activity_run_id)
        .join(ActivityRun)
        .join(ActivityInstance)
        .where(ActivityInstance.process_instance_id == ctx.process_id)
        .order_by(Task.created_at, Task.id)
    )
    for task_id, run_id in tasks:
        label = f'task_{labels[str(run_id)].removeprefix("run_")}'
        while label in labels.values():
            label += '_'
        labels[str(task_id)] = label
    assignments = await session.execute(
        select(Assignment.id, Assignment.role_key, Assignment.user_id).where(
            Assignment.process_instance_id == ctx.process_id
        )
    )
    for assignment_id, role_key, user_id in assignments:
        labels[str(assignment_id)] = (
            f'assignment_{role_key}_{labels.get(str(user_id), "other")}'
        )
    events = await session.scalars(
        select(AuditEvent.id)
        .where(AuditEvent.process_instance_id == ctx.process_id)
        .order_by(AuditEvent.occurred_at, AuditEvent.id)
    )
    for index, event_id in enumerate(events, start=1):
        labels[str(event_id)] = f'event_{index}'
    return labels
