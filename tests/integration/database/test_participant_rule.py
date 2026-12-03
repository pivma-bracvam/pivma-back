"""Regra de um cargo por processo na corrida (Spec 052, FR-010, research R2).

A corrida real entre duas requisições está em
`tests/api/routers/test_participant_concurrency.py`. Aqui a corrida é
simulada no serviço, para provar as duas mensagens: a que nomeia o cargo da
designação vencedora e a que serve quando ela já foi revogada.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from pivma.core import participant_service
from pivma.core.database.models import Assignment
from pivma.core.participant_service import create_assignment
from pivma.core.process_engine import ConflictError
from tests.factories import AssignmentFactory
from tests.integration.database.test_participant_constraints import (
    create_process,
)


async def _create(session, process, user_id, actor_id):
    return await create_assignment(
        session,
        process,
        user_id=user_id,
        role_key='statistician',
        laboratory_id=None,
        actor_id=actor_id,
        source='api',
    )


@pytest.mark.asyncio
async def test_lost_race_names_the_winning_role(
    session, user, other_user, monkeypatch
):
    process = await create_process(session)
    process_id, user_id, actor_id = process.id, other_user.id, user.id
    # A vencedora grava a designação depois da conferência da perdedora.
    session.add(
        AssignmentFactory(
            process=process, user=other_user, assigner=user, role_key='sponsor'
        )
    )
    await session.commit()
    real_check = participant_service._active_role_key  # noqa: SLF001
    calls = []

    async def check_before_winner(*args):
        calls.append(args)
        return None if len(calls) == 1 else await real_check(*args)

    monkeypatch.setattr(
        participant_service, '_active_role_key', check_before_winner
    )

    with pytest.raises(ConflictError) as refused:
        await _create(session, process, user_id, actor_id)

    assert refused.value.code == 'role_already_held'
    assert str(refused.value) == (
        'O usuário já tem o cargo sponsor neste processo.'
    )
    roles = await session.scalars(
        select(Assignment.role_key).where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user_id,
        )
    )
    assert list(roles) == ['sponsor']


@pytest.mark.asyncio
async def test_lost_race_against_revoked_winner_names_no_role(
    session, user, other_user, monkeypatch
):
    process = await create_process(session)
    real_flush = session.flush
    flushes = []

    async def flush_after_winner(*args, **kwargs):
        # A vencedora violou o índice e foi revogada antes da consulta.
        flushes.append(args)
        if len(flushes) == 1:
            raise IntegrityError('INSERT INTO assignments', {}, Exception())
        return await real_flush(*args, **kwargs)

    monkeypatch.setattr(session, 'flush', flush_after_winner)

    with pytest.raises(ConflictError) as refused:
        await _create(session, process, other_user.id, user.id)

    assert refused.value.code == 'role_already_held'
    assert str(refused.value) == 'O usuário já tem um cargo neste processo.'
