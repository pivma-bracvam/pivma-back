"""Só o comitê ativo acessa a avaliação (Spec 056, US3).

Jornada da US3: com a avaliação aberta, a analista do laboratório A tenta
ler os dados mascarados e não encontra a avaliação; o Grupo Gestor
encontra, mas não pode ler os dados antes do encerramento; a especialista
do comitê lê. Os testes focados cobrem cada cargo sem leitura na matriz, a
gestão, o parecerista revogado, a conta desativada, a avaliação bloqueada
e o processo arquivado. "Nada gravado" compara `evaluation_snapshot`.
"""

import os
from http import HTTPStatus
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from pivma.core.access.access_matrix import (
    ACTIVITY_CARGOS,
    current_access_matrix,
)
from pivma.core.access.authorization import (
    PROCESS_PARTICIPANTS_MANAGE,
    TRIAGE_REVIEW,
    effective_permission_codes,
)
from pivma.core.bootstrap.demo_accounts import _ensure_profile  # noqa: PLC2701
from pivma.core.bootstrap.rbac import bootstrap_administrator
from pivma.core.bootstrap.system import sync_initial_administrator
from pivma.infra.db.models import (
    AccessProfile,
    AccessProfilePermission,
    AdhocOpinion,
    Assignment,
    Permission,
    UserAccessProfile,
)
from tests.conftest import (
    _make_rbac_user,
    module_setup_session,
    nested_test_session,
)
from tests.factories.adhoc_evaluation_factory import (
    EVALUATOR,
    administrator,
    close_evaluation,
    deactivate,
    evaluation_process,
    evaluation_snapshot,
    participants_manager,
    pdf_bytes,
    revoke,
    save_opinion,
    url,
)
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.sample_factory import _user, lab_user

LABORATORY_CARGOS = {'participating_laboratory', 'lead_laboratory'}
# Cargos sem `view` na matriz em vigor; o usuário sem cargo vem junto.
OUTSIDERS = sorted(
    ACTIVITY_CARGOS - current_access_matrix().roles('adhoc_evaluation', 'view')
)
MANAGEMENT = ['admin', 'bracvam', 'group_manager', 'study_manager']
DATA_ROUTES = ['/structure', '/dataset', '/metrics']

pytestmark = pytest.mark.asyncio(loop_scope='module')


@pytest_asyncio.fixture(scope='module', loop_scope='module')
async def _module_state(engine, tmp_path_factory):
    prev_attach = os.environ.get('ATTACHMENTS_DIR')
    os.environ['ATTACHMENTS_DIR'] = str(tmp_path_factory.mktemp('attach'))
    try:
        async with module_setup_session(engine) as (
            conn,
            mod_session,
            finalize,
        ):
            base = await evaluation_process(mod_session)
            await finalize()
            yield conn, base
    finally:
        if prev_attach is None:
            os.environ.pop('ATTACHMENTS_DIR', None)
        else:
            os.environ['ATTACHMENTS_DIR'] = prev_attach


@pytest_asyncio.fixture
async def session(_module_state):
    async with nested_test_session(_module_state[0]) as test_session:
        yield test_session


@pytest.fixture
def ctx(_module_state):
    base = _module_state[1]
    return SimpleNamespace(
        **{**vars(base), 'evaluators': list(base.evaluators)}
    )


def _code(response) -> str:
    return response.json()['detail']['code']


def _writes(client, process_id):
    """As três escritas do parecer próprio, com origem confiável."""
    return {
        'save': lambda: client.put(
            url(process_id, '/opinion'),
            json={'classification': 'favorable'},
            headers=ORIGIN,
        ),
        'attach': lambda: client.post(
            url(process_id, '/opinion/attachment'),
            files={'file': ('p.pdf', pdf_bytes(), 'application/pdf')},
            headers=ORIGIN,
        ),
        'submit': lambda: client.post(
            url(process_id, '/opinion/submit'), headers=ORIGIN
        ),
    }


def _committee_reads(client, process_id):
    """Leituras exclusivas do comitê na avaliação aberta."""
    reads = {
        path: (lambda p=path: client.get(url(process_id, p)))
        for path in DATA_ROUTES
    }
    reads['/opinion'] = lambda: client.get(url(process_id, '/opinion'))
    reads['/opinion/attachment'] = lambda: client.get(
        url(process_id, '/opinion/attachment')
    )
    return reads


