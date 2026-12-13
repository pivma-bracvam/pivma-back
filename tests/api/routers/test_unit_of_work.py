"""Spec 059, US4 - o commit fica na borda.

A rota faz o commit só depois que o serviço termina. Se o serviço levanta
erro de domínio depois de um `flush`, nada do que ele escreveu fica no
banco. O teste usa sessões independentes, como em produção: a sessão
compartilhada dos outros testes não distingue `flush` de `commit`.
"""

import asyncio
from http import HTTPStatus

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.app import app
from pivma.core.access.authorization import (
    ADMINISTRATIVE_PERMISSIONS,
    ADMINISTRATOR_SYSTEM_KEY,
    USERS_MANAGE,
)
from pivma.infra.db.models import User
from pivma.infra.db.session import get_session
from tests.api.routers.test_sample_receipt_concurrency import (
    _headers,  # noqa: PLC2701
    _session_factory,  # noqa: PLC2701
    _truncate,  # noqa: PLC2701
)
from tests.conftest import _make_rbac_user


async def _setup(engine):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        administrator = await _make_rbac_user(
            session,
            system_key=ADMINISTRATOR_SYSTEM_KEY,
            name='Administrador',
            codes=tuple(ADMINISTRATIVE_PERMISSIONS),
        )
        manager = await _make_rbac_user(
            session, system_key=None, name='Gestor', codes=(USERS_MANAGE,)
        )
        return administrator, manager


async def _deleted_at(engine, user_id):
    async with AsyncSession(engine) as session:
        return await session.scalar(
            select(User.deleted_at)
            .where(User.id == user_id)
            .execution_options(skip_soft_delete_filter=True)
        )


def test_error_after_flush_records_nothing(engine):
    administrator, manager = asyncio.run(_setup(engine))
    app.dependency_overrides[get_session] = _session_factory(engine)
    try:
        with TestClient(app, base_url='https://testserver') as client:
            # A rota grava a desativação com `flush`; o serviço recusa em
            # seguida, porque a conta é a última administradora.
            response = client.delete(
                f'/users/{administrator.id}', headers=_headers(manager.id)
            )

        assert response.status_code == HTTPStatus.CONFLICT
        assert response.json()['detail']['code'] == 'last_administrator'
        assert asyncio.run(_deleted_at(engine, administrator.id)) is None
    finally:
        app.dependency_overrides.clear()
        asyncio.run(_truncate(engine))
