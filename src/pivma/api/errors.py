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

from pivma.core.attachment_service import AttachmentError
from pivma.core.errors import field_errors, generic_error
from pivma.core.process_engine import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

logger = logging.getLogger(__name__)

_FRAMEWORK_DETAILS = frozenset({'Not Found', 'Method Not Allowed'})

_ATTACHMENT_ERROR_STATUS = {
    'empty_file': HTTPStatus.BAD_REQUEST,
    'file_too_large': HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
    'extension_not_allowed': HTTPStatus.UNPROCESSABLE_ENTITY,
}

# Exceções de domínio que `domain_http_error` traduz.
DOMAIN_ERRORS = (
    AttachmentError,
    NotFoundError,
    AuthorizationError,
    ConflictError,
    ValidationError,
)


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


def domain_error(status: int, exc: Exception) -> HTTPException:
    """Erro a partir de uma exceção de domínio: usa o `code` dela, se houver.

    A mensagem da exceção de domínio é escrita para o usuário, em português.
    """
    code = getattr(exc, 'code', None) or generic_error(status)[0]
    return api_error(status, code, str(exc))


def attachment_http_error(error: AttachmentError) -> HTTPException:
    status = _ATTACHMENT_ERROR_STATUS.get(
        error.code, HTTPStatus.UNPROCESSABLE_ENTITY
    )
    return api_error(status, error.code, error.message)


def domain_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AttachmentError):
        return attachment_http_error(exc)
    if isinstance(exc, NotFoundError):
        return domain_error(HTTPStatus.NOT_FOUND, exc)
    if isinstance(exc, AuthorizationError):
        return domain_error(HTTPStatus.FORBIDDEN, exc)
    if isinstance(exc, ConflictError):
        return api_error(
            HTTPStatus.CONFLICT, exc.code or 'invalid_transition', str(exc)
        )
    if isinstance(exc, ValidationError):
        return api_error(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            exc.code or 'validation_error',
            str(exc),
            **getattr(exc, 'extra', {}),
        )
    raise exc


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
