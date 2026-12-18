"""Envio dos resultados da bancada (Spec 055, US1; issue #30).

O laboratório participante envia o arquivo de resultados (CSV ou Excel) na
execução vigente de ``results_upload``. Cada upload cria ou substitui o
rascunho da execução, com a prévia dos erros por linha e coluna; a
confirmação grava o envio e conclui a execução pelo motor (research R9).

A leitura (``parse_results_file``) e a validação (``validate_results``) são
separadas: a validação é uma função pura, testada sem banco (research R8).
Nenhuma mensagem repete o valor de uma célula nem nomeia o laboratório dono
de um código alheio (constituição III).
"""

import csv
import io
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from typing import Any
from uuid import UUID

from openpyxl import load_workbook
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.access.authorization import (
    LABORATORY_RUN_NOT_FOUND,
    AccessLevel,
    effective_laboratory_ids,
    require_activity_access,
    require_laboratory_run_access,
    user_cargos,
)
from pivma.core.errors import ConflictError, NotFoundError, ValidationError
from pivma.core.references import laboratory_refs, user_refs
from pivma.core.schemas.catalog import MAX_INTEGER
from pivma.core.schemas.common import UserRef
from pivma.core.services.catalog.collection_templates import (
    CSV_MEDIA_TYPE,
    RESERVED_COLUMN_KEYS,
    XLSX_MEDIA_TYPE,
    active_columns,
    file_header,
    get_template,
    render_csv,
    render_xlsx,
)
from pivma.core.services.execution.laboratory_runs import (
    complete_laboratory_run,
)
from pivma.core.services.processes.attachments import (
    AttachmentError,
    Upload,
    store_upload,
    validate_extension,
)
from pivma.core.workflow import laboratory
from pivma.core.workflow.engine import (
    ensure_process_mutable,
    lock_process,
    utc_now,
)
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Artifact,
    AuditEvent,
    BlindSampleCode,
    CollectionTemplate,
    CollectionTemplateColumn,
    LaboratoryResultSubmission,
    ProcessInstance,
)
from pivma.infra.settings import Settings
from pivma.infra.storage import (
    attachment_abspath,
    attachment_relpath,
    remove_file_best_effort,
)

RESULTS_KEY = 'results_upload'
RESULTS_FILE_KEY = 'results_file'
RESULTS_MIME = {'csv': 'text/csv', 'xlsx': XLSX_MEDIA_TYPE}
RESULTS_MAX_BYTES = 5 * 1024 * 1024
SUBMITTED = 'SUBMITTED'
SUPERSEDED = 'SUPERSEDED'
DRAFT_NOT_FOUND = 'Nenhum rascunho de resultados nesta execução.'
MAX_PREVIEW_ERRORS = 500
MAX_RESULT_ROWS = 10_000
CODE_KEY, EXPERIMENT_KEY, REPLICATE_KEY = RESERVED_COLUMN_KEYS
INVALID_FILE = 'invalid_results_file'
_DECIMAL = re.compile(r'[+-]?(\d+([.,]\d*)?|[.,]\d+)')
_INTEGER = re.compile(r'[+-]?\d+')
_ISO_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')
_BR_DATE = re.compile(r'\d{2}/\d{2}/\d{4}')

Cell = str | int | float | Decimal | date | datetime | bool | None
Row = tuple[int, list[Cell]]


# ---------------------------------------------------------------------------
# Leitura do arquivo (research R7)
# ---------------------------------------------------------------------------


def _invalid_file(message: str) -> ValidationError:
    return ValidationError(message, code=INVALID_FILE)


def _blank(value: Cell) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _trim(cells: Iterable[Cell]) -> list[Cell]:
    """Células sem as vazias do fim da linha."""
    trimmed = list(cells)
    while trimmed and _blank(trimmed[-1]):
        trimmed.pop()
    return trimmed


