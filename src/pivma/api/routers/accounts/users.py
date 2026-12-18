from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.api.deps import (
    CurrentUser,
    PageQuery,
    PerPageQuery,
    TrustedOrigin,
    lock_accounts,
    require_permission,
)
from pivma.api.errors import api_error
from pivma.core.access.authorization import (
    USERS_MANAGE,
    USERS_READ,
    ensure_administrator_remains,
)
from pivma.core.access.security import hash_password
from pivma.core.schemas.accounts import (
    UserListResponse,
    UserProcessRoleListResponse,
    UserProfile,
    UserPublic,
    UserSchema,
    UserUpdate,
)
from pivma.core.services.accounts import users
from pivma.core.services.conclusion import adhoc_evaluation
from pivma.infra.db.models import (
    User,
)
from pivma.infra.db.session import get_session

router = APIRouter(prefix='/users', tags=['users'])
Session = Annotated[AsyncSession, Depends(get_session)]
UserListingReader = Annotated[User, Depends(require_permission(USERS_READ))]
UserManager = Annotated[User, Depends(require_permission(USERS_MANAGE))]


async def prepare_user_changes(payload: UserUpdate) -> dict[str, str]:
    changes = payload.model_dump(exclude_unset=True)
    password = changes.pop('password', None)
    if password is not None:
        changes['password_hash'] = await run_in_threadpool(
            hash_password, password
        )
    return changes


@router.get(
    '',
    operation_id='listUsers',
    response_model=UserListResponse,
    openapi_extra={'x-required-permission': USERS_READ},
    responses={
        HTTPStatus.UNAUTHORIZED: {
            'description': (
                'Sessão ausente, inválida, vencida ou ligada a conta inativa.'
            ),
        },
        HTTPStatus.FORBIDDEN: {
            'description': (
                'A conta não possui users.read. A resposta não contém '
                'itens, contagem ou indicação de correspondência.'
            ),
        },
    },
)
async def list_users(  # noqa: PLR0913, PLR0917
    session: Session,
    actor: UserListingReader,
    search: Annotated[str | None, Query()] = None,
    active: Annotated[bool, Query()] = True,
    profile_id: Annotated[UUID | None, Query()] = None,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    del actor
    return await users.list_users(
        session,
        search=search,
        active=active,
        profile_id=profile_id,
        page=page,
        per_page=per_page,
    )


PROFILE_READ_RESPONSES = {
    HTTPStatus.UNAUTHORIZED: {
        'description': (
            'Sessão ausente, inválida, vencida ou ligada a conta inativa.'
        ),
    },
    HTTPStatus.FORBIDDEN: {
        'description': (
            'A conta consultada é outra e a sessão não possui users.read. '
            'A resposta não indica se ela existe.'
        ),
    },
    HTTPStatus.NOT_FOUND: {
        'description': 'O UUID não identifica uma conta (só com users.read).',
    },
}


@router.get(
    '/{user_id}',
    operation_id='getUserProfile',
    response_model=UserProfile,
    description=(
        'Perfil da conta, sem username. A própria pessoa sempre consulta o '
        'seu perfil; outra conta, só com users.read.'
    ),
    responses=PROFILE_READ_RESPONSES,
)
async def get_user_profile(
    user_id: UUID, session: Session, actor: CurrentUser
):
    return await users.get_user_profile(session, actor, user_id)


@router.get(
    '/{user_id}/process-roles',
    operation_id='listUserProcessRoles',
    response_model=UserProcessRoleListResponse,
    description=(
        'Cargos locais da conta, um item por processo. A paginação conta '
        'processos. A própria pessoa sempre consulta os seus cargos; outra '
        'conta, só com users.read.'
    ),
    responses=PROFILE_READ_RESPONSES,
)
async def list_user_process_roles(  # noqa: PLR0913, PLR0917
    user_id: UUID,
    session: Session,
    actor: CurrentUser,
    active: Annotated[bool, Query()] = True,
    page: PageQuery = 1,
    per_page: PerPageQuery = 20,
):
    return await users.list_user_process_roles(
        session,
        actor,
        user_id,
        active=active,
        page=page,
        per_page=per_page,
    )


@router.post('', status_code=HTTPStatus.CREATED, response_model=UserPublic)
async def create_user(user: UserSchema, session: Session):
    conflict = await users.find_conflict(session, user)
    if conflict:
        raise api_error(HTTPStatus.CONFLICT, 'duplicate', conflict)

    try:
        password_hash = await run_in_threadpool(hash_password, user.password)
        db_user = await users.persist_user(session, user, password_hash)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        conflict = await users.find_conflict(session, user)
        if conflict:
            raise api_error(
                HTTPStatus.CONFLICT, 'duplicate', conflict
            ) from None
        raise api_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            'internal_error',
            'Erro interno do servidor.',
        ) from None
    except Exception:
        await session.rollback()
        raise api_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            'internal_error',
            'Erro interno do servidor.',
        ) from None

    return db_user


