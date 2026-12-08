# ruff: noqa: F401, F811
"""Migração da Spec 052: um cargo ativo por pessoa em cada processo.

Jornada do operador (Spec 052, US5). Quem aplica as migrações numa base que
já tem pessoa com dois cargos ativos no mesmo processo vê a migração falhar
com a lista dos conflitos (processo, usuário e cargos, sem dado pessoal) e a
base continua na revisão anterior. Depois de resolver o acúmulo, a migração
conclui e o índice único passa a cobrir (processo, usuário).

Os testes focados cobrem a lista com vários conflitos, a base sem acúmulo
com designações revogadas ou excluídas, o downgrade e a head única.
"""

from datetime import datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

from pivma.core.database.models import table_registry
from tests.integration.migrations.test_process_lifecycle_migration import (
    _insert,  # noqa: PLC2701
)
from tests.integration.migrations.test_secure_user_registration import (
    migration_database,
    run_downgrade,
    run_migration,
)

PREVIOUS = 'f3b5d7e9a1c4'
REVISION = 'b4d6f8a0c2e5'
INDEX = 'uq_assignments_active'
ACTIVE_FILTER = 'WHERE ((revoked_at IS NULL) AND (deleted_at IS NULL))'


async def _seed_user(connection, name):
    user_id = uuid4()
    await _insert(
        connection,
        'users',
        id=user_id,
        username=f'{name}-{user_id.hex[:8]}',
        email=f'{name}-{user_id.hex[:8]}@example.com',
        password_hash='legacy-hash',
        full_name=f'Pessoa {name}',
    )
    return user_id


async def _seed_process(connection):
    template_id, version_id, process_id = uuid4(), uuid4(), uuid4()
    await _insert(
        connection,
        'process_templates',
        id=template_id,
        key=f'legacy_{template_id.hex[:8]}',
        name='Legado',
        is_active=True,
    )
    await connection.execute(
        sa.text(
            'INSERT INTO process_template_versions '
            '(id, template_id, version_number, definition_payload, '
            "is_published) VALUES (:id, :template_id, 1, '{}'::jsonb, true)"
        ),
        {'id': version_id, 'template_id': template_id},
    )
    await _insert(
        connection,
        'process_instances',
        id=process_id,
        template_version_id=version_id,
        code=f'VAL-{process_id.hex[:12]}',
        title='Legado',
        status='OPEN',
    )
    return process_id


async def _seed_assignment(  # noqa: PLR0913
    connection,
    process_id,
    user_id,
    role_key,
    *,
    revoked_at=None,
    deleted_at=None,
):
    assignment_id = uuid4()
    await _insert(
        connection,
        'assignments',
        id=assignment_id,
        process_instance_id=process_id,
        user_id=user_id,
        role_key=role_key,
        assigned_by=user_id,
        revoked_at=revoked_at,
        deleted_at=deleted_at,
    )
    return assignment_id


async def _indexdef(engine):
    async with engine.connect() as connection:
        return await connection.scalar(
            sa.text(
                'SELECT indexdef FROM pg_indexes '
                "WHERE tablename = 'assignments' AND indexname = :name"
            ),
            {'name': INDEX},
        )


async def _current_revision(engine):
    async with engine.connect() as connection:
        return await connection.scalar(
            sa.text('SELECT version_num FROM alembic_version')
        )


async def _seed_accumulation(engine):
    """Base na revisão anterior com a mesma pessoa em dois cargos ativos."""
    await run_migration(PREVIOUS)
    async with engine.begin() as connection:
        process_id = await _seed_process(connection)
        user_id = await _seed_user(connection, 'acumulo')
        sponsor_id = await _seed_assignment(
            connection, process_id, user_id, 'sponsor'
        )
        await _seed_assignment(connection, process_id, user_id, 'collaborator')
    return process_id, user_id, sponsor_id


@pytest.mark.asyncio
async def test_operador_resolve_acumulo_e_migra(migration_database):
    # 1. A base está na revisão anterior.
    # 2. Uma pessoa tem dois cargos ativos no mesmo processo.
    process_id, user_id, sponsor_id = await _seed_accumulation(
        migration_database
    )

    # 3. A migração falha e lista o conflito.
    with pytest.raises(RuntimeError) as failure:
        await run_migration('head')
    assert (
        f'process={process_id} user={user_id} roles=collaborator,sponsor'
        in str(failure.value)
    )

    # 4. Nada mudou: revisão anterior e índice de três colunas.
    assert await _current_revision(migration_database) == PREVIOUS
    assert '(process_instance_id, user_id, role_key)' in await _indexdef(
        migration_database
    )

    # 5. O operador resolve o acúmulo excluindo uma das designações.
    async with migration_database.begin() as connection:
        await connection.execute(
            sa.text(
                'UPDATE assignments SET deleted_at = now() WHERE id = :id'
            ),
            {'id': sponsor_id},
        )

    # 6. A migração conclui. Ela não é mais a head (Spec 055), por isso o
    #    alvo é a própria revisão.
    await run_migration(REVISION)
    assert await _current_revision(migration_database) == REVISION


