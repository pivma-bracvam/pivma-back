# ruff: noqa: F401, F811, I001
"""Migração da Spec 056: rótulos cegos e pareceres do Comitê ad hoc."""

from uuid import uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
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

PREVIOUS = '1843c029a03e'
REVISION = '64e10c070af7'
TABLES = {'blind_labels', 'adhoc_opinions'}


@pytest_asyncio.fixture
async def migration_database(secure_migration_database):
    await run_migration(REVISION)
    return secure_migration_database


async def _insert_label(engine, **overrides):
    params = {
        'id': uuid4(),
        'process_instance_id': uuid4(),
        'subject_type': 'laboratory',
        'subject_id': uuid4(),
        'number': 1,
        'deleted_at': None,
        **overrides,
    }
    await _execute(
        engine,
        'INSERT INTO blind_labels '
        '(id, process_instance_id, subject_type, subject_id, number, '
        'deleted_at) VALUES (:id, :process_instance_id, :subject_type, '
        ':subject_id, :number, :deleted_at)',
        params,
    )


async def _insert_opinion(engine, **overrides):
    params = {
        'id': uuid4(),
        'process_instance_id': uuid4(),
        'activity_run_id': uuid4(),
        'evaluator_user_id': uuid4(),
        'evaluator_number': 1,
        'status': 'DRAFT',
        'classification': None,
        'justification': None,
        'submitted_at': None,
        'deleted_at': None,
        **overrides,
    }
    await _execute(
        engine,
        'INSERT INTO adhoc_opinions '
        '(id, process_instance_id, activity_run_id, evaluator_user_id, '
        'evaluator_number, status, classification, justification, '
        'submitted_at, deleted_at) VALUES (:id, :process_instance_id, '
        ':activity_run_id, :evaluator_user_id, :evaluator_number, :status, '
        ':classification, :justification, :submitted_at, :deleted_at)',
        params,
    )


def test_is_the_single_head_after_the_previous():
    script = ScriptDirectory.from_config(Config('alembic.ini'))

    assert script.get_heads() == [REVISION]
    assert script.get_revision(REVISION).down_revision == PREVIOUS


@pytest.mark.asyncio
async def test_upgrade_creates_the_two_tables(migration_database):
    async with migration_database.connect() as connection:
        tables = await _tables(connection)
    assert TABLES <= tables


@pytest.mark.asyncio
async def test_valid_rows_are_accepted(migration_database):
    await _insert_label(migration_database, subject_type='substance')
    await _insert_opinion(migration_database)
    await _insert_opinion(
        migration_database,
        status='SUBMITTED',
        classification='needs_adjustments',
        justification='x' * 20_000,
        submitted_at='2026-12-10T10:00:00',
    )


@pytest.mark.asyncio
async def test_rejects_unknown_subject_type(migration_database):
    with pytest.raises(IntegrityError, match='ck_blind_labels_subject_type'):
        await _insert_label(migration_database, subject_type='person')


@pytest.mark.asyncio
async def test_rejects_label_number_zero(migration_database):
    with pytest.raises(IntegrityError, match='ck_blind_labels_number'):
        await _insert_label(migration_database, number=0)


@pytest.mark.asyncio
async def test_rejects_second_active_label_for_the_same_subject(
    migration_database,
):
    process_id, subject_id = uuid4(), uuid4()
    await _insert_label(
        migration_database,
        process_instance_id=process_id,
        subject_id=subject_id,
    )
    with pytest.raises(IntegrityError, match='uq_blind_labels_subject_active'):
        await _insert_label(
            migration_database,
            process_instance_id=process_id,
            subject_id=subject_id,
            number=2,
        )


@pytest.mark.asyncio
async def test_rejects_second_active_label_with_the_same_number(
    migration_database,
):
    process_id = uuid4()
    await _insert_label(migration_database, process_instance_id=process_id)
    with pytest.raises(IntegrityError, match='uq_blind_labels_number_active'):
        await _insert_label(migration_database, process_instance_id=process_id)


@pytest.mark.asyncio
async def test_accepts_label_repeated_after_a_deleted_one(migration_database):
    process_id, subject_id = uuid4(), uuid4()
    await _insert_label(
        migration_database,
        process_instance_id=process_id,
        subject_id=subject_id,
        deleted_at='2026-12-01T00:00:00',
    )
    await _insert_label(
        migration_database,
        process_instance_id=process_id,
        subject_id=subject_id,
    )


