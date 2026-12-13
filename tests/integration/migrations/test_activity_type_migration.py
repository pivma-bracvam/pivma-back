# ruff: noqa: F401, F811, I001
"""Migração M1 da Spec 059: tipos próprios da submissão e da triagem.

Um processo criado antes da M1 tem as duas atividades da fase 1 como
`form`. Depois dela, ficam `submission` e `triage`, com o mesmo status, e
o motor acha handler para os dois tipos. O `downgrade` volta para `form`.
"""

from uuid import uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

from pivma.core.workflow.handlers import handler_for
from tests.integration.migrations.test_process_lifecycle_migration import (
    _insert,
    _seed_template,
)
from tests.integration.migrations.test_secure_user_registration import (
    migration_database as secure_migration_database,
    run_downgrade,
    run_migration,
)

PREVIOUS = 'b41f6d2c9e07'
REVISION = 'bf762a75de2d'
# Submissão enviada e triagem aberta: o processo para no meio da fase 1.
ACTIVITIES = (
    ('proposal_submission', 'COMPLETED', None),
    ('triage_evaluation', 'IN_PROGRESS', None),
    ('statistical_plan', 'BLOCKED', 'Aguardando atividades predecessoras.'),
)


@pytest_asyncio.fixture
async def migration_database(secure_migration_database):
    return secure_migration_database


async def _seed_process(connection):
    version_id = await _seed_template(connection)
    process_id, phase_id = uuid4(), uuid4()
    await _insert(
        connection,
        'process_instances',
        id=process_id,
        template_version_id=version_id,
        code=f'VAL-{process_id.hex[:12]}',
        title='Anterior à M1',
        status='OPEN',
    )
    await _insert(
        connection,
        'phases',
        id=phase_id,
        process_instance_id=process_id,
        key='phase_1_submission_triage',
        name='Fase 1',
        order_index=1,
        status='IN_PROGRESS',
    )
    for order, (key, status, reason) in enumerate(ACTIVITIES, start=1):
        await _insert(
            connection,
            'activity_instances',
            id=uuid4(),
            process_instance_id=process_id,
            phase_id=phase_id,
            key=key,
            name=key,
            order_index=order,
            status=status,
            blocked_reason=reason,
            activity_type='form',
        )
    return process_id


async def _activities(engine, process_id):
    async with engine.connect() as connection:
        rows = await connection.execute(
            sa.text(
                'SELECT key, activity_type, status, blocked_reason '
                'FROM activity_instances WHERE process_instance_id = :id'
            ),
            {'id': process_id},
        )
        return {row.key: row for row in rows}


async def _seeded(engine):
    await run_migration(PREVIOUS)
    async with engine.begin() as connection:
        return await _seed_process(connection)


@pytest.mark.asyncio
async def test_processo_antigo_recebe_os_tipos_novos(migration_database):
    process_id = await _seeded(migration_database)

    await run_migration(REVISION)

    rows = await _activities(migration_database, process_id)
    assert rows['proposal_submission'].activity_type == 'submission'
    assert rows['triage_evaluation'].activity_type == 'triage'


@pytest.mark.asyncio
async def test_processo_antigo_continua_de_onde_estava(migration_database):
    process_id = await _seeded(migration_database)

    await run_migration(REVISION)

    rows = await _activities(migration_database, process_id)
    assert {
        key: (row.status, row.blocked_reason) for key, row in rows.items()
    } == {key: (status, reason) for key, status, reason in ACTIVITIES}
    # O motor escolhe o handler pelo tipo da instância.
    for row in rows.values():
        assert handler_for(row.activity_type) is not None


@pytest.mark.asyncio
async def test_outras_atividades_de_formulario_nao_mudam(migration_database):
    process_id = await _seeded(migration_database)

    await run_migration(REVISION)

    rows = await _activities(migration_database, process_id)
    assert rows['statistical_plan'].activity_type == 'form'


@pytest.mark.asyncio
async def test_downgrade_volta_para_form(migration_database):
    process_id = await _seeded(migration_database)
    await run_migration(REVISION)

    await run_downgrade(PREVIOUS)

    rows = await _activities(migration_database, process_id)
    assert {row.activity_type for row in rows.values()} == {'form'}


def test_is_the_single_head_after_the_previous():
    script = ScriptDirectory.from_config(Config('alembic.ini'))

    assert script.get_heads() == [REVISION]
    assert script.get_revision(REVISION).down_revision == PREVIOUS
