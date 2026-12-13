"""Arquivos em disco, sob ``Settings.ATTACHMENTS_DIR``.

Grava em blocos, calcula a soma de verificação e não interpreta o conteúdo.
"""

import hashlib
import logging
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

from pivma.infra.settings import Settings

logger = logging.getLogger(__name__)

_CHUNK_BYTES = 1024 * 1024


class FileTooLargeError(Exception):
    """O conteúdo passou do limite de tamanho."""


class EmptyFileError(Exception):
    """O conteúdo está vazio."""


class ReadableFile(Protocol):
    async def read(self, size: int = -1) -> bytes: ...


def attachment_relpath(process_id: UUID, artifact_id: UUID, ext: str) -> str:
    return f'{process_id}/{artifact_id}.{ext}'


def attachment_abspath(settings: Settings, relpath: str) -> Path:
    return Path(settings.ATTACHMENTS_DIR) / relpath


async def _write_chunks(
    source: ReadableFile, handle: Any, max_bytes: int
) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    while chunk := await source.read(_CHUNK_BYTES):
        size += len(chunk)
        if size > max_bytes:
            raise FileTooLargeError
        digest.update(chunk)
        handle.write(chunk)
    return size, digest.hexdigest()


async def write_file(
    source: ReadableFile, dest: Path, max_bytes: int
) -> tuple[int, str]:
    """Grava ``source`` em ``dest`` em blocos, retornando (tamanho, sha256).

    Aborta sem deixar arquivo parcial se exceder ``max_bytes`` ou se o
    conteúdo estiver vazio.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with dest.open('wb') as handle:
            size, checksum = await _write_chunks(source, handle, max_bytes)
    except FileTooLargeError:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise EmptyFileError
    return size, checksum


def remove_file_best_effort(path: Path | str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        logger.warning('attachment.disk_cleanup_failed path=%s', path)