def _header_and_rows(
    records: Iterator[Row],
) -> tuple[list[str], list[Row]]:
    """Cabeçalho no primeiro registro; linhas vazias puladas.

    Cada registro chega com a linha do arquivo em que começa.
    """
    first = _trim(next(records, (1, []))[1])
    if not first:
        raise _invalid_file('O arquivo não tem a linha de cabeçalho.')
    header = ['' if cell is None else str(cell).strip() for cell in first]
    rows: list[Row] = []
    for line, cells in records:
        trimmed = _trim(cells)
        if not trimmed:
            continue
        if len(rows) == MAX_RESULT_ROWS:
            raise _invalid_file(
                f'O arquivo passa de {MAX_RESULT_ROWS} linhas de dados.'
            )
        rows.append((line, trimmed))
    return header, rows


def _csv_records(path: Path) -> Iterator[Row]:
    raw = path.read_bytes()
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('latin-1')
    first_line = text.split('\n', 1)[0]
    delimiter = ';' if ';' in first_line else ','
    reader = csv.reader(io.StringIO(text, newline=''), delimiter=delimiter)
    # Uma célula entre aspas pode ocupar várias linhas: o registro seguinte
    # começa depois da última linha lida, não no número de registros.
    start = 1
    try:
        for record in reader:
            cells: list[Cell] = list(record)
            yield start, cells
            start = reader.line_num + 1
    except csv.Error as exc:
        raise _invalid_file('Não foi possível ler o arquivo CSV.') from exc


def _xlsx_records(path: Path) -> Iterator[Row]:
    # Planilha enviada por usuário: qualquer falha do openpyxl ao abrir ou
    # percorrer o arquivo significa arquivo ilegível. O parser XML é o do
    # `defusedxml` (research R7).
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise _invalid_file('Não foi possível abrir a planilha.') from exc
    try:
        sheet = workbook.worksheets[0]
        for line, row in enumerate(sheet.iter_rows(values_only=True), 1):
            yield line, list(row)
    except Exception as exc:
        raise _invalid_file('Não foi possível ler a planilha.') from exc
    finally:
        workbook.close()


def parse_results_file(
    path: Path, extension: str
) -> tuple[list[str], list[Row]]:
    """Cabeçalho e linhas de dados (número da linha no arquivo, células).

    CSV em UTF-8 (com ou sem BOM) ou ISO-8859-1, separado por `;` quando o
    cabeçalho tem `;` e por `,` nos demais casos. XLSX: a primeira aba, com
    os valores gravados das fórmulas.
    """
    records = _csv_records(path) if extension == 'csv' else _xlsx_records(path)
    return _header_and_rows(records)


# ---------------------------------------------------------------------------
# Validação e normalização (research R8)
# ---------------------------------------------------------------------------


def _error(
    line: int | None, column: str | None, code: str, message: str
) -> dict[str, Any]:
    return {'line': line, 'column': column, 'code': code, 'message': message}


def _header_errors(header: list[str], expected: list[str]) -> list[dict]:
    """Um erro por coluna faltando, sobrando ou fora do lugar."""
    errors = [
        _error(1, key, 'header_mismatch', 'Coluna ausente no cabeçalho.')
        for key in expected
        if key not in header
    ]
    seen: set[str] = set()
    for position, key in enumerate(header, start=1):
        if key not in expected or key in seen:
            errors.append(
                _error(
                    1,
                    None,
                    'header_mismatch',
                    f'A coluna {position} do cabeçalho não pertence ao '
                    'template.',
                )
            )
        seen.add(key)
    present = [key for key in expected if key in header]
    found = list(dict.fromkeys(k for k in header if k in expected))
    errors.extend(
        _error(
            1,
            key,
            'header_mismatch',
            f'Coluna fora de ordem; a posição esperada é '
            f'{expected.index(key) + 1}.',
        )
        for key, actual in zip(present, found, strict=True)
        if key != actual
    )
    return errors


