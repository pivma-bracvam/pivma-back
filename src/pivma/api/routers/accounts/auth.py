from http import HTTPStatus

from fastapi import (
    APIRouter,
    Response,
)
from fastapi.concurrency import run_in_threadpool

from pivma.api.deps import (
    CurrentUser,
    Session,
    SettingsDependency,
    TrustedOrigin,
)
from pivma.api.errors import api_error
from pivma.core.access.security import (
    ACCESS_TOKEN_TTL,
    DUMMY_PASSWORD_HASH,
    create_access_token,
    hash_password,
    verify_password,
)
from pivma.core.schemas.accounts import (
    CurrentUserResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginCredentials,
    LoginResponse,
    ResetPasswordRequest,
    SelfUserUpdate,
    UserPublic,
)
from pivma.core.services.accounts import users
from pivma.core.services.accounts.password_reset import (
    NEUTRAL_MESSAGE,
    request_password_reset,
    reset_password,
)

router = APIRouter(prefix='/auth', tags=['auth'])


@router.post(
    '/login',
    status_code=HTTPStatus.OK,
    response_model=LoginResponse,
    responses={
        HTTPStatus.OK: {
            'headers': {
                'Set-Cookie': {
                    'description': (
                        'Cookie access_token com HttpOnly, Secure, '
                        'SameSite=Strict, Path=/ e Max-Age igual a expires_in.'
                    ),
                    'schema': {'type': 'string'},
                },
                'Cache-Control': {
                    'description': 'Impede o armazenamento do token em cache.',
                    'schema': {'type': 'string', 'const': 'no-store'},
                },
            }
        }
    },
)
async def login(
    credentials: LoginCredentials,
    response: Response,
    session: Session,
    settings: SettingsDependency,
) -> LoginResponse:
    user = await users.find_active_user(session, credentials.identifier)
    password_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
    password_is_valid = await run_in_threadpool(
        verify_password,
        password_hash,
        credentials.password,
    )
    if user is None or not password_is_valid:
        raise api_error(
            HTTPStatus.UNAUTHORIZED,
            'invalid_credentials',
            'Usuário ou senha inválidos.',
        )

    token = create_access_token(user.id, settings.JWT_SECRET_KEY)
    expires_in = int(ACCESS_TOKEN_TTL.total_seconds())
    response.set_cookie(
        key='access_token',
        value=token,
        max_age=expires_in,
        httponly=True,
        secure=True,
        samesite='strict',
        path='/',
    )
    response.headers['Cache-Control'] = 'no-store'
    return LoginResponse(
        access_token=token, token_type='bearer', expires_in=expires_in
    )


@router.get('/me', response_model=CurrentUserResponse)
async def read_current_user(
    current_user: CurrentUser,
    session: Session,
):
    return await users.current_user_response(session, current_user)


@router.patch(
    '/me',
    operation_id='updateCurrentUser',
    response_model=UserPublic,
    responses={
        HTTPStatus.BAD_REQUEST: {
            'description': 'Senha atual incorreta. Nenhum campo é alterado.',
        },
        HTTPStatus.UNAUTHORIZED: {
            'description': (
                'Sessão ausente, inválida, vencida ou ligada a conta inativa.'
            ),
        },
        HTTPStatus.FORBIDDEN: {
            'description': 'A origem da requisição não é confiável.',
        },
    },
)
async def update_current_user(
    payload: SelfUserUpdate,
    current_user: CurrentUser,
    session: Session,
    _: TrustedOrigin,
):
    if payload.new_password is not None:
        password_is_valid = await run_in_threadpool(
            verify_password,
            current_user.password_hash,
            payload.current_password,
        )
        if not password_is_valid:
            raise api_error(
                HTTPStatus.BAD_REQUEST,
                'invalid_current_password',
                'Senha atual incorreta.',
            )
        current_user.password_hash = await run_in_threadpool(
            hash_password, payload.new_password
        )
    if payload.full_name is not None:
        current_user.full_name = payload.full_name
    current_user.set_update_audit(current_user.id)
    await session.commit()
    await session.refresh(current_user)
    return current_user


@router.post('/logout', status_code=HTTPStatus.NO_CONTENT)
async def logout(
    response: Response,
    current_user: CurrentUser,
    origin: TrustedOrigin,
):
    del current_user, origin
    response.delete_cookie(
        key='access_token',
        path='/',
        httponly=True,
        secure=True,
        samesite='strict',
    )


@router.post(
    '/forgot-password',
    status_code=HTTPStatus.OK,
    response_model=ForgotPasswordResponse,
    operation_id='forgotPassword',
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    session: Session,
    settings: SettingsDependency,
) -> ForgotPasswordResponse:
    await request_password_reset(session, settings, payload.email)
    await session.commit()
    return ForgotPasswordResponse(message=NEUTRAL_MESSAGE)


@router.post(
    '/reset-password',
    status_code=HTTPStatus.NO_CONTENT,
    operation_id='resetPassword',
    responses={
        HTTPStatus.BAD_REQUEST: {
            'description': (
                'Token inválido, expirado, usado, substituído ou de conta '
                'inativa.'
            ),
        },
    },
)
async def reset_password_with_token(
    payload: ResetPasswordRequest,
    session: Session,
) -> None:
    # O hash vem antes da validação do token: a transação com o bloqueio
    # fica curta e o tempo não distingue token válido de recusado.
    new_password_hash = await run_in_threadpool(
        hash_password, payload.new_password
    )
    if not await reset_password(session, payload.token, new_password_hash):
        raise api_error(
            HTTPStatus.BAD_REQUEST,
            'invalid_reset_token',
            'Link de redefinição inválido ou expirado.',
        )
    await session.commit()