async def _outsider(session, ctx, cargo):
    """Usuário com `cargo` no processo; `None` é o usuário sem cargo."""
    if cargo is None:
        return await _user(session)
    if cargo in LABORATORY_CARGOS:
        user = await lab_user(session, ctx.labs[0])
        laboratory_id = ctx.labs[0].id
    else:
        user = await _user(session)
        laboratory_id = None
    session.add(
        Assignment(
            process_instance_id=ctx.process_id,
            user_id=user.id,
            assigned_by=user.id,
            role_key=cargo,
            laboratory_id=laboratory_id,
        )
    )
    await session.commit()
    return user


def _manager(ctx, cargo, admin):
    return {
        'admin': admin,
        # O perfil BraCVAM já existe no processo de teste (`ctx.bracvam`).
        'bracvam': ctx.bracvam,
        'group_manager': ctx.group_manager,
        'study_manager': ctx.study_manager,
    }[cargo]


# ---------------------------------------------------------------------------
# Jornada (T066)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_so_o_comite_le_os_dados_mascarados(client, ctx):
    dataset = url(ctx.process_id, '/dataset')

    # 1. A analista do laboratório A não encontra a avaliação.
    authenticate(client, ctx.lab_users[0])
    laboratorio = client.get(dataset)
    assert laboratorio.status_code == HTTPStatus.NOT_FOUND
    assert _code(laboratorio) == 'not_found'

    # 2. O Grupo Gestor encontra, mas não lê os dados antes do encerramento.
    authenticate(client, ctx.group_manager)
    gestor = client.get(dataset)
    assert gestor.status_code == HTTPStatus.FORBIDDEN
    assert _code(gestor) == 'forbidden'

    # 3. A especialista lê.
    authenticate(client, ctx.evaluators[0])
    especialista = client.get(dataset)
    assert especialista.status_code == HTTPStatus.OK
    assert especialista.json()['data']


# ---------------------------------------------------------------------------
# Cargos sem leitura (T067, T068)
# ---------------------------------------------------------------------------


def test_outsiders_are_the_cargos_without_view():
    # Guarda da parametrização: a lista sai da matriz, e a matriz de hoje
    # deixa estes nove cargos fora da avaliação.
    assert set(OUTSIDERS) == {
        'proponent',
        'lead_laboratory',
        'participating_laboratory',
        'statistician',
        'peer_reviewer',
        'sample_selection_group',
        'sponsor',
        'collaborator',
        'regulatory_observer',
    }


@pytest.mark.parametrize('cargo', [*OUTSIDERS, None])
@pytest.mark.asyncio
async def test_reads_are_not_found_without_view(client, session, ctx, cargo):
    authenticate(client, await _outsider(session, ctx, cargo))

    for path in ['', *DATA_ROUTES]:
        response = client.get(url(ctx.process_id, path))
        assert response.status_code == HTTPStatus.NOT_FOUND, path
        assert _code(response) == 'not_found'


@pytest.mark.parametrize('cargo', [*OUTSIDERS, None])
@pytest.mark.asyncio
async def test_own_opinion_is_not_found_without_view(
    client, session, ctx, cargo
):
    authenticate(client, await _outsider(session, ctx, cargo))
    before = await evaluation_snapshot(session, ctx.process_id)

    responses = {
        'get': client.get(url(ctx.process_id, '/opinion')),
        **{
            name: call()
            for name, call in _writes(client, ctx.process_id).items()
        },
    }

    for name, response in responses.items():
        assert response.status_code == HTTPStatus.NOT_FOUND, name
        assert _code(response) == 'not_found'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Gestão (T069)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('cargo', MANAGEMENT)