def _parse_integer(value: Cell, minimum: int | None) -> int | None:
    """Inteiro sem casas decimais, ou `None` se inválido."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float) and value.is_integer():
        number = int(value)
    elif isinstance(value, str) and _INTEGER.fullmatch(value.strip()):
        number = int(value.strip())
    else:
        return None
    low = -MAX_INTEGER if minimum is None else minimum
    return number if low <= number <= MAX_INTEGER else None


def _parse_decimal(value: Cell) -> str | None:
    """Texto canônico com ponto (`1,50` vira `1.5`), ou `None`."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        text = str(value)
    elif isinstance(value, str) and _DECIMAL.fullmatch(value.strip()):
        text = value.strip().replace(',', '.')
    else:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    if number == 0:
        return '0'
    # A precisão padrão (28 dígitos) arredondaria o valor: o contexto local
    # cabe todos os dígitos recebidos, e só os zeros à direita caem.
    with localcontext(prec=len(number.as_tuple().digits)):
        return format(number.normalize(), 'f')


def _parse_date(value: Cell) -> str | None:
    """`AAAA-MM-DD`, ou `None`."""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    text = value.strip() if isinstance(value, str) else ''
    formats = {_ISO_DATE: '%Y-%m-%d', _BR_DATE: '%d/%m/%Y'}
    pattern = next((p for p in formats if p.fullmatch(text)), None)
    if pattern is None:
        return None
    try:
        return datetime.strptime(text, formats[pattern]).date().isoformat()
    except ValueError:
        return None


def _parse_select(value: Cell, options: list[str]) -> str | None:
    wanted = str(value).strip().casefold()
    return next(
        (option for option in options if option.strip().casefold() == wanted),
        None,
    )


def _parse_cell(value: Cell, column: CollectionTemplateColumn) -> Any:
    """Valor normalizado da coluna do template, ou `None` se inválido."""
    match column.column_type:
        case 'integer':
            return _parse_integer(value, None)
        case 'decimal':
            return _parse_decimal(value)
        case 'date':
            return _parse_date(value)
        case 'select':
            return _parse_select(value, column.options or [])
        case _:
            return str(value).strip()


INVALID_MESSAGES = {
    'integer': 'Valor inteiro inválido.',
    'decimal': 'Valor decimal inválido.',
    'date': 'Data inválida; use AAAA-MM-DD ou DD/MM/AAAA.',
    'select': 'Valor fora das opções da coluna.',
    'text': 'Valor de texto inválido.',
    'reserved': 'Deve ser um número inteiro maior ou igual a 1.',
}


def _row_values(
    line: int,
    cells: list[Cell],
    header: list[str],
    columns: dict[str, CollectionTemplateColumn],
    codes: set[str],
) -> tuple[dict[str, Any], list[dict]]:
    """Valores normalizados de uma linha e os erros das células."""
    errors = []
    if len(cells) > len(header):
        errors.append(
            _error(
                line,
                None,
                'invalid_value',
                'A linha tem mais células que o cabeçalho.',
            )
        )
    padded = cells + [None] * (len(header) - len(cells))
    values: dict[str, Any] = {}
    for key, value in zip(header, padded, strict=False):
        column = columns.get(key)
        required = column is None or column.required
        if _blank(value):
            values[key] = None
            if required:
                errors.append(
                    _error(
                        line,
                        key,
                        'required_missing',
                        'Preenchimento obrigatório.',
                    )
                )
            continue
        if key == CODE_KEY:
            code = str(value).strip().upper()
            values[key] = code if code in codes else None
            if values[key] is None:
                errors.append(
                    _error(
                        line,
                        key,
                        'unknown_code',
                        'Código de amostra fora dos frascos deste '
                        'laboratório.',
                    )
                )
            continue
        if column is None:
            parsed = _parse_integer(value, 1)
            kind = 'reserved'
        else:
            parsed = _parse_cell(value, column)
            kind = column.column_type
        values[key] = parsed
        if parsed is None:
            errors.append(
                _error(line, key, 'invalid_value', INVALID_MESSAGES[kind])
            )
    return values, errors


