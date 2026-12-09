# ruff: noqa: F401, F811, I001
"""Migração da Spec 055: resultados e destinação das amostras."""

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

from tests.integration.migrations.test_sample_receipt_migration import (
    _tables,
)
from tests.integration.migrations.test_secure_user_registration import (
    migration_database as secure_migration_database,
    run_downgrade,
    run_migration,
)

PREVIOUS = 'b4d6f8a0c2e5'
REVISION = '1843c029a03e'
TABLES = {
    'laboratory_result_submissions',
    'sample_disposals',
    'sample_disposal_items',
}


@pytest_asyncio.fixture
async def migration_database(secure_migration_database):
    await run_migration(REVISION)
    return secure_migration_database


async def _execute(engine, sql, params):
    # Só as restrições das tabelas novas interessam aqui. Em modo réplica o
    # PostgreSQL não dispara os gatilhos de chave estrangeira, e os
    # identificadores podem ser inventados; CHECK e índice único continuam
    # valendo.
    async with engine.begin() as connection:
        await connection.execute(
            sa.text("SET LOCAL session_replication_role = 'replica'")
        )
        await connection.execute(sa.text(sql), params)


def _submission(**overrides):
    return {
        'id': uuid4(),
        'process_instance_id': uuid4(),
        'activity_run_id': uuid4(),
        'laboratory_id': uuid4(),
        'artifact_id': uuid4(),
        'file_format': 'csv',
        'status': 'DRAFT',
        **overrides,
    }


async def _insert_submission(engine, **overrides):
    await _execute(
        engine,
        'INSERT INTO laboratory_result_submissions '
        '(id, process_instance_id, activity_run_id, laboratory_id, '
        'artifact_id, file_format, row_count, error_count, rows, errors, '
        'status) VALUES (:id, :process_instance_id, :activity_run_id, '
        ":laboratory_id, :artifact_id, :file_format, 0, 0, '[]'::jsonb, "
        "'[]'::jsonb, :status)",
        _submission(**overrides),
    )


async def _insert_disposal(engine, **overrides):
    params = {
        'id': uuid4(),
        'process_instance_id': uuid4(),
        'activity_run_id': uuid4(),
        'laboratory_id': uuid4(),
        **overrides,
    }
    await _execute(
        engine,
        'INSERT INTO sample_disposals '
        '(id, process_instance_id, activity_run_id, laboratory_id, '
        'term_version, term_text, term_accepted_at) VALUES '
        '(:id, :process_instance_id, :activity_run_id, :laboratory_id, '
        "1, 'Termo', now())",
        params,
    )
    return params['id']


async def _insert_item(engine, **overrides):
    params = {
        'id': uuid4(),
        'disposal_id': uuid4(),
        'blind_sample_code_id': uuid4(),
        'received': '5',
        'consumed': '3',
        'disposed': '2',
        'unit': 'mL',
        'method': 'incineration',
        'tracking_code': None,
        **overrides,
    }
    await _execute(
        engine,
        'INSERT INTO sample_disposal_items '
        '(id, disposal_id, blind_sample_code_id, received_quantity, '
        'consumed_quantity, disposed_quantity, unit, method, '
        'tracking_code) VALUES (:id, :disposal_id, :blind_sample_code_id, '
        'CAST(:received AS numeric), CAST(:consumed AS numeric), '
        'CAST(:disposed AS numeric), :unit, :method, :tracking_code)',
        params,
    )


def test_follows_the_previous_revision():
    # A Spec 056 acrescentou a head seguinte; a ordem desta continua.
    script = ScriptDirectory.from_config(Config('alembic.ini'))

    assert script.get_revision(REVISION).down_revision == PREVIOUS


@pytest.mark.asyncio
async def test_upgrade_creates_the_three_tables(migration_database):
    async with migration_database.connect() as connection:
        tables = await _tables(connection)
        indexdef = await connection.scalar(
            sa.text(
                'SELECT indexdef FROM pg_indexes '
                "WHERE indexname = 'uq_result_submissions_run_active'"
            )
        )
    assert TABLES <= tables
    assert 'UNIQUE' in indexdef
    assert 'WHERE (deleted_at IS NULL)' in indexdef