@pytest.mark.asyncio
async def test_management_sees_the_state_but_not_the_data(  # noqa: PLR0913, PLR0917
    client, session, ctx, cargo, ai_eval_admin
):
    manager = _manager(ctx, cargo, ai_eval_admin)
    authenticate(client, manager)
    before = await evaluation_snapshot(session, ctx.process_id)

    state = client.get(url(ctx.process_id))
    refused = {
        **{
            name: call()
            for name, call in _committee_reads(client, ctx.process_id).items()
        },
        **{
            name: call()
            for name, call in _writes(client, ctx.process_id).items()
        },
    }

    assert state.status_code == HTTPStatus.OK
    assert state.json()['status'] == 'open'
    assert len(refused) == 8  # noqa: PLR2004 - três de dados e cinco do parecer
    for name, response in refused.items():
        assert response.status_code == HTTPStatus.FORBIDDEN, name
        assert _code(response) == 'forbidden'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Parecerista que saiu (T070, T071)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_revoked_evaluator_loses_every_committee_route(
    client, session, ctx
):
    evaluator = ctx.evaluators[0]
    authenticate(client, evaluator)
    draft = save_opinion(client, ctx.process_id).json()
    revoked = await revoke(
        client,
        session,
        ctx,
        evaluator,
        actor=await participants_manager(session),
    )
    assert revoked.status_code == HTTPStatus.NO_CONTENT, revoked.text

    authenticate(client, evaluator)
    responses = {
        'state': client.get(url(ctx.process_id)),
        **{
            name: call()
            for name, call in _committee_reads(client, ctx.process_id).items()
        },
        **{
            name: call()
            for name, call in _writes(client, ctx.process_id).items()
        },
    }

    for name, response in responses.items():
        assert response.status_code == HTTPStatus.NOT_FOUND, name
        assert _code(response) == 'not_found'
    # O rascunho fica no banco, fora do alcance de quem saiu.
    opinion = await session.get(AdhocOpinion, draft['id'])
    await session.refresh(opinion)
    assert (opinion.status, opinion.deleted_at) == ('DRAFT', None)


@pytest.mark.asyncio
async def test_deactivated_evaluator_is_not_authenticated(
    client, session, ctx
):
    evaluator = ctx.evaluators[0]
    removed = deactivate(client, await administrator(session), evaluator)
    assert removed.status_code == HTTPStatus.NO_CONTENT, removed.text
    before = await evaluation_snapshot(session, ctx.process_id)

    authenticate(client, evaluator)
    responses = {
        'state': client.get(url(ctx.process_id)),
        **{
            name: call()
            for name, call in _committee_reads(client, ctx.process_id).items()
        },
        **{
            name: call()
            for name, call in _writes(client, ctx.process_id).items()
        },
    }

    for name, response in responses.items():
        assert response.status_code == HTTPStatus.UNAUTHORIZED, name
        assert _code(response) == 'not_authenticated'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Avaliação bloqueada e processo arquivado (T072, T073)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    'route',
    [*DATA_ROUTES, '/opinion', 'save', 'attach', 'submit'],
)
@pytest.mark.asyncio
async def test_blocked_evaluation_refuses_committee_routes(
    client, session, route
):
    ctx = await evaluation_process(session, open=False)
    authenticate(client, ctx.evaluators[0])
    before = await evaluation_snapshot(session, ctx.process_id)
    writes = _writes(client, ctx.process_id)

    if route in writes:
        response = writes[route]()
    else:
        response = client.get(url(ctx.process_id, route))

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json() == {
        'detail': {
            'code': 'invalid_transition',
            'message': response.json()['detail']['message'],
        }
    }
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.parametrize('route', ['save', 'attach', 'submit'])
@pytest.mark.asyncio
async def test_archived_process_hides_from_outsiders_first(
    client, session, ctx, route
):
    # O acesso vem antes do estado do processo: quem não vê recebe 404, e
    # não o 409 que revelaria o arquivamento.
    collaborator = await _outsider(session, ctx, 'collaborator')
    ctx.process.status = 'ARCHIVED'
    await session.commit()
    authenticate(client, collaborator)
    before = await evaluation_snapshot(session, ctx.process_id)

    response = _writes(client, ctx.process_id)[route]()

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Parecerista nas rotas da gestão (T092)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('route', ['evaluators', 'close'])
@pytest.mark.asyncio
async def test_evaluator_cannot_use_management_routes(
    client, session, ctx, route
):
    authenticate(client, ctx.evaluators[0])
    save_opinion(client, ctx.process_id)
    submit = client.post(
        url(ctx.process_id, '/opinion/submit'), headers=ORIGIN
    )
    assert submit.status_code == HTTPStatus.OK
    before = await evaluation_snapshot(session, ctx.process_id)

    if route == 'close':
        response = close_evaluation(client, ctx.process_id)
    else:
        response = client.get(url(ctx.process_id, '/evaluators'))

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert _code(response) == 'forbidden'
    assert await evaluation_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Perfil global fora do comitê (FR-028)
# ---------------------------------------------------------------------------

GLOBAL_CONFLICT = 'adhoc_evaluator_permission_conflict'


async def _global_profile_id(session, ctx, admin, cargo):
    """Id do perfil global de `cargo`: o perfil é único por chave, então
    vem de quem já o tem."""
    holder_id = admin.id if cargo == 'admin' else ctx.bracvam.id
    return await _profile_id(session, holder_id)


async def _profile_id(session, user_id):
    return await session.scalar(
        select(UserAccessProfile.profile_id).where(
            UserAccessProfile.user_id == user_id,
            UserAccessProfile.deleted_at.is_(None),
        )
    )