def _coverage_errors(
    normalized: list[dict[str, Any]],
    codes: Iterable[str],
    min_experiments: int,
    min_replicates: int,
) -> list[dict]:
    """Linha repetida e, por código, ausência e mínimos de experimentos e
    réplicas (só as linhas com código, experimento e réplica válidos)."""
    errors = []
    seen: set[tuple] = set()
    replicates: dict[str, dict[int, set[int]]] = defaultdict(
        lambda: defaultdict(set)
    )
    for row in normalized:
        values = row['values']
        key = (
            values.get(CODE_KEY),
            values.get(EXPERIMENT_KEY),
            values.get(REPLICATE_KEY),
        )
        if None in key:
            continue
        if key in seen:
            errors.append(
                _error(
                    row['line'],
                    None,
                    'duplicate_row',
                    'Código, experimento e réplica repetidos em outra linha.',
                )
            )
            continue
        seen.add(key)
        code, experiment, replicate = key
        replicates[code][experiment].add(replicate)
    for code in sorted(codes):
        experiments = replicates.get(code)
        if not experiments:
            errors.append(
                _error(
                    None,
                    None,
                    'missing_code',
                    f'O código {code} não tem linhas no arquivo.',
                )
            )
            continue
        if len(experiments) < min_experiments:
            errors.append(
                _error(
                    None,
                    None,
                    'below_min_experiments',
                    f'O código {code} tem {len(experiments)} experimentos; '
                    f'o mínimo é {min_experiments}.',
                )
            )
        errors.extend(
            _error(
                None,
                None,
                'below_min_replicates',
                f'O código {code} tem {len(found)} réplicas no experimento '
                f'{experiment}; o mínimo é {min_replicates}.',
            )
            for experiment, found in sorted(experiments.items())
            if len(found) < min_replicates
        )
    return errors


def _by_line(errors: list[dict]) -> list[dict]:
    """Erros por linha; os de código inteiro (sem linha) por último."""
    return sorted(errors, key=lambda e: (e['line'] is None, e['line'] or 0))


