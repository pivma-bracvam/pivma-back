import logging
from collections.abc import Collection
from http import HTTPStatus
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Query, Request, Security
from fastapi.security import (
    APIKeyCookie,
    HTTPAuthorizationCredentials,
    HTTPBearer,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.api.errors import api_error
from pivma.core.access.authorization import has_permission
from pivma.core.access.security import decode_access_token
from pivma.infra.ai.provider import ModelProvider
from pivma.infra.ai.provider import get_model_provider as _build_model_provider
from pivma.infra.db.models import User
from pivma.infra.db.session import get_session
from pivma.infra.settings import Settings, get_settings

logger = logging.getLogger(__name__)
Session = Annotated[AsyncSession, Depends(get_session)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
# Parâmetros de paginação comuns a todas as listagens (Spec 033, R3).
PageQuery = Annotated[int, Query(ge=1)]
PerPageQuery = Annotated[int, Query(ge=1, le=100)]


def get_model_provider(settings: SettingsDependency) -> ModelProvider:
    return _build_model_provider(settings)


ModelProviderDep = Annotated[ModelProvider, Depends(get_model_provider)]
access_token_cookie = APIKeyCookie(
    name='access_token',
    auto_error=False,
)
bearer_token = HTTPBearer(auto_error=False)


def not_authenticated() -> HTTPException:
    return api_error(
        HTTPStatus.UNAUTHORIZED,
        'not_authenticated',
        'Sessão ausente ou expirada.',
    )


async def get_current_user(
    request: Request,
    session: Session,
    settings: SettingsDependency,
    access_token: Annotated[str | None, Security(access_token_cookie)],
    bearer: Annotated[
        HTTPAuthorizationCredentials | None, Security(bearer_token)
    ],
) -> User:
    if access_token is None:
        if bearer is not None:
            access_token = bearer.credentials
        elif 'token' in request.query_params:
            access_token = request.query_params['token']

    if access_token is None:
        raise not_authenticated()
    try:
        user_id = decode_access_token(access_token, settings.JWT_SECRET_KEY)
    except jwt.InvalidTokenError:
        raise not_authenticated() from None
    user = await session.scalar(
        select(User).where(User.id == user_id, User.deleted_at.is_(None))
    )
    if user is None:
        raise not_authenticated()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def lock_accounts(
    session: AsyncSession,
    actor: User,
    target_id: UUID | None = None,
    referenced_ids: Collection[UUID] = (),
) -> User | None:
    """Trava as contas de uma escrita de RBAC antes de qualquer perfil.

    A conta alterada fica em `FOR UPDATE`; a do autor e as de
    `referenced_ids`, que a escrita vai referenciar, em `FOR KEY SHARE`.
    Todas na ordem dos ids, a mesma em toda rota que trava um perfil ou o
    Administrador (Spec 056, FR-028). A chave estrangeira pede esse
    `KEY SHARE` depois; tomá-lo aqui evita esperá-lo segurando um perfil
    (Spec 057, FR-016).

    Retorna a conta alterada, mesmo inativa, ou `None` se não existir.
    Responde `401` se o autor foi desativado enquanto esperava, como na
    próxima requisição dele.
    """
    target = None
    for user_id in sorted({actor.id, target_id, *referenced_ids} - {None}):
        query = (
            select(User)
            .where(User.id == user_id)
            .execution_options(
                skip_soft_delete_filter=True, populate_existing=True
            )
        )
        if user_id == target_id:
            target = await session.scalar(query.with_for_update())
        else:
            await session.scalar(
                query.with_for_update(read=True, key_share=True)
            )
    # `populate_existing` relê o autor, que já está na sessão.
    if actor.deleted_at is not None:
        raise not_authenticated()
    return target


async def require_trusted_origin(
    request: Request,
    settings: SettingsDependency,
    access_token: Annotated[str | None, Security(access_token_cookie)],
    bearer: Annotated[
        HTTPAuthorizationCredentials | None, Security(bearer_token)
    ],
) -> None:
    # CSRF depende de credencial anexada pelo navegador, e só o cookie é.
    if access_token is None and bearer is not None:
        return
    if request.headers.get('Origin') not in settings.AUTH_ALLOWED_ORIGINS:
        raise api_error(
            HTTPStatus.FORBIDDEN,
            'invalid_origin',
            'Origem da requisição não confiável.',
        )


TrustedOrigin = Annotated[None, Depends(require_trusted_origin)]


def require_permission(code: str):
    async def dependency(
        request: Request, session: Session, user: CurrentUser
    ) -> User:
        if not await has_permission(session, user.id, code):
            logger.warning(
                'rbac.permission_denied user=%s permission=%s '
                'method=%s path=%s',
                user.id,
                code,
                request.method,
                request.url.path,
            )
            raise api_error(
                HTTPStatus.FORBIDDEN,
                'forbidden',
                'Sem permissão para esta ação.',
            )
        return user

    return dependency


async def require_admin(
    request: Request,
    session: Session,
    user: CurrentUser,
) -> User:
    from pivma.core.access.authorization import (  # noqa: PLC0415
        ADMINISTRATOR_SYSTEM_KEY,
        active_profiles_for_user,
    )

    profiles = await active_profiles_for_user(session, user.id)
    if any(p.system_key == ADMINISTRATOR_SYSTEM_KEY for p in profiles):
        return user
    raise api_error(
        HTTPStatus.FORBIDDEN,
        'admin_only',
        'Acesso restrito a administradores.',
    )


AdminUser = Annotated[User, Depends(require_admin)]
