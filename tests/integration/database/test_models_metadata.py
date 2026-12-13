# ruff: noqa: F401, F811
"""Spec 059, US2 - os modelos descrevem o banco criado pelas migrações.

O banco migrado já tinha diferenças antes da spec (issue #112). O teste as
fixa: nenhuma mudança nos modelos pode acrescentar outra. Quem resolver a
issue esvazia `KNOWN_COLUMN_TYPES` e zera `KNOWN_AUDIT_KEYS`.
"""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from pivma.infra.db.base import table_registry
from tests.integration.migrations.test_secure_user_registration import (
    migration_database,
    run_migration,
)

AUDIT_COLUMNS = {'created_by', 'updated_by', 'deleted_by'}
KNOWN_AUDIT_KEYS = 117
KNOWN_COLUMN_TYPES = {
    ('activity_runs', 'started_at'),
    ('activity_runs', 'completed_at'),
    ('assignments', 'assigned_at'),
    ('assignments', 'revoked_at'),
    ('audit_events', 'occurred_at'),
    ('conflict_interest_declarations', 'declared_at'),
    ('decisions', 'decided_at'),
    ('field_reviews', 'reviewed_at'),
    ('form_instances', 'submitted_at'),
    ('process_instances', 'started_at'),
    ('process_instances', 'closed_at'),
    ('tasks', 'due_date'),
    ('tasks', 'completed_at'),
}


def _differences(connection):
    context = MigrationContext.configure(connection)
    for diff in compare_metadata(context, table_registry.metadata):
        # O autogenerate agrupa as mudanças de coluna numa lista por coluna.
        yield from diff if isinstance(diff, list) else [diff]


def _is_missing_audit_key(diff):
    return diff[0] == 'add_fk' and set(diff[1].column_keys) <= AUDIT_COLUMNS


@pytest.mark.asyncio
async def test_models_add_no_difference_to_the_migrated_database(
    migration_database,
):
    await run_migration('head')

    async with migration_database.connect() as connection:
        diffs = await connection.run_sync(lambda c: list(_differences(c)))

    audit_keys = [diff for diff in diffs if _is_missing_audit_key(diff)]
    column_types = {
        (diff[2], diff[3]) for diff in diffs if diff[0] == 'modify_type'
    }
    others = [
        diff
        for diff in diffs
        if diff[0] != 'modify_type' and not _is_missing_audit_key(diff)
    ]

    assert others == []
    assert column_types == KNOWN_COLUMN_TYPES
    assert len(audit_keys) == KNOWN_AUDIT_KEYS
