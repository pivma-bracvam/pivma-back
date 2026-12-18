"""Sincronização entre o banco migrado e a metadata do SQLAlchemy (#112)."""

import asyncio

import pytest
from alembic import command
from alembic.autogenerate import api
from alembic.config import Config
from alembic.migration import MigrationContext

from pivma.infra.db import models  # noqa: F401 - preenche a metadata
from pivma.infra.db.base import table_registry
from tests.integration.migrations.test_secure_user_registration import (
    migration_database,  # noqa: F401 - fixture pytest
    run_downgrade,
    run_migration,
)

PREVIOUS = '4a2877dc4c45'
REVISION = '8f2c1a4d9b73'
EXPECTED_AUDIT_FK_DIFFS = 117


def _compare_schema(connection):
    context = MigrationContext.configure(connection)
    return api.compare_metadata(context, table_registry.metadata)


@pytest.mark.asyncio
async def test_migrated_schema_matches_sqlalchemy_metadata(
    migration_database,  # noqa: F811 - fixture importada
):
    await run_migration('head')

    await asyncio.to_thread(command.check, Config('alembic.ini'))

    async with migration_database.connect() as connection:
        diffs = await connection.run_sync(_compare_schema)

    assert diffs == []


@pytest.mark.asyncio
async def test_audit_fks_migration_upgrade_and_downgrade(
    migration_database,  # noqa: F811 - fixture importada
):
    await run_migration(PREVIOUS)

    async with migration_database.connect() as connection:
        before_diffs = await connection.run_sync(_compare_schema)

    assert len(before_diffs) == EXPECTED_AUDIT_FK_DIFFS
    assert all(diff[0] == 'add_fk' for diff in before_diffs)

    await run_migration(REVISION)
    await asyncio.to_thread(command.check, Config('alembic.ini'))

    await run_downgrade(PREVIOUS)

    async with migration_database.connect() as connection:
        after_downgrade_diffs = await connection.run_sync(_compare_schema)

    assert len(after_downgrade_diffs) == EXPECTED_AUDIT_FK_DIFFS
    assert all(diff[0] == 'add_fk' for diff in after_downgrade_diffs)

    await run_migration('head')
    await asyncio.to_thread(command.check, Config('alembic.ini'))
