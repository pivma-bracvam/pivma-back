# ruff: noqa: F401, F811
"""Migração da Spec 051: as concessões copiadas saem das atividades.

O upgrade remove `view_roles` e `edit_roles` de `activity_instances`. O
downgrade as recria, preenchidas por chave de atividade com a primeira
versão da matriz de acesso; chave desconhecida fica sem concessão.
"""

from uuid import uuid4

import pytest
import sqlalchemy as sa

from tests.integration.migrations.test_process_lifecycle_migration import (
    _insert,  # noqa: PLC2701
    _seed_template,  # noqa: PLC2701
)
from tests.integration.migrations.test_secure_user_registration import (
    migration_database,
    run_downgrade,
    run_migration,
)

PREVIOUS = 'e2f4a6c8b0d1'
REVISION = 'f3b5d7e9a1c4'
COLUMNS = {'view_roles', 'edit_roles'}


async def _seed_activities(engine) -> dict[str, object]:
    """Processo antigo com duas atividades da matriz e uma desconhecida,
    com as concessões copiadas."""
    await run_migration(PREVIOUS)
    async with engine.begin() as connection:
        version_id = await _seed_template(connection)
        process_id, phase_id = uuid4(), uuid4()
        await _insert(
            connection,
            'process_instances',
            id=process_id,
            template_version_id=version_id,
            code=f'VAL-{process_id.hex[:12]}',
            title='Legado',
            status='OPEN',
        )
        await _insert(
            connection,
            'phases',
            id=phase_id,
            process_instance_id=process_id,
            key='phase_1',
            name='Fase 1',
            order_index=1,
            status='IN_PROGRESS',
        )
        activities = {}
        for key in ('triage_evaluation', 'sample_receipt', 'legacy_step'):
            activities[key] = uuid4()
            await _insert(
                connection,
                'activity_instances',
                id=activities[key],
                process_instance_id=process_id,
                phase_id=phase_id,
                key=key,
                name=key,
                order_index=1,
                status='IN_PROGRESS',
                activity_type='form',
                view_roles=['admin'],
                edit_roles=['admin'],
            )
    return activities


async def _columns(engine) -> set[str]:
    async with engine.connect() as connection:
        rows = await connection.execute(
            sa.text(
                'SELECT column_name FROM information_schema.columns '
                "WHERE table_name = 'activity_instances'"
            )
        )
        return {row.column_name for row in rows}


async def _grants(engine, activity_id):
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                sa.text(
                    'SELECT view_roles, edit_roles FROM activity_instances '
                    'WHERE id = :id'
                ),
                {'id': activity_id},
            )
        ).one()
    return row.view_roles, row.edit_roles


@pytest.mark.asyncio
async def test_upgrade_removes_the_copied_grants(migration_database):
    await _seed_activities(migration_database)

    await run_migration(REVISION)

    columns = await _columns(migration_database)
    assert 'key' in columns
    assert not COLUMNS & columns


@pytest.mark.asyncio
async def test_downgrade_restores_the_first_matrix_version(
    migration_database,
):
    activities = await _seed_activities(migration_database)
    await run_migration(REVISION)

    await run_downgrade(PREVIOUS)

    assert await _grants(
        migration_database, activities['triage_evaluation']
    ) == (['admin', 'bracvam', 'proponent'], ['bracvam'])
    assert await _grants(migration_database, activities['sample_receipt']) == (
        ['admin', 'bracvam', 'participating_laboratory'],
        ['participating_laboratory'],
    )


@pytest.mark.asyncio
async def test_downgrade_leaves_unknown_activity_without_grant(
    migration_database,
):
    activities = await _seed_activities(migration_database)
    await run_migration(REVISION)

    await run_downgrade(PREVIOUS)

    assert await _grants(migration_database, activities['legacy_step']) == (
        [],
        [],
    )
