# ruff: noqa: F401, F811, I001
"""Migração da Spec 058: preferências de notificação."""

from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.exc import IntegrityError

from pivma.core.database.models import table_registry

from tests.integration.migrations.test_bench_closure_migration import (
    _execute,
    _flatten,
)
from tests.integration.migrations.test_sample_receipt_migration import (
    _tables,
)
from tests.integration.migrations.test_secure_user_registration import (
    migration_database as secure_migration_database,
    run_downgrade,
    run_migration,
)

PREVIOUS = '7c2e5a91d4b8'
REVISION = 'b41f6d2c9e07'
TABLE = 'notification_preferences'


@pytest_asyncio.fixture
async def migration_database(secure_migration_database):
    await run_migration(REVISION)
    return secure_migration_database


async def _insert(engine, **overrides):
    params = {
        'id': uuid4(),
        'user_id': uuid4(),
        'category': 'tasks',
        'enabled': False,
        **overrides,
    }
    columns = ', '.join(params)
    values = ', '.join(f':{name}' for name in params)
    await _execute(
        engine, f'INSERT INTO {TABLE} ({columns}) VALUES ({values})', params
    )


def _diffs(connection):
    context = MigrationContext.configure(connection)
    diffs = compare_metadata(context, table_registry.metadata)
    return [diff for diff in _flatten(diffs) if TABLE in repr(diff)]


def test_is_the_single_head_after_the_previous():
    script = ScriptDirectory.from_config(Config('alembic.ini'))

    assert script.get_heads() == [REVISION]
    assert script.get_revision(REVISION).down_revision == PREVIOUS


@pytest.mark.asyncio
async def test_upgrade_creates_the_table_of_the_model(migration_database):
    async with migration_database.connect() as connection:
        tables = await _tables(connection)
        diffs = await connection.run_sync(_diffs)

    assert TABLE in tables
    assert diffs == []


@pytest.mark.asyncio
async def test_downgrade_removes_the_table(migration_database):
    await run_downgrade(PREVIOUS)

    async with migration_database.connect() as connection:
        assert TABLE not in await _tables(connection)


@pytest.mark.parametrize('category', ['tasks', 'progress', 'bench'])
@pytest.mark.asyncio
async def test_accepts_optional_category(migration_database, category):
    await _insert(migration_database, category=category)


@pytest.mark.parametrize('category', ['assignments', 'invented'])
@pytest.mark.asyncio
async def test_rejects_other_category(migration_database, category):
    with pytest.raises(
        IntegrityError, match='ck_notification_preferences_category'
    ):
        await _insert(migration_database, category=category)


@pytest.mark.asyncio
async def test_rejects_the_second_active_row(migration_database):
    user_id = uuid4()
    await _insert(migration_database, user_id=user_id)

    with pytest.raises(
        IntegrityError, match='uq_notification_preferences_active'
    ):
        await _insert(migration_database, user_id=user_id)


@pytest.mark.asyncio
async def test_accepts_a_row_after_a_deleted_one(migration_database):
    user_id = uuid4()
    await _insert(
        migration_database, user_id=user_id, deleted_at='2026-12-11T10:00:00'
    )

    await _insert(migration_database, user_id=user_id)