@pytest.mark.asyncio
async def test_valid_rows_are_accepted(migration_database):
    await _insert_submission(migration_database)
    await _insert_item(
        migration_database, method='return', tracking_code='BR1'
    )
    # Código de rastreio é opcional fora da devolução.
    await _insert_item(
        migration_database, method='autoclaving', tracking_code='X1'
    )


@pytest.mark.asyncio
async def test_rejects_unknown_submission_status(migration_database):
    with pytest.raises(IntegrityError, match='ck_result_submissions'):
        await _insert_submission(migration_database, status='PUBLISHED')


@pytest.mark.asyncio
async def test_rejects_unknown_file_format(migration_database):
    with pytest.raises(IntegrityError, match='file_format'):
        await _insert_submission(migration_database, file_format='xls')


@pytest.mark.asyncio
async def test_rejects_second_active_submission_on_the_same_run(
    migration_database,
):
    run_id = uuid4()
    await _insert_submission(migration_database, activity_run_id=run_id)
    with pytest.raises(IntegrityError, match='run_active'):
        await _insert_submission(migration_database, activity_run_id=run_id)


@pytest.mark.asyncio
async def test_rejects_second_active_disposal_on_the_same_run(
    migration_database,
):
    run_id = uuid4()
    await _insert_disposal(migration_database, activity_run_id=run_id)
    with pytest.raises(IntegrityError, match='run_active'):
        await _insert_disposal(migration_database, activity_run_id=run_id)


@pytest.mark.asyncio
async def test_rejects_negative_quantity(migration_database):
    with pytest.raises(IntegrityError, match='consumed'):
        await _insert_item(
            migration_database, received='1', consumed='-1', disposed='2'
        )


@pytest.mark.asyncio
async def test_rejects_unknown_method(migration_database):
    with pytest.raises(IntegrityError, match='items_method'):
        await _insert_item(migration_database, method='landfill')


@pytest.mark.asyncio
async def test_rejects_return_without_tracking_code(migration_database):
    with pytest.raises(IntegrityError, match='tracking_code'):
        await _insert_item(migration_database, method='return')


@pytest.mark.asyncio
async def test_rejects_item_out_of_balance(migration_database):
    with pytest.raises(IntegrityError, match='items_balance'):
        await _insert_item(
            migration_database, received='5', consumed='3', disposed='1'
        )


@pytest.mark.asyncio
async def test_rejects_blank_unit(migration_database):
    # A API já recusa a unidade vazia; o CHECK protege o banco de escrita
    # fora dela.
    with pytest.raises(IntegrityError, match='items_unit'):
        await _insert_item(migration_database, unit='   ')


def _bench_closure_diffs(connection):
    """Diferenças do autogenerate que tocam as três tabelas novas."""
    context = MigrationContext.configure(connection)
    diffs = compare_metadata(context, table_registry.metadata)
    return [
        diff
        for diff in _flatten(diffs)
        if any(table in repr(diff) for table in TABLES)
    ]


def _flatten(diffs):
    # O autogenerate agrupa as mudanças de coluna numa lista por coluna.
    for diff in diffs:
        if isinstance(diff, list):
            yield from diff
        else:
            yield diff


@pytest.mark.asyncio
async def test_models_match_the_migration(migration_database):
    # Colunas, tipos, nulidade, índices, únicos e chaves estrangeiras dos
    # modelos iguais aos da migração. O autogenerate não compara CHECK, que
    # os testes acima conferem pelo comportamento.
    async with migration_database.connect() as connection:
        diffs = await connection.run_sync(_bench_closure_diffs)

    assert diffs == []


@pytest.mark.asyncio
async def test_downgrade_removes_the_three_tables(migration_database):
    await run_downgrade(PREVIOUS)

    async with migration_database.connect() as connection:
        tables = await _tables(connection)
    assert not TABLES & tables
