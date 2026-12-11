# ruff: noqa: F401, F811, I001
"""Migração da Spec 057: consolidação, esclarecimentos e deliberação."""

from uuid import uuid4

import pytest
import pytest_asyncio
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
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

PREVIOUS = '64e10c070af7'
REVISION = '7c2e5a91d4b8'
TABLES = {
    'technical_consolidations',
    'clarification_requests',
    'final_deliberations',
}
NOW = '2026-12-10T10:00:00'


@pytest_asyncio.fixture
async def migration_database(secure_migration_database):
    await run_migration(REVISION)
    return secure_migration_database


async def _insert(engine, table, params):
    columns = ', '.join(params)
    values = ', '.join(f':{name}' for name in params)
    await _execute(
        engine, f'INSERT INTO {table} ({columns}) VALUES ({values})', params
    )


async def _insert_consolidation(engine, **overrides):
    await _insert(
        engine,
        'technical_consolidations',
        {
            'id': uuid4(),
            'process_instance_id': uuid4(),
            'activity_run_id': uuid4(),
            'status': 'DRAFT',
            **overrides,
        },
    )


async def _insert_clarification(engine, **overrides):
    await _insert(
        engine,
        'clarification_requests',
        {
            'id': uuid4(),
            'process_instance_id': uuid4(),
            'activity_run_id': uuid4(),
            'recipient_user_id': uuid4(),
            'message': 'Qual foi o lote?',
            **overrides,
        },
    )


async def _insert_deliberation(engine, **overrides):
    await _insert(
        engine,
        'final_deliberations',
        {
            'id': uuid4(),
            'process_instance_id': uuid4(),
            'activity_run_id': uuid4(),
            'verdict': 'validated',
            'justification': 'Dados consistentes.',
            'recommendations': 'Adotar o método.',
            'report_artifact_id': uuid4(),
            'decided_by': uuid4(),
            'decided_at': NOW,
            **overrides,
        },
    )


def test_is_the_single_head_after_the_previous():
    script = ScriptDirectory.from_config(Config('alembic.ini'))

    assert script.get_heads() == [REVISION]
    assert script.get_revision(REVISION).down_revision == PREVIOUS


def _conclusion_diffs(connection):
    context = MigrationContext.configure(connection)
    diffs = compare_metadata(context, table_registry.metadata)
    return [
        diff
        for diff in _flatten(diffs)
        if any(table in repr(diff) for table in TABLES)
    ]


@pytest.mark.asyncio
async def test_upgrade_creates_the_tables_of_the_models(migration_database):
    async with migration_database.connect() as connection:
        tables = await _tables(connection)
        diffs = await connection.run_sync(_conclusion_diffs)

    assert TABLES <= tables
    assert diffs == []


@pytest.mark.asyncio
async def test_downgrade_removes_the_three_tables(migration_database):
    await run_downgrade(PREVIOUS)

    async with migration_database.connect() as connection:
        tables = await _tables(connection)
    assert not TABLES & tables


@pytest.mark.parametrize(
    ('insert', 'values', 'constraint'),
    [
        (
            _insert_consolidation,
            {'status': 'PUBLISHED'},
            'ck_technical_consolidations_status',
        ),
        (
            _insert_deliberation,
            {'verdict': 'approved'},
            'ck_final_deliberations_verdict',
        ),
    ],
)
@pytest.mark.asyncio
async def test_rejects_value_out_of_the_list(
    migration_database, insert, values, constraint
):
    with pytest.raises(IntegrityError, match=constraint):
        await insert(migration_database, **values)


@pytest.mark.parametrize(
    'missing', ['divergences', 'limitations', 'submitted_at']
)
@pytest.mark.asyncio
async def test_rejects_submitted_consolidation_without_a_required_field(
    migration_database, missing
):
    values = {
        'status': 'SUBMITTED',
        'divergences': 'Nenhuma.',
        'limitations': 'Poucas réplicas.',
        'submitted_at': NOW,
        missing: None,
    }
    with pytest.raises(
        IntegrityError, match='ck_technical_consolidations_submitted_complete'
    ):
        await _insert_consolidation(migration_database, **values)


@pytest.mark.parametrize(
    'values',
    [{'answer': 'Lote 7.'}, {'answered_at': NOW}],
    ids=['answer_without_date', 'date_without_answer'],
)
@pytest.mark.asyncio
async def test_rejects_half_answered_clarification(migration_database, values):
    with pytest.raises(
        IntegrityError, match='ck_clarification_requests_answer_complete'
    ):
        await _insert_clarification(migration_database, **values)


SINGLE_ACTIVE = [
    (
        _insert_consolidation,
        'activity_run_id',
        'uq_technical_consolidations_run_active',
    ),
    (
        _insert_deliberation,
        'process_instance_id',
        'uq_final_deliberations_process_active',
    ),
]


@pytest.mark.parametrize(('insert', 'owner', 'index'), SINGLE_ACTIVE)
@pytest.mark.asyncio
async def test_rejects_the_second_active_row(
    migration_database, insert, owner, index
):
    owner_id = uuid4()
    await insert(migration_database, **{owner: owner_id})
    with pytest.raises(IntegrityError, match=index):
        await insert(migration_database, **{owner: owner_id})


@pytest.mark.parametrize(('insert', 'owner', 'index'), SINGLE_ACTIVE)
@pytest.mark.asyncio
async def test_accepts_a_row_after_a_deleted_one(
    migration_database, insert, owner, index
):
    owner_id = uuid4()
    await insert(migration_database, **{owner: owner_id, 'deleted_at': NOW})
    await insert(migration_database, **{owner: owner_id})


@pytest.mark.asyncio
async def test_method_is_born_unpublished(migration_database):
    await _insert_deliberation(migration_database)

    async with migration_database.connect() as connection:
        published = await connection.scalar(
            text('SELECT is_public FROM final_deliberations')
        )
    assert published is False