@pytest.mark.asyncio
async def test_falha_nao_expoe_dado_pessoal(migration_database):
    await _seed_accumulation(migration_database)
    async with migration_database.connect() as connection:
        user = (
            await connection.execute(
                sa.text('SELECT username, email, full_name FROM users')
            )
        ).one()

    with pytest.raises(RuntimeError) as failure:
        await run_migration('head')

    message = str(failure.value)
    assert user.username not in message
    assert user.email not in message
    assert user.full_name not in message


@pytest.mark.asyncio
async def test_falha_lista_todos_os_conflitos_em_ordem(migration_database):
    await run_migration(PREVIOUS)
    async with migration_database.begin() as connection:
        processes = [await _seed_process(connection) for _ in range(2)]
        users = [await _seed_user(connection, f'u{i}') for i in range(2)]
        conflicts = sorted(
            [(processes[0], users[0]), (processes[1], users[1])],
            key=lambda pair: (str(pair[0]), str(pair[1])),
        )
        for process_id, user_id in conflicts:
            await _seed_assignment(connection, process_id, user_id, 'sponsor')
            await _seed_assignment(
                connection, process_id, user_id, 'statistician'
            )

    with pytest.raises(RuntimeError) as failure:
        await run_migration('head')

    lines = [
        line
        for line in str(failure.value).splitlines()
        if line.startswith('process=')
    ]
    assert lines == [
        f'process={process_id} user={user_id} roles=sponsor,statistician'
        for process_id, user_id in conflicts
    ]


@pytest.mark.asyncio
async def test_base_sem_acumulo_migra_sem_alterar_designacoes(
    migration_database,
):
    await run_migration(PREVIOUS)
    async with migration_database.begin() as connection:
        process_id = await _seed_process(connection)
        user_id = await _seed_user(connection, 'troca')
        await _seed_assignment(
            connection,
            process_id,
            user_id,
            'sponsor',
            revoked_at=datetime(2026, 11, 1),
        )
        await _seed_assignment(
            connection,
            process_id,
            user_id,
            'collaborator',
            deleted_at=datetime(2026, 11, 2),
        )
        await _seed_assignment(connection, process_id, user_id, 'statistician')
    query = sa.text(
        'SELECT id, role_key, revoked_at, deleted_at FROM assignments '
        'ORDER BY id'
    )
    async with migration_database.connect() as connection:
        before = (await connection.execute(query)).all()

    await run_migration('head')

    async with migration_database.connect() as connection:
        assert (await connection.execute(query)).all() == before
    indexdef = await _indexdef(migration_database)
    assert 'CREATE UNIQUE INDEX' in indexdef
    assert '(process_instance_id, user_id)' in indexdef
    assert indexdef.endswith(ACTIVE_FILTER)


@pytest.mark.asyncio
async def test_downgrade_restaura_indice_por_cargo(migration_database):
    await run_migration(PREVIOUS)
    async with migration_database.begin() as connection:
        process_id = await _seed_process(connection)
        user_id = await _seed_user(connection, 'volta')
        assignment_id = await _seed_assignment(
            connection, process_id, user_id, 'sponsor'
        )
    await run_migration('head')

    await run_downgrade(PREVIOUS)

    indexdef = await _indexdef(migration_database)
    assert 'CREATE UNIQUE INDEX' in indexdef
    assert '(process_instance_id, user_id, role_key)' in indexdef
    assert indexdef.endswith(ACTIVE_FILTER)
    async with migration_database.connect() as connection:
        assert (
            await connection.scalar(
                sa.text('SELECT role_key FROM assignments WHERE id = :id'),
                {'id': assignment_id},
            )
            == 'sponsor'
        )


@pytest.mark.asyncio
async def test_migracao_tem_head_unica_e_indice_igual_ao_modelo(
    migration_database,
):
    script = ScriptDirectory.from_config(Config('alembic.ini'))
    # A head é a da Spec 055 desde então; segue única.
    assert len(script.get_heads()) == 1
    assert script.get_revision(REVISION).down_revision == PREVIOUS

    await run_migration('head')
    migrated = await _indexdef(migration_database)
    async with migration_database.begin() as connection:
        await connection.execute(sa.text('DROP SCHEMA public CASCADE'))
        await connection.execute(sa.text('CREATE SCHEMA public'))
        await connection.run_sync(table_registry.metadata.create_all)

    assert await _indexdef(migration_database) == migrated
