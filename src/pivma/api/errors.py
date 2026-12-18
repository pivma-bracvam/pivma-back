"""Erros HTTP: construção, tradução das exceções e handlers (Spec 034).

Garantem o formato único ``{"detail": {"code", "message", "fields"?}}`` em
qualquer resposta de erro, inclusive as do próprio framework (rota
inexistente, método não permitido) e as exceções não tratadas.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from pivma.core.errors import (
    AuthorizationError,
    ConflictError,
    DomainError,
    NotFoundError,
    UnavailableError,
    ValidationError,
    field_errors,
    generic_error,
)
from pivma.core.services.processes.attachments import AttachmentError

logger = logging.getLogger(__name__)

_FRAMEWORK_DETAILS = frozenset({'Not Found', 'Method Not Allowed'})

_ATTACHMENT_ERROR_STATUS = {
    'empty_file': HTTPStatus.BAD_REQUEST,
    'file_too_large': HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    'extension_not_allowed': HTTPStatus.UNPROCESSABLE_ENTITY,
}

_DOMAIN_STATUS = {
    NotFoundError: HTTPStatus.NOT_FOUND,
    AuthorizationError: HTTPStatus.FORBIDDEN,
    ConflictError: HTTPStatus.CONFLICT,
    ValidationError: HTTPStatus.UNPROCESSABLE_ENTITY,
    UnavailableError: HTTPStatus.SERVICE_UNAVAILABLE,
}


def api_error(
    status: int, code: str, message: str, **context: Any
) -> HTTPException:
    """Erro HTTP no formato único, com contexto opcional do código."""
    return HTTPException(
        status_code=status,
        detail={'code': code, 'message': message, **context},
    )


def http_error(status: int, message: str) -> HTTPException:
    """Erro com o código genérico do status e mensagem própria."""
    return api_error(status, generic_error(status)[0], message)


def _domain_status(exc: DomainError) -> int:
    if isinstance(exc, AttachmentError):
        return _ATTACHMENT_ERROR_STATUS.get(
            exc.code, HTTPStatus.UNPROCESSABLE_ENTITY
        )
    return next(
        status
        for error_type, status in _DOMAIN_STATUS.items()
        if isinstance(exc, error_type)
    )


async def _domain_exception_handler(
    request: Request, exc: DomainError
) -> JSONResponse:
    """Único tradutor de exceção de domínio para resposta (Spec 059, R8)."""
    status = _domain_status(exc)
    code = exc.code
    if code is None:
        # Conflito sem código próprio é quase sempre de estado do fluxo.
        code = (
            'invalid_transition'
            if isinstance(exc, ConflictError)
            else generic_error(status)[0]
        )
    detail = {'code': code, 'message': str(exc), **exc.extra}
    return JSONResponse(status_code=status, content={'detail': detail})


def _error_body(status: int, detail) -> dict:
    code, message = generic_error(status)
    if isinstance(detail, dict) and 'code' in detail:
        return {'detail': {'message': message, **detail}}
    if isinstance(detail, str) and detail:
        # Texto livre que escapou da migração: formato garantido, com o
        # código genérico do status (Spec 034, R1).
        return {'detail': {'code': code, 'message': detail}}
    return {'detail': {'code': code, 'message': message}}


async def _http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    status = exc.status_code
    detail = exc.detail
    # 404/405 do roteamento chegam com o texto padrão do framework.
    if isinstance(detail, str) and detail in _FRAMEWORK_DETAILS:
        detail = None
    return JSONResponse(
        status_code=status,
        content=_error_body(status, detail),
        headers=getattr(exc, 'headers', None),
    )


async def _validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    code, message = generic_error(422)
    return JSONResponse(
        status_code=422,
        content={
            'detail': {
                'code': code,
                'message': message,
                'fields': field_errors(exc.errors()),
            }
        },
    )


async def _unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    logger.exception(
        'unhandled error method=%s path=%s', request.method, request.url.path
    )
    return JSONResponse(status_code=500, content=_error_body(500, None))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_exception_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(
        RequestValidationError, _validation_exception_handler
    )
    app.add_exception_handler(Exception, _unhandled_exception_handler)


_VALIDATION_SCHEMAS = ('HTTPValidationError', 'ValidationError')
_ERROR_REF = '#/components/schemas/ErrorResponse'


def install_openapi(app: FastAPI) -> None:
    """Documenta o formato único de erro no OpenAPI (Spec 034, R5).

    O FastAPI injeta `HTTPValidationError` na resposta `422` de toda rota
    com parâmetros; aqui essas respostas passam a apontar para
    `ErrorResponse`. O resultado fica em `app.openapi_schema` (gerado uma vez).
    """
    from pivma.core.schemas.common import (  # noqa: PLC0415
        ErrorResponse,
    )

    original = app.openapi

    def openapi() -> dict:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = original()
        components = schema.setdefault('components', {}).setdefault(
            'schemas', {}
        )
        error_schema = ErrorResponse.model_json_schema(
            ref_template='#/components/schemas/{model}'
        )
        components.update(error_schema.pop('$defs', {}))
        components['ErrorResponse'] = error_schema
        for name in _VALIDATION_SCHEMAS:
            components.pop(name, None)
        for operations in schema.get('paths', {}).values():
            for operation in operations.values():
                response = operation.get('responses', {}).get('422')
                if response is not None:
                    response['content'] = {
                        'application/json': {'schema': {'$ref': _ERROR_REF}}
                    }
        app.openapi_schema = schema
        return schema

    app.openapi = openapi
