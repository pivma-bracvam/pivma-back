"""Estados e transições das entidades do fluxo (Spec 059, research R1).

O processo tem várias atividades abertas ao mesmo tempo, então não há uma
máquina de estados global: cada entidade (processo, fase, atividade,
execução e tarefa) tem a sua tabela de transições, e o grafo de
dependências decide quando uma atividade abre. Os valores são as strings
gravadas no banco, as mesmas que a API devolve.

`transition` é o único ponto que muda o status dessas entidades. Uma
transição fora da tabela levanta `ConflictError` sem alterar nada.
"""

from enum import StrEnum

from pivma.core.errors import ConflictError
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Phase,
    ProcessInstance,
    Task,
)


class ProcessStatus(StrEnum):
    OPEN = 'OPEN'
    CLOSED = 'CLOSED'
    CANCELLED = 'CANCELLED'
    ARCHIVED = 'ARCHIVED'


class PhaseStatus(StrEnum):
    NOT_STARTED = 'NOT_STARTED'
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class ActivityStatus(StrEnum):
    BLOCKED = 'BLOCKED'
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


class RunStatus(StrEnum):
    BLOCKED = 'BLOCKED'
    IN_PROGRESS = 'IN_PROGRESS'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'
    WAIVED = 'WAIVED'
    SUPERSEDED = 'SUPERSEDED'


class TaskStatus(StrEnum):
    READY = 'READY'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'


P, F, A, R, T = (
    ProcessStatus,
    PhaseStatus,
    ActivityStatus,
    RunStatus,
    TaskStatus,
)

TRANSITIONS: dict[type, frozenset[tuple[str, str]]] = {
    ProcessInstance: frozenset({
        (P.OPEN, P.CLOSED),
        (P.OPEN, P.CANCELLED),
        (P.CLOSED, P.ARCHIVED),
        (P.CANCELLED, P.ARCHIVED),
    }),
    Phase: frozenset({
        (F.NOT_STARTED, F.IN_PROGRESS),
        (F.IN_PROGRESS, F.COMPLETED),
        (F.NOT_STARTED, F.COMPLETED),
        (F.NOT_STARTED, F.CANCELLED),
        (F.IN_PROGRESS, F.CANCELLED),
    }),
    ActivityInstance: frozenset({
        (A.BLOCKED, A.IN_PROGRESS),
        (A.IN_PROGRESS, A.COMPLETED),
        (A.IN_PROGRESS, A.BLOCKED),
        (A.COMPLETED, A.IN_PROGRESS),
        (A.COMPLETED, A.BLOCKED),
        (A.BLOCKED, A.CANCELLED),
        (A.IN_PROGRESS, A.CANCELLED),
    }),
    ActivityRun: frozenset({
        (R.BLOCKED, R.IN_PROGRESS),
        (R.IN_PROGRESS, R.COMPLETED),
        (R.BLOCKED, R.WAIVED),
        (R.IN_PROGRESS, R.WAIVED),
        (R.BLOCKED, R.CANCELLED),
        (R.IN_PROGRESS, R.CANCELLED),
        (R.COMPLETED, R.SUPERSEDED),
    }),
    Task: frozenset({
        (T.READY, T.COMPLETED),
        (T.READY, T.CANCELLED),
    }),
}

TERMINAL_PROCESS_STATUSES = frozenset({
    P.CLOSED,
    P.CANCELLED,
    P.ARCHIVED,
})
# Processo que não aceita mais escrita de fluxo (Spec 030).
IMMUTABLE_PROCESS_STATUSES = TERMINAL_PROCESS_STATUSES
# Execuções que nenhuma transição altera, nem o cancelamento do processo
# (Spec 036, R14): o histórico de dispensa e substituição é preservado.
IMMUTABLE_RUN_STATUSES = frozenset({
    R.COMPLETED,
    R.CANCELLED,
    R.WAIVED,
    R.SUPERSEDED,
})
# Execução de laboratório que conta como resolvida para a conclusão da
# atividade e para as dependências por laboratório (Spec 036, FR-011).
RESOLVED_RUN_STATUSES = frozenset({R.COMPLETED, R.WAIVED})

Entity = ProcessInstance | Phase | ActivityInstance | ActivityRun | Task


def can_transition(entity: Entity, new_status: str) -> bool:
    return (entity.status, new_status) in TRANSITIONS[type(entity)]


def transition(entity: Entity, new_status: str) -> None:
    """Muda o status de `entity`, se a tabela permitir.

    Gravar o mesmo status não é transição e não muda nada.
    """
    if entity.status == new_status:
        return
    if not can_transition(entity, new_status):
        raise ConflictError(
            f'{type(entity).__name__}: transição {entity.status} → '
            f'{new_status} fora da tabela.',
            code='invalid_transition',
        )
    entity.status = str(new_status)


# Ciclo de vida do processo (Spec 030): é tudo o que o processo guarda. A
# posição no fluxo (submissão, pré-avaliação, triagem...) vem das fases e
# atividades.
STATUS_OPEN = 'OPEN'
STATUS_CLOSED = 'CLOSED'
STATUS_CANCELLED = 'CANCELLED'
STATUS_ARCHIVED = 'ARCHIVED'
