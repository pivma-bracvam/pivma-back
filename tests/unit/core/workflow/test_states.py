"""Tabela de transições do workflow (Spec 059, US3, T040).

Cada transição da tabela é aceita; uma fora dela levanta erro de domínio e
deixa o status como estava. Sem banco: o status é um atributo do modelo.
"""

from uuid import uuid4

import pytest

from pivma.core.errors import ConflictError
from pivma.core.workflow.states import TRANSITIONS, transition
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Phase,
    ProcessInstance,
    Task,
)

ID = uuid4()


def make(model, status):
    """Instância só com o status e os campos obrigatórios do modelo."""
    required = {
        ProcessInstance: {
            'template_version_id': ID,
            'code': 'X',
            'title': 'X',
        },
        Phase: {'process_instance_id': ID, 'key': 'x', 'name': 'X'},
        ActivityInstance: {
            'process_instance_id': ID,
            'phase_id': ID,
            'key': 'x',
            'name': 'X',
        },
        ActivityRun: {'activity_instance_id': ID},
        Task: {'activity_run_id': ID, 'title': 'X'},
    }
    return model(**required[model], status=status)


ALLOWED = [
    pytest.param(
        model, origin, target, id=f'{model.__name__}:{origin}>{target}'
    )
    for model, pairs in TRANSITIONS.items()
    for origin, target in sorted(pairs)
]


@pytest.mark.parametrize(('model', 'origin', 'target'), ALLOWED)
def test_transicao_da_tabela_muda_o_status(model, origin, target):
    entity = make(model, str(origin))

    transition(entity, target)

    assert entity.status == target


@pytest.mark.parametrize(
    ('model', 'origin', 'target'),
    [
        (ActivityInstance, 'COMPLETED', 'CANCELLED'),
        (ActivityInstance, 'BLOCKED', 'COMPLETED'),
        (ActivityInstance, 'CANCELLED', 'IN_PROGRESS'),
        (ActivityRun, 'WAIVED', 'IN_PROGRESS'),
        (ActivityRun, 'COMPLETED', 'CANCELLED'),
        (Phase, 'COMPLETED', 'IN_PROGRESS'),
        (Task, 'COMPLETED', 'READY'),
        (ProcessInstance, 'ARCHIVED', 'OPEN'),
    ],
)
def test_transicao_fora_da_tabela_e_recusada_sem_mudar(model, origin, target):
    entity = make(model, origin)

    with pytest.raises(ConflictError) as error:
        transition(entity, target)

    assert error.value.code == 'invalid_transition'
    assert entity.status == origin


def test_gravar_o_mesmo_status_nao_e_transicao():
    task = make(Task, 'COMPLETED')

    transition(task, 'COMPLETED')

    assert task.status == 'COMPLETED'


def test_status_gravado_e_string_pura():
    """O valor vai para o banco e para a API como a string de hoje."""
    act = make(ActivityInstance, 'BLOCKED')

    transition(act, 'IN_PROGRESS')

    assert type(act.status) is str
