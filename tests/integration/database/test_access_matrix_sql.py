"""A regra da matriz em SQL dá a mesma resposta que em Python (Spec 051).

FR-008: as listagens usam `matrix_grant_clause` e
`matrix_laboratory_clause`; a checagem de um item usa
`AccessMatrix.allows`. No processo de teste, para cada cargo, atividade,
nível e laboratório da execução (A, B ou nenhum), as duas formas concordam.
"""

import pytest
from sqlalchemy import and_, select, true

from pivma.core.access.access_matrix import LEVELS, current_access_matrix
from pivma.core.access.authorization import (
    effective_laboratory_ids,
    global_cargos,
    matrix_grant_clause,
    matrix_laboratory_clause,
    user_cargos,
)
from pivma.infra.db.models import ActivityInstance, ActivityRun
from tests.factories.access_matrix_factory import matrix_process


async def _sql_answers(session, user_id, process_id, level):
    """(atividade, laboratório) → resposta do SQL, para toda atividade do
    processo cruzada com os laboratórios das execuções dele."""
    cargos = await global_cargos(session, user_id)
    allowed = and_(
        matrix_grant_clause(user_id, cargos, level),
        matrix_laboratory_clause(user_id, cargos, level),
    )
    process_runs = (
        select(ActivityRun.id)
        .join(ActivityInstance)
        .where(ActivityInstance.process_instance_id == process_id)
    )
    rows = await session.execute(
        select(
            ActivityInstance.key,
            ActivityRun.laboratory_id,
            allowed.label('allowed'),
        )
        .select_from(ActivityInstance)
        .join(ActivityRun, true())
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityRun.id.in_(process_runs),
        )
        .distinct()
    )
    return {(key, lab): ok for key, lab, ok in rows}


@pytest.mark.asyncio
async def test_sql_e_python_concordam_em_cada_celula(
    client, session, ai_eval_admin, bracvam_user
):
    ctx = await matrix_process(session, client, ai_eval_admin, bracvam_user)
    matrix = current_access_matrix()
    laboratories = {lab.id for lab in ctx.laboratories}

    disagreements = []
    for label, user in ctx.viewers.items():
        cargos = await user_cargos(session, user.id, ctx.process_id)
        own = await effective_laboratory_ids(session, user.id, ctx.process_id)
        for level in LEVELS:
            sql = await _sql_answers(session, user.id, ctx.process_id, level)
            assert {lab for _, lab in sql} == {None, *laboratories}
            disagreements += [
                (label, level, key, lab)
                for (key, lab), allowed in sql.items()
                if allowed != matrix.allows(cargos, key, level, lab, own)
            ]

    assert disagreements == []
