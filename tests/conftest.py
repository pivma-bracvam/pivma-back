import os
from contextlib import contextmanager
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from testcontainers.postgres import PostgresContainer

os.environ.setdefault(
    'DATABASE_URL',
    'postgresql+psycopg://unused:unused@localhost/unused',
)
os.environ.setdefault(
    'JWT_SECRET_KEY',
    'test-jwt-secret-key-with-at-least-32-bytes',
)
os.environ.setdefault('AUTH_ALLOWED_ORIGINS', '["https://testserver"]')
os.environ.setdefault('AI_PROVIDER', 'fake')

from pivma.app import app
from pivma.core.access.security import create_access_token
from pivma.core.services import register_workflow
from pivma.infra.db.base import table_registry
from pivma.infra.db.session import get_session
from pivma.infra.settings import Settings
from tests.factories.user_factory import UserFactory


@pytest.fixture(autouse=True)
def workflow_registry():
    """Handlers e alertas do workflow, como no `lifespan` do app."""
    register_workflow()


@pytest.fixture(scope='session')
def engine():
    image = 'pgvector/pgvector:pg18'
    with PostgresContainer(image, driver='psycopg') as postgres:
        _engine = create_async_engine(postgres.get_connection_url())
        yield _engine


@pytest_asyncio.fixture(scope='session', autouse=True)
async def setup_database(engine):
    async with engine.begin() as conn:
        await conn.run_sync(table_registry.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(table_registry.metadata.drop_all)


@pytest_asyncio.fixture
async def session(engine):
    connection = await engine.connect()
    transaction = await connection.begin()
    nested = await connection.begin_nested()

    session = AsyncSession(bind=connection, expire_on_commit=False)

    @event.listens_for(session.sync_session, 'after_transaction_end')
    def restart_savepoint(sync_session, trans):
        nonlocal nested
        if not nested.is_active:
            nested = connection.sync_connection.begin_nested()

    try:
        yield session
    finally:
        await session.close()
        await transaction.rollback()
        await connection.close()


@pytest.fixture
def client(session):
    def get_session_override():
        return session

    with TestClient(app, base_url='https://testserver') as client:
        app.dependency_overrides[get_session] = get_session_override
        yield client

    app.dependency_overrides.clear()


@contextmanager
def _mock_db_time(*, model, time=datetime(2024, 1, 1)):
    def fake_time_handler(mapper, connection, target):
        if hasattr(target, 'created_at'):
            target.created_at = time
        if hasattr(target, 'updated_at'):
            target.updated_at = time

    event.listen(model, 'before_insert', fake_time_handler)
    yield time
    event.remove(model, 'before_insert', fake_time_handler)


@pytest.fixture
def mock_db_time():
    return _mock_db_time


@pytest.fixture(autouse=True)
def _stub_pre_evaluation_background(monkeypatch):
    """A pré-avaliação assíncrona abre a própria sessão (fora do container
    de teste); nos testes ela é chamada explicitamente via ``_execute``."""

    async def _noop(_run_id):
        return None

    for target in (
        'pivma.api.routers.processes.forms.run_pre_evaluation',
        'pivma.core.services.submission.pre_evaluation.run_pre_evaluation',
    ):
        monkeypatch.setattr(target, _noop, raising=False)


async def _make_rbac_user(session, *, system_key, name, codes):
    """Cria um usuário com um perfil de acesso e as permissões `codes`.

    Um perfil de sistema existe uma vez só: se já houver, ganha as permissões
    que faltam.
    """
    from pivma.infra.db.models import (  # noqa: PLC0415
        AccessProfile,
        AccessProfilePermission,
        Permission,
        UserAccessProfile,
    )

    user = UserFactory()
    profile = None
    if system_key is not None:
        profile = await session.scalar(
            select(AccessProfile).where(AccessProfile.system_key == system_key)
        )
    if profile is None:
        profile = AccessProfile(
            system_key=system_key, name=name, description=name
        )
    session.add_all([user, profile])
    await session.flush()
    granted = set(
        await session.scalars(
            select(AccessProfilePermission.permission_id).where(
                AccessProfilePermission.profile_id == profile.id
            )
        )
    )
    for code in codes:
        permission = await session.scalar(
            select(Permission).where(Permission.code == code)
        )
        if permission is None:
            permission = Permission(
                code=code, description=f'Permission {code}'
            )
            session.add(permission)
            await session.flush()
        if permission.id not in granted:
            session.add(
                AccessProfilePermission(
                    profile_id=profile.id, permission_id=permission.id
                )
            )
    session.add(UserAccessProfile(user_id=user.id, profile_id=profile.id))
    await session.commit()
    return user


@pytest_asyncio.fixture
async def ai_eval_admin(session):
    """Administrador BraCVAM: config de IA + triagem (Spec 013 + 014)."""
    from tests.ai_eval_helpers import AI_EVAL_CODES  # noqa: PLC0415

    return await _make_rbac_user(
        session,
        system_key='administrator',
        name='Administrador',
        codes=(*AI_EVAL_CODES, 'triage.review'),
    )


@pytest_asyncio.fixture
async def bracvam_user(session):
    """Usuário do perfil BraCVAM (Spec 014): triagem, config de IA e
    designação dos cargos (`process.participants.manage`, que a migração
    cria no banco real).
    """
    from tests.ai_eval_helpers import AI_EVAL_CODES  # noqa: PLC0415

    return await _make_rbac_user(
        session,
        system_key='bracvam',
        name='BraCVAM',
        codes=(*AI_EVAL_CODES, 'triage.review', 'process.participants.manage'),
    )


@pytest_asyncio.fixture
async def non_triage_user(session):
    """Usuário do perfil Grupo Gestor: sem permissão de triagem."""
    return await _make_rbac_user(
        session,
        system_key='management_group',
        name='Grupo Gestor',
        codes=(),
    )


@pytest.fixture
def fake_provider():
    """Injeta o provedor fake determinístico no app (Spec 013)."""
    from pivma.api.deps import get_model_provider  # noqa: PLC0415
    from pivma.app import app  # noqa: PLC0415
    from pivma.infra.ai.provider import FakeModelProvider  # noqa: PLC0415

    provider = FakeModelProvider()
    app.dependency_overrides[get_model_provider] = lambda: provider
    yield provider
    app.dependency_overrides.pop(get_model_provider, None)


@pytest_asyncio.fixture
async def user(session):
    user = UserFactory()
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@pytest_asyncio.fixture
async def other_user(session):
    user = UserFactory()
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@pytest_asyncio.fixture
async def deleted_user(session):
    user = UserFactory()
    user.deleted_at = datetime(2026, 8, 12)
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


@pytest.fixture
def auth_token(user):
    settings = Settings()
    return create_access_token(user.id, settings.JWT_SECRET_KEY)


@pytest_asyncio.fixture
async def process_retirement_factory(session):
    from tests.factories.process_retirement_factory import (  # noqa: PLC0415
        ProcessRetirementFactory,
    )

    return ProcessRetirementFactory(session)


def email_settings(**overrides):
    """Settings com o canal de e-mail falso configurado (Spec 036)."""
    from cryptography.fernet import Fernet  # noqa: PLC0415

    values = {
        'NOTIFICATION_EMAIL_BACKEND': 'fake',
        'NOTIFICATION_FROM_ADDRESS': 'nao-responda@pivma.test',
        'NOTIFICATION_ENCRYPTION_KEY': Fernet.generate_key().decode(),
        'INVITE_URL_TEMPLATE': 'https://front.test/convites/{token}',
        **overrides,
    }
    return Settings(**values)


@pytest.fixture
def use_settings():
    """Troca as `Settings` injetadas na API; devolve a função de troca."""
    from pivma.infra.settings import get_settings  # noqa: PLC0415

    def _use(settings):
        app.dependency_overrides[get_settings] = lambda: settings
        return settings

    yield _use
    app.dependency_overrides.pop(get_settings, None)


def _install_access_matrix(monkeypatch, change=None):
    from pivma.core.access import access_matrix  # noqa: PLC0415
    from tests.factories.access_matrix_factory import (  # noqa: PLC0415
        probe_matrix_file,
    )

    raw = probe_matrix_file()
    if change is not None:
        change(raw)
    matrix = access_matrix.parse_access_matrix(raw)
    monkeypatch.setattr(access_matrix, '_current', matrix)
    return matrix


@pytest.fixture(autouse=True)
def _probe_activities_in_matrix(monkeypatch):
    """A matriz do repositório mais as atividades que só os templates de
    sondagem dos testes têm (`PROBE_ACTIVITIES`)."""
    _install_access_matrix(monkeypatch)


@pytest.fixture
def use_access_matrix(monkeypatch):
    """Troca a matriz de acesso durante o teste (Spec 051, research R9).

    Devolve a função que recebe uma alteração do conteúdo do arquivo, valida
    o resultado e o põe em vigor. A matriz original volta no fim do teste.
    """
    return lambda change: _install_access_matrix(monkeypatch, change)


@pytest.fixture
def email_invite_settings(use_settings):
    """API com convite por e-mail disponível (canal falso)."""
    return use_settings(email_settings())


@pytest.fixture
def verified_email_ownership(monkeypatch):
    """Toda conta comprova a posse do e-mail, como se um canal de
    verificação estivesse adotado (`contact_verification`, Spec 052 R11)."""
    monkeypatch.setattr(
        'pivma.core.services.accounts.contact_verification.email_ownership_verified',
        lambda user: True,  # noqa: ARG005
    )


@pytest.fixture
def return_email_settings(monkeypatch):
    """Devolução com canal falso e a mesma chave do worker (Spec 046, R3)."""
    settings = email_settings()
    monkeypatch.setattr(
        'pivma.core.services.submission.return_review.Settings',
        lambda: settings,
    )
    return settings


@pytest.fixture
def no_email_channel(monkeypatch):
    """Devolução sem canal, independente do `.env` local (Spec 046, R3)."""
    settings = email_settings(NOTIFICATION_EMAIL_BACKEND=None)
    monkeypatch.setattr(
        'pivma.core.services.submission.return_review.Settings',
        lambda: settings,
    )
    return settings


# PubChem simulado da consulta por CAS (Spec 040).
from tests.factories.pubchem_factory import fake_pubchem  # noqa: E402, F401