@router.patch(
    '/{user_id}',
    operation_id='updateUser',
    response_model=UserPublic,
    openapi_extra={'x-required-permission': USERS_MANAGE},
    responses={
        HTTPStatus.UNAUTHORIZED: {
            'description': (
                'Sessão ausente, inválida, vencida ou ligada a conta inativa.'
            ),
        },
        HTTPStatus.FORBIDDEN: {
            'description': (
                'A conta não possui users.manage ou a origem não é confiável.'
            ),
        },
        HTTPStatus.NOT_FOUND: {
            'description': 'O UUID não identifica uma conta existente.',
        },
        HTTPStatus.CONFLICT: {
            'description': 'Username ou e-mail já pertence a uma conta ativa.',
        },
    },
)
async def update_user(
    user_id: UUID,
    payload: UserUpdate,
    session: Session,
    actor: UserManager,
    _: TrustedOrigin,
):
    item = await session.get(User, user_id)
    if item is None:
        raise api_error(
            HTTPStatus.NOT_FOUND, 'not_found', 'Usuário não encontrado.'
        )
    conflict = await users.find_conflict(
        session, payload, exclude_user_id=item.id
    )
    if conflict:
        raise api_error(HTTPStatus.CONFLICT, 'duplicate', conflict)

    try:
        changes = await prepare_user_changes(payload)
        for field, value in changes.items():
            setattr(item, field, value)
        item.set_update_audit(actor.id)
        await session.commit()
        await session.refresh(item)
    except IntegrityError:
        await session.rollback()
        conflict = await users.find_conflict(
            session, payload, exclude_user_id=item.id
        )
        if conflict:
            raise api_error(
                HTTPStatus.CONFLICT, 'duplicate', conflict
            ) from None
        raise api_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            'internal_error',
            'Erro interno do servidor.',
        ) from None
    except Exception:
        await session.rollback()
        raise api_error(
            HTTPStatus.INTERNAL_SERVER_ERROR,
            'internal_error',
            'Erro interno do servidor.',
        ) from None

    return item


@router.delete(
    '/{user_id}',
    operation_id='deactivateUser',
    status_code=HTTPStatus.NO_CONTENT,
    openapi_extra={'x-required-permission': USERS_MANAGE},
    responses={
        HTTPStatus.UNAUTHORIZED: {
            'description': (
                'Sessão ausente, inválida, vencida ou ligada a conta inativa.'
            ),
        },
        HTTPStatus.FORBIDDEN: {
            'description': (
                'A conta não possui users.manage ou a origem não é confiável.'
            ),
        },
        HTTPStatus.NOT_FOUND: {
            'description': 'O UUID não identifica uma conta ativa.',
        },
        HTTPStatus.CONFLICT: {
            'description': (
                'A pessoa tentou desativar a própria conta ou a operação '
                'removeria a última conta administrativa ativa.'
            ),
        },
    },
)
async def deactivate_user(
    user_id: UUID,
    session: Session,
    actor: UserManager,
    _: TrustedOrigin,
) -> Response:
    # Os processos em que a conta é parecerista ad hoc travam antes da linha
    # do usuário, na ordem da escrita do parecer (Spec 056, research R9).
    evaluator_processes = await adhoc_evaluation.lock_evaluator_processes(
        session, user_id
    )
    # As contas travam na ordem dos ids, antes do perfil Administrador:
    # também as de quem recebe o aviso se a avaliação encerrar abaixo, lidas
    # com os processos já travados (Spec 057, FR-016).
    recipients = set()
    for process in evaluator_processes:
        recipients |= await adhoc_evaluation.closing_recipients(
            session, process.id
        )
    item = await lock_accounts(session, actor, user_id, recipients)
    if item is None or item.deleted_at is not None:
        raise api_error(
            HTTPStatus.NOT_FOUND, 'not_found', 'Usuário não encontrado.'
        )
    if item.id == actor.id:
        raise api_error(
            HTTPStatus.CONFLICT,
            'self_deactivation',
            'Não é possível desativar a própria conta.',
        )

    item.set_deletion_audit(actor.id)
    await session.flush()
    await ensure_administrator_remains(session)

    # A saída do único pendente pode encerrar a avaliação (Spec 056).
    for process in evaluator_processes:
        await adhoc_evaluation.maybe_close(session, process, actor.id)
    await session.commit()
    return Response(status_code=HTTPStatus.NO_CONTENT)
