"""Regras dos anexos de campo de formulário (Spec 016).

O conteúdo do arquivo nunca é interpretado nem enviado a serviços externos
(inclusive o provedor de IA); aqui só se valida extensão declarada e tamanho.
A gravação em disco fica em ``pivma.infra.storage``.
"""

from pathlib import Path
from typing import Protocol

from pivma.core.errors import DomainError
from pivma.infra.db.models import FormField
from pivma.infra.settings import Settings
from pivma.infra.storage import EmptyFileError, FileTooLargeError, write_file

_BYTES_PER_MB = 1024 * 1024


class Upload(Protocol):
    """O que o core usa de um arquivo enviado; ``UploadFile`` atende."""

    filename: str | None

    async def read(self, size: int = -1) -> bytes: ...


class AttachmentError(DomainError):
    """Erro de validação/gravação de anexo, com código estável para o HTTP."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message, code=code)


def resolve_allowed_extensions(
    field: FormField, settings: Settings
) -> set[str]:
    """Extensões aceitas: as do campo (`allowed_extensions`) ou o padrão."""
    rules = field.validation_rules or {}
    declared = rules.get('allowed_extensions')
    source = declared or settings.ATTACHMENT_DEFAULT_EXTENSIONS
    return {str(ext).lower().lstrip('.') for ext in source}


def resolve_max_bytes(field: FormField, settings: Settings) -> int:
    """Teto de tamanho: `max_size_mb` do campo ou o padrão do sistema."""
    rules = field.validation_rules or {}
    mb = rules.get('max_size_mb')
    if not isinstance(mb, (int, float)) or isinstance(mb, bool) or mb <= 0:
        mb = settings.ATTACHMENT_MAX_SIZE_MB
    return int(mb * _BYTES_PER_MB)


def file_extension(filename: str | None) -> str:
    return Path(filename or '').suffix.lower().lstrip('.')


def validate_extension(filename: str | None, allowed: set[str]) -> str:
    ext = file_extension(filename)
    if not ext or ext not in allowed:
        raise AttachmentError(
            'extension_not_allowed',
            'Extensão de arquivo não permitida para este campo.',
        )
    return ext


async def store_upload(
    upload: Upload, dest: Path, max_bytes: int
) -> tuple[int, str]:
    """Grava o upload e traduz a recusa do arquivo em ``AttachmentError``."""
    try:
        return await write_file(upload, dest, max_bytes)
    except FileTooLargeError as error:
        raise AttachmentError(
            'file_too_large',
            'Arquivo acima do limite de tamanho permitido.',
        ) from error
    except EmptyFileError as error:
        raise AttachmentError(
            'empty_file', 'Arquivo vazio ou ausente.'
        ) from error