def _grant(client, user_id, profile_id):
    return client.post(
        f'/rbac/users/{user_id}/profiles/{profile_id}', headers=ORIGIN
    )


@pytest.mark.parametrize('cargo', ['admin', 'bracvam'])
@pytest.mark.asyncio
async def test_global_profile_is_not_designated_evaluator(
    client, session, ctx, cargo
):
    # Admin e BraCVAM veem o proponente e os laboratórios no processo.
    admin = await administrator(session)
    profile_id = await _global_profile_id(session, ctx, admin, cargo)
    target = await _user(session)
    target_id = target.id
    session.add(UserAccessProfile(user_id=target_id, profile_id=profile_id))
    await session.commit()
    authenticate(client, await participants_manager(session))

    response = client.post(
        f'/processes/{ctx.process_id}/participants',
        json={'user_id': str(target_id), 'role_key': EVALUATOR},
        headers=ORIGIN,
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == GLOBAL_CONFLICT
    designated = await session.scalar(
        select(Assignment.id).where(
            Assignment.process_instance_id == ctx.process_id,
            Assignment.user_id == target_id,
        )
    )
    assert designated is None


@pytest.mark.parametrize('cargo', ['admin', 'bracvam'])
@pytest.mark.asyncio
async def test_active_evaluator_does_not_receive_a_global_profile(
    client, session, ctx, cargo
):
    admin = await administrator(session)
    profile_id = await _global_profile_id(session, ctx, admin, cargo)
    evaluator = ctx.evaluators[0]
    authenticate(client, admin)

    response = _grant(client, evaluator.id, profile_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == GLOBAL_CONFLICT
    assert await _profile_id(session, evaluator.id) is None
    authenticate(client, evaluator)
    assert client.get(url(ctx.process_id, '/dataset')).status_code == (
        HTTPStatus.OK
    )


@pytest.mark.asyncio
async def test_global_profile_is_granted_once_the_designation_ends(
    client, session, ctx
):
    evaluator = ctx.evaluators[0]
    manager = await participants_manager(session)
    assert (
        await revoke(client, session, ctx, evaluator, actor=manager)
    ).status_code == HTTPStatus.NO_CONTENT
    admin = await administrator(session)
    profile_id = await _global_profile_id(session, ctx, admin, 'bracvam')
    authenticate(client, admin)

    response = _grant(client, evaluator.id, profile_id)

    assert response.status_code == HTTPStatus.CREATED, response.text


# Perfil personalizado: toda permissão de perfil vale na plataforma inteira,
# e as duas abaixo abrem identidades (participantes e proposta).
@pytest.mark.parametrize('code', [PROCESS_PARTICIPANTS_MANAGE, TRIAGE_REVIEW])
@pytest.mark.asyncio
async def test_custom_profile_with_permission_is_not_designated_evaluator(
    client, session, ctx, code
):
    target = await _make_rbac_user(
        session, system_key=None, name=f'Perfil {code}', codes=(code,)
    )
    target_id = target.id
    authenticate(client, await participants_manager(session))

    response = _designate(client, ctx, target_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == GLOBAL_CONFLICT
    assert await _designation(session, ctx, target_id) is None


@pytest.mark.asyncio
async def test_profile_without_permission_does_not_block_designation(
    client, session, ctx
):
    target = await _make_rbac_user(
        session, system_key=None, name='Perfil vazio', codes=()
    )
    target_id = target.id
    authenticate(client, await participants_manager(session))

    response = _designate(client, ctx, target_id)

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert await _designation(session, ctx, target_id) is not None


@pytest.mark.asyncio
async def test_active_evaluator_does_not_receive_a_custom_profile(
    client, session, ctx
):
    admin = await administrator(session)
    evaluator = ctx.evaluators[0]
    await _permission_id(session, PROCESS_PARTICIPANTS_MANAGE)
    authenticate(client, admin)
    profile_id = _create_profile(client, [PROCESS_PARTICIPANTS_MANAGE])

    response = _grant(client, evaluator.id, profile_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == GLOBAL_CONFLICT
    assert await _profile_id(session, evaluator.id) is None


@pytest.mark.asyncio
async def test_profile_edit_does_not_give_permission_to_an_evaluator(
    client, session, ctx
):
    # O perfil sem permissão chega ao parecerista; a permissão, não.
    admin = await administrator(session)
    evaluator = ctx.evaluators[0]
    await _permission_id(session, PROCESS_PARTICIPANTS_MANAGE)
    authenticate(client, admin)
    profile_id = _create_profile(client, [])
    assert _grant(client, evaluator.id, profile_id).status_code == (
        HTTPStatus.CREATED
    )

    response = client.patch(
        f'/rbac/profiles/{profile_id}',
        json={'permission_codes': [PROCESS_PARTICIPANTS_MANAGE]},
        headers=ORIGIN,
    )

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == GLOBAL_CONFLICT
    assert await effective_permission_codes(session, evaluator.id) == []
    authenticate(client, evaluator)
    assert client.get(url(ctx.process_id, '/dataset')).status_code == (
        HTTPStatus.OK
    )


@pytest.mark.asyncio
async def test_evaluator_with_permission_is_refused_by_committee_routes(
    client, session, ctx
):
    # Escrita direta: simula um caminho sem a checagem, como o perfil
    # oficial desativado que o bootstrap reativa com os titulares.
    evaluator = ctx.evaluators[0]
    profile = AccessProfile(
        system_key=None, name='Perfil antigo', description='Perfil antigo'
    )
    session.add(profile)
    await session.flush()
    session.add(UserAccessProfile(user_id=evaluator.id, profile_id=profile.id))
    session.add(
        AccessProfilePermission(
            profile_id=profile.id,
            permission_id=await _permission_id(session, TRIAGE_REVIEW),
        )
    )
    await session.commit()
    before = await evaluation_snapshot(session, ctx.process_id)
    authenticate(client, evaluator)

    read = client.get(url(ctx.process_id, '/dataset'))
    write = save_opinion(client, ctx.process_id)

    for response in (read, write):
        assert response.status_code == HTTPStatus.CONFLICT
        assert _code(response) == GLOBAL_CONFLICT
    assert await evaluation_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_bootstrap_does_not_make_an_active_evaluator_administrator(
    client, session, ctx, monkeypatch
):
    admin = await administrator(session)
    admin_profile = await session.get(
        AccessProfile, await _profile_id(session, admin.id)
    )
    evaluator = ctx.evaluators[0]
    monkeypatch.setenv('INITIAL_ADMIN_EMAIL', evaluator.email)
    monkeypatch.setenv('INITIAL_ADMIN_PASSWORD', 'senha-de-teste')

    await sync_initial_administrator(session, admin_profile)
    await session.commit()

    assert await _profile_id(session, evaluator.id) is None
    authenticate(client, evaluator)
    assert client.get(url(ctx.process_id, '/dataset')).status_code == (
        HTTPStatus.OK
    )


@pytest.mark.asyncio
async def test_admin_cli_refuses_an_active_evaluator(session, ctx):
    session.add(
        AccessProfile(
            system_key='administrator',
            name='Administrador',
            description='Administrador',
        )
    )
    await session.commit()
    evaluator_id = ctx.evaluators[0].id

    with pytest.raises(ValueError, match='ad hoc evaluator'):
        await bootstrap_administrator(session, evaluator_id)

    await session.rollback()
    assert await _profile_id(session, evaluator_id) is None


@pytest.mark.asyncio
async def test_demo_accounts_skip_the_profile_of_an_active_evaluator(
    session, ctx
):
    profile = await session.get(
        AccessProfile, await _profile_id(session, ctx.bracvam.id)
    )
    evaluator = ctx.evaluators[0]

    await _ensure_profile(session, evaluator, profile)
    await session.commit()

    assert await _profile_id(session, evaluator.id) is None


def _designate(client, ctx, user_id):
    return client.post(
        f'/processes/{ctx.process_id}/participants',
        json={'user_id': str(user_id), 'role_key': EVALUATOR},
        headers=ORIGIN,
    )


async def _designation(session, ctx, user_id):
    return await session.scalar(
        select(Assignment.id).where(
            Assignment.process_instance_id == ctx.process_id,
            Assignment.user_id == user_id,
        )
    )


def _create_profile(client, codes):
    response = client.post(
        '/rbac/profiles',
        json={
            'name': 'Perfil personalizado',
            'description': 'Perfil personalizado',
            'permission_codes': codes,
        },
        headers=ORIGIN,
    )
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()['id']


async def _permission_id(session, code):
    """Id da permissão `code`, criada se o banco de teste não a tiver."""
    permission_id = await session.scalar(
        select(Permission.id).where(Permission.code == code)
    )
    if permission_id is None:
        permission = Permission(code=code, description=code)
        session.add(permission)
        await session.commit()
        permission_id = permission.id
    return permission_id