@pytest.mark.asyncio
async def test_rejects_unknown_opinion_status(migration_database):
    with pytest.raises(IntegrityError, match='ck_adhoc_opinions_status'):
        await _insert_opinion(migration_database, status='PUBLISHED')


@pytest.mark.asyncio
async def test_rejects_unknown_classification(migration_database):
    with pytest.raises(
        IntegrityError, match='ck_adhoc_opinions_classification'
    ):
        await _insert_opinion(migration_database, classification='neutral')


@pytest.mark.asyncio
async def test_rejects_justification_over_the_limit(migration_database):
    with pytest.raises(
        IntegrityError, match='ck_adhoc_opinions_justification_length'
    ):
        await _insert_opinion(migration_database, justification='x' * 20_001)


@pytest.mark.asyncio
async def test_rejects_evaluator_number_zero(migration_database):
    with pytest.raises(
        IntegrityError, match='ck_adhoc_opinions_evaluator_number'
    ):
        await _insert_opinion(migration_database, evaluator_number=0)


@pytest.mark.parametrize(
    'missing', ['classification', 'justification', 'submitted_at']
)
@pytest.mark.asyncio
async def test_rejects_submitted_opinion_without_a_required_field(
    migration_database, missing
):
    values = {
        'status': 'SUBMITTED',
        'classification': 'favorable',
        'justification': 'Dados consistentes.',
        'submitted_at': '2026-12-10T10:00:00',
        missing: None,
    }
    with pytest.raises(
        IntegrityError, match='ck_adhoc_opinions_submitted_complete'
    ):
        await _insert_opinion(migration_database, **values)


@pytest.mark.asyncio
async def test_rejects_second_active_opinion_of_the_evaluator_in_the_run(
    migration_database,
):
    run_id, user_id = uuid4(), uuid4()
    await _insert_opinion(
        migration_database, activity_run_id=run_id, evaluator_user_id=user_id
    )
    with pytest.raises(
        IntegrityError, match='uq_adhoc_opinions_run_evaluator_active'
    ):
        await _insert_opinion(
            migration_database,
            activity_run_id=run_id,
            evaluator_user_id=user_id,
            evaluator_number=2,
        )


@pytest.mark.asyncio
async def test_rejects_two_active_opinions_with_the_same_number(
    migration_database,
):
    run_id = uuid4()
    await _insert_opinion(migration_database, activity_run_id=run_id)
    with pytest.raises(
        IntegrityError, match='uq_adhoc_opinions_run_number_active'
    ):
        await _insert_opinion(migration_database, activity_run_id=run_id)


@pytest.mark.asyncio
async def test_accepts_opinion_repeated_after_a_deleted_one(
    migration_database,
):
    run_id, user_id = uuid4(), uuid4()
    await _insert_opinion(
        migration_database,
        activity_run_id=run_id,
        evaluator_user_id=user_id,
        deleted_at='2026-12-01T00:00:00',
    )
    await _insert_opinion(
        migration_database, activity_run_id=run_id, evaluator_user_id=user_id
    )


def _adhoc_diffs(connection):
    """Diferenças do autogenerate que tocam as duas tabelas novas."""
    context = MigrationContext.configure(connection)
    diffs = compare_metadata(context, table_registry.metadata)
    return [
        diff
        for diff in _flatten(diffs)
        if any(table in repr(diff) for table in TABLES)
    ]


@pytest.mark.asyncio
async def test_models_match_the_migration(migration_database):
    # Colunas, tipos, nulidade, índices e chaves estrangeiras dos modelos
    # iguais aos da migração. O autogenerate não compara CHECK, que os
    # testes acima conferem pelo comportamento.
    async with migration_database.connect() as connection:
        diffs = await connection.run_sync(_adhoc_diffs)

    assert diffs == []


@pytest.mark.asyncio
async def test_downgrade_removes_the_two_tables(migration_database):
    await run_downgrade(PREVIOUS)

    async with migration_database.connect() as connection:
        tables = await _tables(connection)
    assert not TABLES & tables