def validate_results(  # noqa: PLR0913, PLR0917
    header: list[str],
    rows: list[Row],
    columns: list[CollectionTemplateColumn],
    codes: Iterable[str],
    min_experiments: int,
    min_replicates: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """Linhas normalizadas, os primeiros erros por linha e o total de erros.

    Cabeçalho diferente de `codigo_amostra`, `experimento`, `replica` e as
    chaves das colunas por posição para a validação ali (FR-008).
    """
    codes = set(codes)
    expected = [
        *RESERVED_COLUMN_KEYS,
        *(c.key for c in sorted(columns, key=lambda c: c.position)),
    ]
    errors = _header_errors(header, expected)
    if errors:
        return [], errors[:MAX_PREVIEW_ERRORS], len(errors)
    by_key = {column.key: column for column in columns}
    normalized = []
    for line, cells in rows:
        values, row_errors = _row_values(line, cells, header, by_key, codes)
        normalized.append({'line': line, 'values': values})
        errors.extend(row_errors)
    errors.extend(
        _coverage_errors(normalized, codes, min_experiments, min_replicates)
    )
    return normalized, _by_line(errors)[:MAX_PREVIEW_ERRORS], len(errors)


# ---------------------------------------------------------------------------
# Acesso (research R6)
# ---------------------------------------------------------------------------


async def bench_activity(
    session: AsyncSession, process_id: UUID, key: str
) -> ActivityInstance:
    """Atividade da bancada do processo não excluído, ou 404."""
    act = await session.scalar(
        select(ActivityInstance)
        .join(
            ProcessInstance,
            ProcessInstance.id == ActivityInstance.process_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == key,
            ActivityInstance.deleted_at.is_(None),
            ProcessInstance.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    if act is None:
        raise NotFoundError(f'Atividade {key!r} não encontrada.')
    return act


async def reachable_laboratories(
    session: AsyncSession, process_id: UUID, user_id: UUID, key: str
) -> tuple[ActivityInstance, set[UUID] | None]:
    """Atividade e laboratórios cuja leitura o usuário alcança.

    Sem `view` na matriz, 404 (`require_activity_access`). `None` quando a
    matriz dá a leitura em todos os laboratórios; senão, os laboratórios em
    que o usuário é participante efetivo.
    """
    act = await bench_activity(session, process_id, key)
    await require_activity_access(session, user_id, act, 'view')
    cargos = await user_cargos(session, user_id, process_id)
    if current_access_matrix().reaches_all_laboratories(cargos, key, 'view'):
        return act, None
    return act, await effective_laboratory_ids(session, user_id, process_id)


def ensure_reaches(
    laboratories: set[UUID] | None, laboratory_id: UUID
) -> None:
    """Laboratório fora do alcance: a resposta de laboratório sem execução
    (Spec 037, FR-001; FR-023)."""
    if laboratories is not None and laboratory_id not in laboratories:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)


async def own_run(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    key: str,
    level: AccessLevel,
) -> tuple[ActivityInstance, ActivityRun]:
    """Execução vigente do laboratório de quem chama.

    Primeiro a matriz: sem `view`, 404; com `view` e sem `edit` numa
    escrita, 403. Depois o único laboratório efetivo do usuário (Spec 052)
    e a execução vigente dele; sem eles, a resposta de laboratório sem
    execução. Por fim, o escopo de laboratório da execução.
    """
    act = await bench_activity(session, process_id, key)
    await require_activity_access(session, user_id, act, level)
    laboratories = await effective_laboratory_ids(session, user_id, process_id)
    if len(laboratories) != 1:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    run = await laboratory.current_run(session, act.id, laboratories.pop())
    if run is None:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    await require_laboratory_run_access(session, user_id, act, run, level)
    return act, run


async def lock_open_run(
    session: AsyncSession,
    process_id: UUID,
    act: ActivityInstance,
    run: ActivityRun,
) -> tuple[ProcessInstance, ActivityRun]:
    """Trava o processo e relê a execução, que precisa estar em andamento.

    A trava serializa upload, confirmação, dispensa e reabertura (R9).
    """
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    current = await laboratory.current_run(session, act.id, laboratory_of(run))
    if current is None or current.status != 'IN_PROGRESS':
        raise ConflictError(
            'A execução deste laboratório não está em andamento.',
            code='invalid_transition',
        )
    return process, current


def laboratory_of(run: ActivityRun) -> UUID:
    """Laboratório da execução; execução sem laboratório não é da bancada."""
    if run.laboratory_id is None:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    return run.laboratory_id


async def stored_artifact(
    session: AsyncSession, artifact_id: UUID | None
) -> Artifact:
    """Artefato gravado; ausente, a mesma resposta de arquivo inexistente."""
    artifact = (
        await session.get(Artifact, artifact_id) if artifact_id else None
    )
    if artifact is None:
        raise NotFoundError('Arquivo não encontrado.')
    return artifact


def author(users: dict[UUID, UserRef], user_id: UUID | None) -> UserRef:
    """Autor de um registro confirmado, que sempre o tem."""
    if user_id is None:
        raise RuntimeError('Registro confirmado sem autor.')
    return users[user_id]


def artifact_filename(artifact: Artifact) -> str:
    meta = artifact.metadata_payload or {}
    return meta.get('original_filename') or artifact.name


def artifact_path(settings: Settings, artifact: Artifact) -> Path:
    path = attachment_abspath(settings, artifact.file_path or '')
    if not artifact.file_path or not path.is_file():
        raise NotFoundError('Arquivo não encontrado.')
    return path


# ---------------------------------------------------------------------------
# Template de coleta do processo (FR-006)
# ---------------------------------------------------------------------------


async def process_collection_template(
    session: AsyncSession, process_id: UUID
) -> CollectionTemplate:
    template_id = await session.scalar(
        select(ProcessInstance.collection_template_id).where(
            ProcessInstance.id == process_id
        )
    )
    if template_id is None:
        raise ConflictError(
            'O processo não tem template de coleta vinculado.',
            code='collection_template_missing',
        )
    return await get_template(session, template_id)


async def template_for_process(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    await reachable_laboratories(session, process_id, user_id, RESULTS_KEY)
    template = await process_collection_template(session, process_id)
    columns = await active_columns(session, template.id)
    return {
        'collection_template': {'id': template.id, 'name': template.name},
        'min_experiments': template.min_experiments,
        'min_replicates': template.min_replicates,
        'reserved_columns': list(RESERVED_COLUMN_KEYS),
        'columns': [
            {
                'key': c.key,
                'label': c.label,
                'column_type': c.column_type,
                'required': c.required,
                'options': c.options,
                'position': c.position,
            }
            for c in columns
        ],
    }


async def template_file(
    session: AsyncSession, process_id: UUID, user_id: UUID, file_format: str
) -> tuple[bytes, str, CollectionTemplate]:
    """Arquivo-modelo da Spec 041, só com o cabeçalho."""
    await reachable_laboratories(session, process_id, user_id, RESULTS_KEY)
    template = await process_collection_template(session, process_id)
    header = file_header(await active_columns(session, template.id))
    if file_format == 'csv':
        return render_csv(header), CSV_MEDIA_TYPE, template
    return render_xlsx(header), XLSX_MEDIA_TYPE, template


# ---------------------------------------------------------------------------
# Rascunho e confirmação (research R9)
# ---------------------------------------------------------------------------


async def _run_submission(
    session: AsyncSession, run_id: UUID
) -> LaboratoryResultSubmission | None:
    return await session.scalar(
        select(LaboratoryResultSubmission)
        .where(
            LaboratoryResultSubmission.activity_run_id == run_id,
            LaboratoryResultSubmission.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


async def _laboratory_codes(
    session: AsyncSession, process_id: UUID, laboratory_id: UUID
) -> list[str]:
    """Códigos ativos do laboratório: os frascos recebidos e em uso."""
    return list(
        await session.scalars(
            select(BlindSampleCode.code).where(
                BlindSampleCode.process_instance_id == process_id,
                BlindSampleCode.laboratory_id == laboratory_id,
                BlindSampleCode.deleted_at.is_(None),
            )
        )
    )


async def _draft_public(
    session: AsyncSession,
    submission: LaboratoryResultSubmission,
    run: ActivityRun,
) -> dict[str, Any]:
    artifact = await stored_artifact(session, submission.artifact_id)
    laboratories = await laboratory_refs(session, [submission.laboratory_id])
    return {
        'id': submission.id,
        'status': submission.status,
        'run_number': run.run_number,
        'laboratory': laboratories[submission.laboratory_id],
        'filename': artifact_filename(artifact),
        'file_format': submission.file_format,
        'row_count': submission.row_count,
        'error_count': submission.error_count,
        'errors': submission.errors,
        'file_id': submission.artifact_id,
        'uploaded_at': artifact.created_at,
    }


async def _store_results_file(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    run: ActivityRun,
    user_id: UUID,
    upload: Upload,
    extension: str,
) -> tuple[Artifact, Path]:
    """Grava o arquivo como `Artifact` da execução; em erro, desfaz tudo."""
    artifact = Artifact(
        process_instance_id=process_id,
        activity_run_id=run.id,
        key=RESULTS_FILE_KEY,
        name=(upload.filename or f'resultados.{extension}')[:255],
        mime_type=RESULTS_MIME[extension],
        metadata_payload={
            'original_filename': upload.filename,
            'extension': extension,
            'laboratory_id': str(run.laboratory_id),
        },
    )
    artifact.set_creation_audit(user_id)
    session.add(artifact)
    await session.flush()
    relpath = attachment_relpath(process_id, artifact.id, extension)
    artifact.file_path = relpath
    path = attachment_abspath(settings, relpath)
    try:
        artifact.file_size, artifact.checksum_sha256 = await store_upload(
            upload, path, RESULTS_MAX_BYTES
        )
    except AttachmentError:
        await session.rollback()
        raise
    return artifact, path


async def upload_draft(
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    upload: Upload,
) -> dict[str, Any]:
    """Cria ou substitui o rascunho da execução vigente (FR-007 a FR-011)."""
    act, run = await own_run(session, process_id, user_id, RESULTS_KEY, 'edit')
    _, run = await lock_open_run(session, process_id, act, run)
    template = await process_collection_template(session, process_id)
    extension = validate_extension(upload.filename, set(RESULTS_MIME))
    artifact, path = await _store_results_file(
        session, settings, process_id, run, user_id, upload, extension
    )
    try:
        header, rows = parse_results_file(path, extension)
    except ValidationError:
        await session.rollback()
        # Nenhum registro aponta para o arquivo gravado (research R7).
        remove_file_best_effort(path)
        raise
    normalized, errors, error_count = validate_results(
        header,
        rows,
        await active_columns(session, template.id),
        await _laboratory_codes(session, process_id, laboratory_of(run)),
        template.min_experiments,
        template.min_replicates,
    )

    submission = await _run_submission(session, run.id)
    if submission is None:
        submission = LaboratoryResultSubmission(
            process_instance_id=process_id,
            activity_run_id=run.id,
            laboratory_id=run.laboratory_id,
            artifact_id=artifact.id,
            file_format=extension,
            row_count=len(rows),
            error_count=error_count,
            rows=normalized,
            errors=errors,
        )
        submission.set_creation_audit(user_id)
        session.add(submission)
    else:
        previous = await stored_artifact(session, submission.artifact_id)
        previous.status = SUPERSEDED
        previous.set_update_audit(user_id)
        submission.artifact_id = artifact.id
        submission.file_format = extension
        submission.row_count = len(rows)
        submission.error_count = error_count
        submission.rows = normalized
        submission.errors = errors
        submission.set_update_audit(user_id)
    await session.flush()
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='RESULTS_DRAFT_UPLOADED',
            context_data={
                'laboratory_id': str(run.laboratory_id),
                'submission_id': str(submission.id),
                'artifact_id': str(artifact.id),
                'row_count': len(rows),
                'error_count': error_count,
            },
        )
    )
    return await _draft_public(session, submission, run)


async def _own_submission(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[LaboratoryResultSubmission, ActivityRun]:
    _act, run = await own_run(
        session, process_id, user_id, RESULTS_KEY, 'view'
    )
    submission = await _run_submission(session, run.id)
    if submission is None:
        raise NotFoundError(DRAFT_NOT_FOUND, code='results_draft_not_found')
    return submission, run


async def get_draft(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Registro da execução vigente, em qualquer estado; só o laboratório."""
    submission, run = await _own_submission(session, process_id, user_id)
    return await _draft_public(session, submission, run)


def _ensure_same_file(
    submission: LaboratoryResultSubmission, file_id: UUID
) -> None:
    """Recusa quem revisou um arquivo que outro envio já substituiu."""
    if submission.artifact_id != file_id:
        raise ConflictError(
            'O rascunho mudou depois desta prévia; revise o arquivo atual.',
            code='results_draft_changed',
        )


async def draft_rows(
    session: AsyncSession, process_id: UUID, user_id: UUID, file_id: UUID
) -> list[dict[str, Any]]:
    """Linhas do rascunho; `file_id` garante que todas as páginas são dele."""
    submission, _ = await _own_submission(session, process_id, user_id)
    _ensure_same_file(submission, file_id)
    return submission.rows


async def submit_draft(
    session: AsyncSession, process_id: UUID, user_id: UUID, file_id: UUID
) -> dict[str, Any]:
    """Confirma o rascunho sem erro e conclui a execução (FR-012, FR-013).

    `file_id` é o arquivo da prévia que o laboratório revisou: se outro
    envio o substituiu, a confirmação é recusada.
    """
    act, run = await own_run(session, process_id, user_id, RESULTS_KEY, 'edit')
    _, run = await lock_open_run(session, process_id, act, run)
    submission = await _run_submission(session, run.id)
    if submission is None:
        raise NotFoundError(DRAFT_NOT_FOUND, code='results_draft_not_found')
    _ensure_same_file(submission, file_id)
    if submission.error_count > 0:
        raise ConflictError(
            'O rascunho tem erros; corrija o arquivo e envie de novo.',
            code='results_draft_invalid',
        )
    submission.status = SUBMITTED
    submission.submitted_at = utc_now()
    submission.submitted_by = user_id
    submission.set_update_audit(user_id)
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='RESULTS_SUBMITTED',
            context_data={
                'laboratory_id': str(run.laboratory_id),
                'submission_id': str(submission.id),
                'row_count': submission.row_count,
            },
        )
    )
    await complete_laboratory_run(
        session, process_id, RESULTS_KEY, laboratory_of(run), user_id
    )
    await session.flush()
    return await _submission_public(session, submission, run.run_number)


# ---------------------------------------------------------------------------
# Consulta dos envios confirmados (FR-014, FR-015)
# ---------------------------------------------------------------------------


def _latest_submitted(
    laboratory_ids: set[UUID] | None, process_id: UUID
) -> Select:
    """Último envio confirmado de cada laboratório, com o número da
    execução."""
    stmt = (
        select(LaboratoryResultSubmission, ActivityRun.run_number)
        .join(
            ActivityRun,
            ActivityRun.id == LaboratoryResultSubmission.activity_run_id,
        )
        .where(
            LaboratoryResultSubmission.process_instance_id == process_id,
            LaboratoryResultSubmission.status == SUBMITTED,
            LaboratoryResultSubmission.deleted_at.is_(None),
        )
        .distinct(LaboratoryResultSubmission.laboratory_id)
        .order_by(
            LaboratoryResultSubmission.laboratory_id,
            LaboratoryResultSubmission.submitted_at.desc(),
        )
    )
    if laboratory_ids is not None:
        stmt = stmt.where(
            LaboratoryResultSubmission.laboratory_id.in_(laboratory_ids)
        )
    return stmt


async def _summaries(
    session: AsyncSession, rows: list[tuple[LaboratoryResultSubmission, int]]
) -> list[dict[str, Any]]:
    laboratories = await laboratory_refs(
        session, [submission.laboratory_id for submission, _ in rows]
    )
    items = [
        {
            'id': submission.id,
            'laboratory': laboratories[submission.laboratory_id],
            'run_number': run_number,
            'row_count': submission.row_count,
            'submitted_at': submission.submitted_at,
        }
        for submission, run_number in rows
    ]
    return sorted(items, key=lambda i: (i['laboratory'].name, str(i['id'])))


async def list_submissions(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> list[dict[str, Any]]:
    """Último envio confirmado de cada laboratório alcançado, por nome."""
    _act, laboratories = await reachable_laboratories(
        session, process_id, user_id, RESULTS_KEY
    )
    if laboratories is not None and not laboratories:
        return []
    rows = (
        await session.execute(_latest_submitted(laboratories, process_id))
    ).all()
    return await _summaries(session, [tuple(row) for row in rows])


async def _laboratory_submission(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> tuple[LaboratoryResultSubmission, int]:
    _act, laboratories = await reachable_laboratories(
        session, process_id, user_id, RESULTS_KEY
    )
    ensure_reaches(laboratories, laboratory_id)
    row = (
        await session.execute(_latest_submitted({laboratory_id}, process_id))
    ).first()
    if row is None:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    return row[0], row[1]


async def _submission_public(
    session: AsyncSession,
    submission: LaboratoryResultSubmission,
    run_number: int,
) -> dict[str, Any]:
    [summary] = await _summaries(session, [(submission, run_number)])
    artifact = await stored_artifact(session, submission.artifact_id)
    users = await user_refs(session, [submission.submitted_by])
    return {
        **summary,
        'file_format': submission.file_format,
        'filename': artifact_filename(artifact),
        'submitted_by': author(users, submission.submitted_by),
    }


async def get_submission(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> dict[str, Any]:
    submission, run_number = await _laboratory_submission(
        session, process_id, user_id, laboratory_id
    )
    return await _submission_public(session, submission, run_number)


async def submission_rows(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> list[dict[str, Any]]:
    submission, _ = await _laboratory_submission(
        session, process_id, user_id, laboratory_id
    )
    return submission.rows


async def submission_file(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> tuple[Artifact, Path]:
    """Arquivo original do envio confirmado."""
    submission, _ = await _laboratory_submission(
        session, process_id, user_id, laboratory_id
    )
    artifact = await stored_artifact(session, submission.artifact_id)
    return artifact, artifact_path(settings, artifact)
