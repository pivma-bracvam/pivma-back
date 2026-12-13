"""Destinação das amostras ao fim da bancada (Spec 055, US3; issue #31).

O laboratório participante consulta os frascos que recebeu, informa o
balanço de cada um (recebido = consumido + destinado), anexa o MTR opcional,
aceita o termo e envia. O envio grava o registro e conclui a execução de
``sample_disposal`` pelo motor (research R10).

O acesso segue ``execution.results``: escrita só na execução vigente do
próprio laboratório; leitura conforme a matriz, com a mesma resposta para o
laboratório fora do alcance e o laboratório sem registro (FR-023).
"""

from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.errors import ConflictError, NotFoundError, ValidationError
from pivma.core.process_engine import (
    LABORATORY_RUN_NOT_FOUND,
)
from pivma.core.references import laboratory_refs, user_refs
from pivma.core.schemas.samples import SampleDisposalSubmit
from pivma.core.services.execution.laboratory_runs import (
    complete_laboratory_run,
)
from pivma.core.services.execution.results import (
    SUPERSEDED,
    artifact_filename,
    artifact_path,
    author,
    ensure_reaches,
    laboratory_of,
    lock_open_run,
    own_run,
    reachable_laboratories,
    stored_artifact,
)
from pivma.core.services.processes.attachments import (
    AttachmentError,
    Upload,
    store_upload,
    validate_extension,
)
from pivma.core.services.samples.definition import SampleValidationError
from pivma.core.workflow.engine import utc_now
from pivma.infra.db.models import (
    ActivityRun,
    Artifact,
    AuditEvent,
    BlindSampleCode,
    SampleDisposal,
    SampleDisposalItem,
    SampleReceipt,
    StudySubstance,
)
from pivma.infra.settings import Settings
from pivma.infra.storage import (
    attachment_abspath,
    attachment_relpath,
    remove_file_best_effort,
)

DISPOSAL_KEY = 'sample_disposal'
MTR_KEY = 'sample_disposal_mtr'
MTR_MIME = 'application/pdf'
PDF_SIGNATURE = b'%PDF-'
_BYTES_PER_MB = 1024 * 1024
DISPOSAL_TERM_VERSION = 1
# Texto provisório até a redação do BraCVAM; não cita substância nem
# laboratório, porque o registro é lido por outros cargos (constituição III).
DISPOSAL_TERM_TEXT = (
    'Declaro, como responsável pelo laboratório, que as quantidades '
    'informadas correspondem ao material recebido, consumido nos ensaios e '
    'destinado, e que a destinação seguiu a legislação ambiental e '
    'sanitária aplicável e as orientações de manuseio do estudo.'
)


def _term() -> dict[str, Any]:
    return {'version': DISPOSAL_TERM_VERSION, 'text': DISPOSAL_TERM_TEXT}


def _attachment(artifact: Artifact) -> dict[str, Any]:
    return {
        'id': artifact.id,
        'filename': artifact_filename(artifact),
        'size': artifact.file_size,
        'uploaded_at': artifact.created_at,
    }


async def _received_vials(
    session: AsyncSession, process_id: UUID, laboratory_id: UUID
) -> list[tuple[BlindSampleCode, StudySubstance]]:
    """Frascos que o laboratório recebeu no processo, por código.

    Inclui o frasco antigo de um reenvio, cujo código foi excluído e que
    continua no laboratório (spec, Clarifications).
    """
    rows = await session.execute(
        select(BlindSampleCode, StudySubstance)
        .join(
            SampleReceipt,
            SampleReceipt.blind_sample_code_id == BlindSampleCode.id,
        )
        .join(
            StudySubstance, StudySubstance.id == BlindSampleCode.substance_id
        )
        .where(
            SampleReceipt.process_instance_id == process_id,
            SampleReceipt.laboratory_id == laboratory_id,
            SampleReceipt.deleted_at.is_(None),
        )
        .order_by(BlindSampleCode.code)
        .execution_options(skip_soft_delete_filter=True)
    )
    return [tuple(row) for row in rows.all()]


def _nominal(value: float | None) -> Decimal | None:
    return None if value is None else Decimal(str(value))


