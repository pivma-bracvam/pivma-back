"""Andamento do processo por cargo (Spec 048).

`ProgressView` aplica ao andamento a matriz de acesso (Spec 051): o nível
acompanhar decide as atividades e as execuções, e a identidade decide as
pessoas. Acompanhar mostra a situação da atividade, sem quem fez nem o
conteúdo. A lista (`GET /processes`) e o detalhe
(`GET /processes/{id}/progress`) usam as mesmas funções, para que o cartão e
o detalhe mostrem a mesma fase e a mesma contagem.

Ninguém vê aqui dado interno do estudo (FR-007), e o andamento não muda o
acesso às atividades (FR-008).
"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import get_args
from uuid import UUID

from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.access.authorization import (
    PARTICIPATING_LABORATORY_ROLE_KEY,
    effective_assignment_clause,
    process_cargos_scope,
)
from pivma.core.process_engine import EVENT_OPENED_ACTIVITY_TYPES, STATUS_OPEN
from pivma.core.references import laboratory_refs
from pivma.core.schemas.common import LaboratoryRef, ParticipantRole, UserRef
from pivma.core.schemas.processes import (
    ProcessProgress,
    ProgressActivity,
    ProgressPerson,
    ProgressPhase,
    ProgressPhaseStatus,
    ProgressRole,
    ProgressRun,
    ViewerRole,
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Assignment,
    Laboratory,
    Phase,
    ProcessInstance,
    User,
)

RUN_IN_PROGRESS = 'IN_PROGRESS'


@dataclass(frozen=True)
class ProgressView:
    """O que um usuário vê no andamento de um processo (Spec 051).

    Lê a matriz de acesso: o nível acompanhar para atividades e execuções,
    a identidade para pessoas e cargos. `cargos` são os cargos efetivos no
    processo mais os globais; `laboratories`, onde o usuário é participante
    efetivo. Com mais de um cargo, vale a união do que cada um libera.
    """

    user_id: UUID
    cargos: frozenset[str]
    laboratories: frozenset[UUID]

    def sees_activity(self, activity_key: str) -> bool:
        return current_access_matrix().allows(
            self.cargos, activity_key, 'track'
        )

    def sees_run(self, activity_key: str, laboratory_id: UUID | None) -> bool:
        return current_access_matrix().allows(
            self.cargos,
            activity_key,
            'track',
            laboratory_id,
            self.laboratories,
        )

    def sees_role(self, role_key: str) -> bool:
        return current_access_matrix().sees_role(self.cargos, role_key)

    def sees_person(
        self, role_key: str, user_id: UUID, laboratory_id: UUID | None
    ) -> bool:
        return user_id == self.user_id or current_access_matrix().sees_person(
            self.cargos, self.laboratories, role_key, laboratory_id
        )


def progress_view(
    user_id: UUID, global_cargos: Collection[str], assignments: Sequence[Row]
) -> ProgressView:
    """`assignments` vem de `viewer_assignments` para um processo;
    `global_cargos`, de `authorization.global_cargos`."""
    return ProgressView(
        user_id=user_id,
        cargos=frozenset(a.role_key for a in assignments).union(global_cargos),
        laboratories=frozenset(
            a.laboratory_id
            for a in assignments
            if a.role_key == PARTICIPATING_LABORATORY_ROLE_KEY
        ),
    )


async def viewer_assignments(
    session: AsyncSession, user_id: UUID, process_ids: Sequence[UUID]
) -> dict[UUID, list[Row]]:
    """Designações efetivas do usuário em cada processo, da mais antiga."""
    if not process_ids:
        return {}
    rows = await session.execute(
        process_cargos_scope(user_id)
        .with_only_columns(
            Assignment.process_instance_id,
            Assignment.role_key,
            Assignment.laboratory_id,
            Assignment.assigned_at,
        )
        .where(Assignment.process_instance_id.in_(process_ids))
        .order_by(Assignment.assigned_at, Assignment.id)
    )
    grouped: dict[UUID, list[Row]] = defaultdict(list)
    for row in rows:
        grouped[row.process_instance_id].append(row)
    return grouped


def viewer_roles(
    assignments: Sequence[Row], laboratories: dict[UUID, LaboratoryRef]
) -> list[ViewerRole]:
    return [
        ViewerRole(
            role_key=a.role_key,
            laboratory=laboratories.get(a.laboratory_id),
            assigned_at=a.assigned_at,
        )
        for a in assignments
    ]


async def open_runs(
    session: AsyncSession, processes: Sequence[ProcessInstance]
) -> dict[UUID, list[Row]]:
    """Execuções em andamento dos processos `OPEN`, em ordem estável (R6)."""
    process_ids = [p.id for p in processes if p.status == STATUS_OPEN]
    if not process_ids:
        return {}
    rows = await session.execute(
        select(
            ActivityInstance.process_instance_id,
            ActivityInstance.id.label('activity_id'),
            ActivityInstance.key.label('activity_key'),
            Phase.key.label('phase_key'),
            Phase.name.label('phase_name'),
            Phase.order_index.label('phase_order'),
            ActivityRun.started_at,
            ActivityRun.laboratory_id,
        )
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .join(Phase, Phase.id == ActivityInstance.phase_id)
        .outerjoin(Laboratory, Laboratory.id == ActivityRun.laboratory_id)
        .where(
            ActivityInstance.process_instance_id.in_(process_ids),
            ActivityRun.status == RUN_IN_PROGRESS,
            ActivityRun.deleted_at.is_(None),
            ActivityInstance.deleted_at.is_(None),
            Phase.deleted_at.is_(None),
        )
        .order_by(
            Phase.order_index,
            ActivityInstance.order_index,
            Laboratory.name,
            ActivityRun.id,
        )
    )
    grouped: dict[UUID, list[Row]] = defaultdict(list)
    for row in rows:
        grouped[row.process_instance_id].append(row)
    return grouped


def current_phase(runs: Sequence[Row]) -> ProgressPhase | None:
    """A fase de maior ordem entre as execuções em andamento (FR-004).

    Conta todas as execuções, inclusive as que o usuário não vê: a fase do
    processo não depende de quem olha.
    """
    if not runs:
        return None
    row = max(runs, key=lambda r: r.phase_order)
    return ProgressPhase(
        key=row.phase_key, name=row.phase_name, order=row.phase_order
    )


async def build_progress(
    session: AsyncSession,
    process: ProcessInstance,
    user_id: UUID,
    global_cargos: Collection[str],
) -> ProcessProgress:
    mine = (await viewer_assignments(session, user_id, [process.id])).get(
        process.id, []
    )
    view = progress_view(user_id, global_cargos, mine)
    phases = list(
        await session.scalars(
            select(Phase)
            .where(
                Phase.process_instance_id == process.id,
                Phase.deleted_at.is_(None),
            )
            .order_by(Phase.order_index, Phase.id)
        )
    )
    activities: dict[UUID, list[ActivityInstance]] = defaultdict(list)
    for activity in await session.scalars(
        select(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process.id,
            ActivityInstance.deleted_at.is_(None),
        )
        .order_by(ActivityInstance.order_index, ActivityInstance.id)
    ):
        if view.sees_activity(activity.key):
            activities[activity.phase_id].append(activity)
    assignments = (
        await session.execute(
            select(Assignment, User)
            .join(User, User.id == Assignment.user_id)
            .where(
                Assignment.process_instance_id == process.id,
                Assignment.revoked_at.is_(None),
                Assignment.deleted_at.is_(None),
                User.deleted_at.is_(None),
                effective_assignment_clause(),
            )
            .order_by(Assignment.assigned_at, Assignment.id)
        )
    ).all()
    # O cargo aparece ocupado mesmo quando o usuário não vê quem o ocupa.
    occupied = {a.role_key for a, _ in assignments}
    assignments = [
        (a, u)
        for a, u in assignments
        if view.sees_person(a.role_key, a.user_id, a.laboratory_id)
    ]
    runs = (await open_runs(session, [process])).get(process.id, [])
    visible_runs = [
        r for r in runs if view.sees_run(r.activity_key, r.laboratory_id)
    ]
    runs_by_activity: dict[UUID, list[Row]] = defaultdict(list)
    for run in visible_runs:
        runs_by_activity[run.activity_id].append(run)
    laboratories = await laboratory_refs(
        session,
        [a.laboratory_id for a, _ in assignments]
        + [r.laboratory_id for r in visible_runs]
        + [a.laboratory_id for a in mine],
    )

    people: dict[str, list[ProgressPerson]] = defaultdict(list)
    for assignment, user in assignments:
        people[assignment.role_key].append(
            ProgressPerson(
                user=UserRef(
                    id=user.id,
                    username=user.username,
                    full_name=user.full_name,
                ),
                laboratory=laboratories.get(assignment.laboratory_id),
            )
        )

    return ProcessProgress(
        process_id=process.id,
        my_roles=viewer_roles(mine, laboratories),
        current_phase=current_phase(runs),
        phases=[
            ProgressPhaseStatus(
                key=phase.key,
                name=phase.name,
                order=phase.order_index,
                status=phase.status,
                activities=[
                    ProgressActivity(
                        key=activity.key,
                        name=activity.name,
                        status=activity.status,
                        conditional=(
                            activity.activity_type
                            in EVENT_OPENED_ACTIVITY_TYPES
                        ),
                        open_runs=[
                            ProgressRun(
                                started_at=run.started_at,
                                laboratory=laboratories.get(run.laboratory_id),
                            )
                            for run in runs_by_activity[activity.id]
                        ],
                    )
                    for activity in activities[phase.id]
                ],
            )
            for phase in phases
        ],
        roles=[
            ProgressRole(
                role_key=role_key,
                occupied=role_key in occupied,
                people=people[role_key],
            )
            for role_key in get_args(ParticipantRole)
            if view.sees_role(role_key)
        ],
    )
