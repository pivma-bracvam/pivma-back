# ruff: noqa: F401, F811, I001
"""Migração M2 da Spec 059: `CHECK` nas colunas de status.

Depois da M2, o banco recusa um status fora do conjunto da tabela, e os
status que eram gravados em minúsculas passam para maiúsculas. O
`downgrade` remove os `CHECK`.
"""

from datetime import datetime
from uuid import uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.exc import IntegrityError

from tests.integration.migrations.test_process_lifecycle_migration import (
    _insert,
    _seed_template,
)
from tests.integration.migrations.test_secure_user_registration import (
    migration_database as secure_migration_database,
    run_downgrade,
    run_migration,
)

PREVIOUS = 'bf762a75de2d'
REVISION = '4a2877dc4c45'


@pytest_asyncio.fixture
async def migration_database(secure_migration_database):
    return secure_migration_database


async def _seed_process(connection):
    process_id = uuid4()
    await _insert(
        connection,
        'process_instances',
        id=process_id,
        template_version_id=await _seed_template(connection),
        code=f'VAL-{process_id.hex[:12]}',
        title='Processo da M2',
        status='OPEN',
    )
    return process_id


async def _insert_phase(engine, process_id, status):
    async with engine.begin() as connection:
        await _insert(
            connection,
            'phases',
            id=uuid4(),
            process_instance_id=process_id,
            key=f'phase_{uuid4().hex[:8]}',
            name='Fase',
            order_index=1,
            status=status,
        )


async def _seeded(engine):
    await run_migration(PREVIOUS)
    async with engine.begin() as connection:
        return await _seed_process(connection)


@pytest.mark.asyncio
async def test_status_fora_do_conjunto_e_recusado(migration_database):
    process_id = await _seeded(migration_database)

    await run_migration(REVISION)

    with pytest.raises(IntegrityError, match='ck_phases_status'):
        await _insert_phase(migration_database, process_id, 'DONE')


@pytest.mark.asyncio
async def test_status_do_conjunto_e_aceito(migration_database):
    process_id = await _seeded(migration_database)

    await run_migration(REVISION)

    await _insert_phase(migration_database, process_id, 'NOT_STARTED')


@pytest.mark.asyncio
async def test_notificacao_antiga_passa_para_maiusculas(migration_database):
    await run_migration(PREVIOUS)
    notification_id = uuid4()
    now = datetime(2026, 1, 1)
    async with migration_database.begin() as connection:
        await _insert(
            connection,
            'notifications',
            id=notification_id,
            kind='invite',
            channel='email',
            recipient='pessoa@example.com',
            next_attempt_at=now,
            requested_at=now,
            status='pending',
            attempts=0,
        )

    await run_migration(REVISION)

    async with migration_database.connect() as connection:
        status = await connection.scalar(
            sa.text('SELECT status FROM notifications WHERE id = :id'),
            {'id': notification_id},
        )
    assert status == 'PENDING'


@pytest.mark.asyncio
async def test_downgrade_remove_os_checks(migration_database):
    process_id = await _seeded(migration_database)
    await run_migration(REVISION)

    await run_downgrade(PREVIOUS)

    await _insert_phase(migration_database, process_id, 'DONE')


def test_is_the_single_head_after_the_previous():
    script = ScriptDirectory.from_config(Config('alembic.ini'))

    assert script.get_heads() == [REVISION]
    assert script.get_revision(REVISION).down_revision == PREVIOUS