async def _current_mtr(session: AsyncSession, run_id: UUID) -> Artifact | None:
    return await session.scalar(
        select(Artifact)
        .where(
            Artifact.activity_run_id == run_id,
            Artifact.key == MTR_KEY,
            Artifact.status != SUPERSEDED,
            Artifact.deleted_at.is_(None),
        )
        .order_by(Artifact.created_at.desc())
        .limit(1)
    )


def _require_open(run: ActivityRun) -> None:
    if run.status != 'IN_PROGRESS':
        raise ConflictError(
            'A execução deste laboratório não está em andamento.',
            code='invalid_transition',
        )


# ---------------------------------------------------------------------------
# Inventário e MTR (FR-016, FR-020)
# ---------------------------------------------------------------------------


async def inventory(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Frascos recebidos, MTR vigente e termo, para o próprio laboratório."""
    _act, run = await own_run(
        session, process_id, user_id, DISPOSAL_KEY, 'view'
    )
    _require_open(run)
    laboratory_id = laboratory_of(run)
    vials = await _received_vials(session, process_id, laboratory_id)
    laboratories = await laboratory_refs(session, [laboratory_id])
    mtr = await _current_mtr(session, run.id)
    return {
        'laboratory': laboratories[laboratory_id],
        'run_number': run.run_number,
        'vials': [
            {
                'code': code.code,
                'nominal_quantity': _nominal(substance.vial_nominal_quantity),
                'unit': substance.vial_unit,
                'replaced': code.deleted_at is not None,
            }
            for code, substance in vials
        ],
        'mtr': _attachment(mtr) if mtr else None,
        'term': _term(),
    }


async def _store_mtr(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    run: ActivityRun,
    user_id: UUID,
    upload: Upload,
) -> tuple[Artifact, Path]:
    """Grava o PDF como `Artifact` da execução; em erro, desfaz tudo."""
    artifact = Artifact(
        process_instance_id=process_id,
        activity_run_id=run.id,
        key=MTR_KEY,
        name=(upload.filename or 'mtr.pdf')[:255],
        mime_type=MTR_MIME,
        metadata_payload={
            'original_filename': upload.filename,
            'extension': 'pdf',
            'laboratory_id': str(run.laboratory_id),
        },
    )
    artifact.set_creation_audit(user_id)
    session.add(artifact)
    await session.flush()
    relpath = attachment_relpath(process_id, artifact.id, 'pdf')
    artifact.file_path = relpath
    path = attachment_abspath(settings, relpath)
    try:
        artifact.file_size, artifact.checksum_sha256 = await store_upload(
            upload, path, settings.ATTACHMENT_MAX_SIZE_MB * _BYTES_PER_MB
        )
    except AttachmentError:
        await session.rollback()
        raise
    with path.open('rb') as stored:
        signature = stored.read(len(PDF_SIGNATURE))
    if signature != PDF_SIGNATURE:
        await session.rollback()
        remove_file_best_effort(path)
        raise ValidationError(
            'O arquivo não é um PDF válido.', code='invalid_mtr_file'
        )
    return artifact, path


async def attach_mtr(
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    upload: Upload,
) -> dict[str, Any]:
    """Anexa ou substitui o MTR em PDF da execução vigente."""
    act, run = await own_run(
        session, process_id, user_id, DISPOSAL_KEY, 'edit'
    )
    _, run = await lock_open_run(session, process_id, act, run)
    validate_extension(upload.filename, {'pdf'})
    previous = await _current_mtr(session, run.id)
    artifact, _ = await _store_mtr(
        session, settings, process_id, run, user_id, upload
    )
    if previous is not None:
        previous.status = SUPERSEDED
        previous.set_update_audit(user_id)
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='SAMPLE_DISPOSAL_MTR_ATTACHED',
            context_data={
                'laboratory_id': str(run.laboratory_id),
                'artifact_id': str(artifact.id),
            },
        )
    )
    await session.flush()
    return _attachment(artifact)


# ---------------------------------------------------------------------------
# Envio (FR-017 a FR-019)
# ---------------------------------------------------------------------------


def _check_inventory(
    sent: list[str], received: dict[str, BlindSampleCode]
) -> None:
    """O conjunto enviado tem de ser o dos frascos recebidos, sem repetir.

    A mensagem não repete códigos de fora do inventário, que podem ser de
    outro laboratório (constituição III).
    """
    repeated = len(sent) != len(set(sent))
    unknown = set(sent) - set(received)
    missing = sorted(set(received) - set(sent))
    if not (repeated or unknown or missing):
        return
    reasons = []
    if repeated:
        reasons.append('há código repetido')
    if unknown:
        reasons.append('há código que o laboratório não recebeu')
    if missing:
        reasons.append(f'faltam os frascos {", ".join(missing)}')
    raise ValidationError(
        'O envio não corresponde ao inventário: ' + '; '.join(reasons) + '.',
        code='inventory_mismatch',
    )


def _check_balance(data: SampleDisposalSubmit) -> None:
    message = 'Consumido mais destinado tem de ser igual ao recebido.'
    fields = [
        {
            'location': 'body',
            'field': f'items.{index}',
            'code': 'mass_balance_mismatch',
            'message': message,
        }
        for index, item in enumerate(data.items)
        if item.consumed_quantity + item.disposed_quantity
        != item.received_quantity
    ]
    if fields:
        raise SampleValidationError(
            'mass_balance_mismatch', message, fields=fields
        )


async def submit(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    data: SampleDisposalSubmit,
) -> dict[str, Any]:
    """Grava a destinação com o termo aceito e conclui a execução."""
    act, run = await own_run(
        session, process_id, user_id, DISPOSAL_KEY, 'edit'
    )
    _, run = await lock_open_run(session, process_id, act, run)
    if data.term_version != DISPOSAL_TERM_VERSION:
        # O aceite vale para o texto que o laboratório leu, não para o
        # vigente na hora do envio.
        raise ConflictError(
            'O termo de responsabilidade mudou; leia e aceite a versão atual.',
            code='disposal_term_outdated',
        )
    received = {
        code.code: code
        for code, _ in await _received_vials(
            session, process_id, laboratory_of(run)
        )
    }
    _check_inventory([item.code for item in data.items], received)
    _check_balance(data)
    mtr = await _current_mtr(session, run.id)
    disposal = SampleDisposal(
        process_instance_id=process_id,
        activity_run_id=run.id,
        laboratory_id=run.laboratory_id,
        term_version=DISPOSAL_TERM_VERSION,
        term_text=DISPOSAL_TERM_TEXT,
        term_accepted_at=utc_now(),
        mtr_artifact_id=mtr.id if mtr else None,
    )
    disposal.set_creation_audit(user_id)
    session.add(disposal)
    await session.flush()
    for item in data.items:
        row = SampleDisposalItem(
            disposal_id=disposal.id,
            blind_sample_code_id=received[item.code].id,
            received_quantity=item.received_quantity,
            consumed_quantity=item.consumed_quantity,
            disposed_quantity=item.disposed_quantity,
            unit=item.unit,
            method=item.method,
            tracking_code=item.tracking_code,
        )
        row.set_creation_audit(user_id)
        session.add(row)
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='SAMPLE_DISPOSAL_SUBMITTED',
            context_data={
                'laboratory_id': str(run.laboratory_id),
                'disposal_id': str(disposal.id),
                'item_count': len(data.items),
                'term_version': DISPOSAL_TERM_VERSION,
            },
        )
    )
    await complete_laboratory_run(
        session, process_id, DISPOSAL_KEY, laboratory_of(run), user_id
    )
    await session.flush()
    return await _disposal_public(session, disposal, run.run_number)


# ---------------------------------------------------------------------------
# Consulta (FR-021)
# ---------------------------------------------------------------------------


def _latest(laboratory_ids: set[UUID] | None, process_id: UUID) -> Select:
    """Registro da execução mais recente de cada laboratório, com o número
    da execução (um registro por execução)."""
    stmt = (
        select(SampleDisposal, ActivityRun.run_number)
        .join(ActivityRun, ActivityRun.id == SampleDisposal.activity_run_id)
        .where(
            SampleDisposal.process_instance_id == process_id,
            SampleDisposal.deleted_at.is_(None),
        )
        .distinct(SampleDisposal.laboratory_id)
        .order_by(SampleDisposal.laboratory_id, ActivityRun.run_number.desc())
    )
    if laboratory_ids is not None:
        stmt = stmt.where(SampleDisposal.laboratory_id.in_(laboratory_ids))
    return stmt


async def _summaries(
    session: AsyncSession, rows: list[tuple[SampleDisposal, int]]
) -> list[dict[str, Any]]:
    ids = [disposal.id for disposal, _ in rows]
    grouped = await session.execute(
        select(SampleDisposalItem.disposal_id, func.count())
        .where(SampleDisposalItem.disposal_id.in_(ids))
        .group_by(SampleDisposalItem.disposal_id)
    )
    counts: dict[UUID, int] = {
        disposal_id: count for disposal_id, count in grouped.all()
    }
    laboratories = await laboratory_refs(
        session, [disposal.laboratory_id for disposal, _ in rows]
    )
    items = [
        {
            'id': disposal.id,
            'laboratory': laboratories[disposal.laboratory_id],
            'run_number': run_number,
            'item_count': counts.get(disposal.id, 0),
            'submitted_at': disposal.created_at,
        }
        for disposal, run_number in rows
    ]
    return sorted(items, key=lambda i: (i['laboratory'].name, str(i['id'])))


async def list_disposals(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> list[dict[str, Any]]:
    """Último registro de cada laboratório alcançado, por nome."""
    _act, laboratories = await reachable_laboratories(
        session, process_id, user_id, DISPOSAL_KEY
    )
    if laboratories is not None and not laboratories:
        return []
    rows = (await session.execute(_latest(laboratories, process_id))).all()
    return await _summaries(session, [tuple(row) for row in rows])


async def _laboratory_disposal(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> tuple[SampleDisposal, int]:
    _act, laboratories = await reachable_laboratories(
        session, process_id, user_id, DISPOSAL_KEY
    )
    ensure_reaches(laboratories, laboratory_id)
    row = (await session.execute(_latest({laboratory_id}, process_id))).first()
    if row is None:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    return row[0], row[1]


async def _disposal_public(
    session: AsyncSession, disposal: SampleDisposal, run_number: int
) -> dict[str, Any]:
    [summary] = await _summaries(session, [(disposal, run_number)])
    items = await session.execute(
        select(SampleDisposalItem, BlindSampleCode.code)
        .join(
            BlindSampleCode,
            BlindSampleCode.id == SampleDisposalItem.blind_sample_code_id,
        )
        .where(SampleDisposalItem.disposal_id == disposal.id)
        .order_by(BlindSampleCode.code)
        .execution_options(skip_soft_delete_filter=True)
    )
    mtr = (
        await stored_artifact(session, disposal.mtr_artifact_id)
        if disposal.mtr_artifact_id
        else None
    )
    users = await user_refs(session, [disposal.created_by])
    return {
        'id': summary['id'],
        'laboratory': summary['laboratory'],
        'run_number': run_number,
        'items': [
            {
                'code': code,
                'received_quantity': item.received_quantity,
                'consumed_quantity': item.consumed_quantity,
                'disposed_quantity': item.disposed_quantity,
                'unit': item.unit,
                'method': item.method,
                'tracking_code': item.tracking_code,
            }
            for item, code in items.all()
        ],
        'mtr': _attachment(mtr) if mtr else None,
        'term': {'version': disposal.term_version, 'text': disposal.term_text},
        'accepted_by': author(users, disposal.created_by),
        'accepted_at': disposal.term_accepted_at,
    }


async def get_disposal(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> dict[str, Any]:
    disposal, run_number = await _laboratory_disposal(
        session, process_id, user_id, laboratory_id
    )
    return await _disposal_public(session, disposal, run_number)


async def mtr_file(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    laboratory_id: UUID,
) -> tuple[Artifact, Path]:
    """PDF do MTR do último registro; sem MTR, a resposta comum (FR-023)."""
    disposal, _ = await _laboratory_disposal(
        session, process_id, user_id, laboratory_id
    )
    if disposal.mtr_artifact_id is None:
        raise NotFoundError(LABORATORY_RUN_NOT_FOUND)
    artifact = await stored_artifact(session, disposal.mtr_artifact_id)
    return artifact, artifact_path(settings, artifact)
