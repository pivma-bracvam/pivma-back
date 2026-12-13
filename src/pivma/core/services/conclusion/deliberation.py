"""Deliberação final e consulta pública dos métodos (Spec 057; issue #34).

O BraCVAM ou o Grupo Gestor registra o veredito com o relatório em PDF, e o
processo encerra na mesma transação. Depois, todo participante efetivo lê a
deliberação, e o BraCVAM decide se o método aparece na consulta pública.

Acesso pela matriz: quem não vê a atividade recebe `404`; quem vê e não
edita, `403`. As escritas travam o processo antes de gravar qualquer linha e
conferem de novo o acesso e o estado sob a trava (research R9).
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.access.authorization import user_cargos
from pivma.core.errors import AuthorizationError, ConflictError, NotFoundError
from pivma.core.listing import paginate_query
from pivma.core.process_engine import (
    STATUS_CANCELLED,
    STATUS_CLOSED,
    ensure_process_mutable,
    require_activity_access,
)
from pivma.core.references import template_refs, user_refs
from pivma.core.services.conclusion.adhoc_evaluation import (
    _activity,  # noqa: PLC2701
    _current_run,  # noqa: PLC2701
    _event,  # noqa: PLC2701
    _state_of,  # noqa: PLC2701
    store_pdf,
)
from pivma.core.services.execution.results import (
    artifact_path,
    stored_artifact,
)
from pivma.core.services.notifications import alerts
from pivma.core.services.processes.attachments import (
    Upload,
    validate_extension,
)
from pivma.core.workflow import laboratory
from pivma.core.workflow.engine import complete_run, lock_process, utc_now
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Artifact,
    FinalDeliberation,
    Phase,
    ProcessInstance,
    User,
)
from pivma.infra.notifications.channels import email_channel_available
from pivma.infra.notifications.outbox import enqueue_notification
from pivma.infra.notifications.renderers import FINAL_DELIBERATION_EMAIL
from pivma.infra.settings import Settings
from pivma.infra.storage import attachment_abspath, remove_file_best_effort

ACTIVITY_KEY = 'final_deliberation'
ACTIVITY_NOT_FOUND = f'Atividade {ACTIVITY_KEY!r} não encontrada.'
PUBLISHER_ROLE = 'bracvam'
REPORT_KEY = 'final_report'
DELIBERATION_SUBJECT = 'final_deliberation'
# Chega a todo participante: não leva a justificativa (research R5).
CLOSURE_REASON = 'Deliberação final registrada.'


# ---------------------------------------------------------------------------
# Acesso e leitura
# ---------------------------------------------------------------------------


async def _existing_activity(
    session: AsyncSession, process_id: UUID
) -> ActivityInstance:
    act = await _activity(session, process_id, ACTIVITY_KEY)
    if act is None:
        raise NotFoundError(ACTIVITY_NOT_FOUND)
    return act


async def _editor(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ActivityInstance:
    """Atividade de quem a edita, sem conflito de interesse vigente."""
    act = await _existing_activity(session, process_id)
    await require_activity_access(session, user_id, act, 'edit')
    return act


async def _deliberation_of(
    session: AsyncSession, process_id: UUID
) -> FinalDeliberation | None:
    return await session.scalar(
        select(FinalDeliberation)
        .where(
            FinalDeliberation.process_instance_id == process_id,
            FinalDeliberation.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


async def _reader(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityInstance, FinalDeliberation | None, bool]:
    """Atividade, deliberação e se quem lê a vê pela matriz.

    Quem só acompanha a atividade lê a deliberação depois do registro, se
    for participante efetivo; senão, 404 (FR-011).
    """
    act = await _existing_activity(session, process_id)
    cargos = await user_cargos(session, user_id, process_id)
    sees = current_access_matrix().allows(cargos, ACTIVITY_KEY, 'view')
    deliberation = await _deliberation_of(session, process_id)
    if not sees and (deliberation is None or not cargos):
        raise NotFoundError(ACTIVITY_NOT_FOUND)
    return act, deliberation, sees


async def state(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Estado da atividade e a deliberação; o autor, só a quem a vê pela
    matriz."""
    act, deliberation, sees = await _reader(session, process_id, user_id)
    public = None
    if deliberation is not None:
        author = deliberation.decided_by if sees else None
        public = {
            'verdict': deliberation.verdict,
            'justification': deliberation.justification,
            'recommendations': deliberation.recommendations,
            'is_public': deliberation.is_public,
            'decided_at': deliberation.decided_at,
            'decided_by': (await user_refs(session, [author])).get(author),
        }
    return {**await _state_of(session, act), 'deliberation': public}


async def _report_file(
    session: AsyncSession,
    settings: Settings,
    deliberation: FinalDeliberation,
    process_code: str,
) -> tuple[Artifact, Path, str]:
    """O PDF, com nome padronizado: o original pode trazer o de alguém."""
    artifact = await stored_artifact(session, deliberation.report_artifact_id)
    return (
        artifact,
        artifact_path(settings, artifact),
        f'relatorio-tecnico-final-{process_code}.pdf',
    )


async def report_file(
    session: AsyncSession, settings: Settings, process_id: UUID, user_id: UUID
) -> tuple[Artifact, Path, str]:
    _act, deliberation, _sees = await _reader(session, process_id, user_id)
    if deliberation is None:
        raise NotFoundError('Arquivo não encontrado.')
    process = await session.get_one(ProcessInstance, process_id)
    return await _report_file(session, settings, deliberation, process.code)


# ---------------------------------------------------------------------------
# Deliberação e encerramento (research R5)
# ---------------------------------------------------------------------------


async def deliberate(  # noqa: PLR0913
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    *,
    verdict: str,
    justification: str,
    recommendations: str,
    report: Upload,
) -> tuple[dict[str, Any], Path]:
    """Registra o veredito, encerra o processo e avisa. Não comita.

    Apaga o PDF se qualquer passo depois da gravação dele falhar. Devolve
    também o caminho do arquivo: quem chama o apaga se o commit falhar.
    """
    await _editor(session, process_id, user_id)
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    act = await _editor(session, process_id, user_id)
    run = await _current_run(session, act)
    if run is None or run.status != 'IN_PROGRESS':
        raise ConflictError(
            'A deliberação final não está aberta.', code='invalid_transition'
        )
    validate_extension(report.filename, {'pdf'})
    artifact = await store_pdf(
        session,
        settings,
        process_id,
        run,
        user_id,
        report,
        key=REPORT_KEY,
        invalid_code='invalid_report_file',
    )
    path = attachment_abspath(settings, artifact.file_path)
    try:
        # A deliberação aponta para o PDF: a linha dele vem antes.
        await session.flush()
        deliberation = FinalDeliberation(
            process_instance_id=process_id,
            activity_run_id=run.id,
            verdict=verdict,
            justification=justification,
            recommendations=recommendations,
            report_artifact_id=artifact.id,
            decided_by=user_id,
            decided_at=utc_now(),
        )
        await _conclude(session, settings, process, act, run, deliberation)
        # Antes do commit: depois dele, quem delibera pode já ter perdido o
        # acesso, e o registro feito responderia com erro.
        recorded = await state(session, process_id, user_id)
    except BaseException:
        await session.rollback()
        remove_file_best_effort(path)
        raise
    return recorded, path


async def _conclude(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    process: ProcessInstance,
    act: ActivityInstance,
    run: ActivityRun,
    deliberation: FinalDeliberation,
) -> None:
    """Grava a deliberação, encerra o processo e avisa. Não comita."""
    user_id = deliberation.decided_by
    deliberation.set_creation_audit(user_id)
    session.add(deliberation)
    await complete_run(session, run, act, actor_id=user_id)
    await _close_process(session, process, user_id)
    session.add(
        _event(
            process.id,
            run,
            user_id,
            'FINAL_DELIBERATION_RECORDED',
            {'verdict': deliberation.verdict},
        )
    )
    await session.flush()
    await _notify(session, settings, process, deliberation)


async def _close_process(
    session: AsyncSession, process: ProcessInstance, user_id: UUID
) -> None:
    """Conclui as fases e encerra o processo.

    Pode sobrar aberta a resolução de um problema de recebimento de
    laboratório dispensado: ela é cancelada.
    """
    open_runs = await session.execute(
        select(ActivityRun, ActivityInstance)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .where(
            ActivityInstance.process_instance_id == process.id,
            ActivityRun.status == 'IN_PROGRESS',
            ActivityRun.deleted_at.is_(None),
        )
    )
    for run, act in open_runs.all():
        await laboratory.close_open_run(
            session, run, STATUS_CANCELLED, user_id
        )
        act.status = STATUS_CANCELLED
        act.set_update_audit(user_id)
    for phase in await session.scalars(
        select(Phase).where(
            Phase.process_instance_id == process.id,
            Phase.deleted_at.is_(None),
        )
    ):
        phase.status = 'COMPLETED'
        phase.set_update_audit(user_id)
    process.status = STATUS_CLOSED
    process.closed_at = utc_now()
    process.closure_reason = CLOSURE_REASON
    process.set_update_audit(user_id)


async def _notify(
    session: AsyncSession,
    settings: Settings,
    process: ProcessInstance,
    deliberation: FinalDeliberation,
) -> None:
    """Alert e, com e-mail configurado, e-mail às mesmas pessoas."""
    process_alerts = await alerts.alert_process(
        session,
        kind=alerts.FINAL_DELIBERATION_RECORDED,
        process=process,
        user_ids=await alerts.participant_user_ids(session, process.id),
        actor_id=deliberation.decided_by,
        params={'verdict': deliberation.verdict},
    )
    if not email_channel_available(settings):
        return
    emails = await session.scalars(
        select(User.email)
        .where(User.id.in_([alert.user_id for alert in process_alerts]))
        .order_by(User.email)
    )
    for email in emails.all():
        await enqueue_notification(
            session,
            settings,
            kind=FINAL_DELIBERATION_EMAIL,
            channel='email',
            recipient=email,
            payload={
                'process_code': process.code,
                'process_title': process.title,
                'verdict': deliberation.verdict,
            },
            actor_id=deliberation.decided_by,
            subject=(DELIBERATION_SUBJECT, deliberation.id),
            process_instance_id=process.id,
        )


# ---------------------------------------------------------------------------
# Veredito nas listagens de processos (research R4)
# ---------------------------------------------------------------------------


async def verdicts(
    session: AsyncSession, process_ids: Iterable[UUID]
) -> dict[UUID, str]:
    """Veredito de cada processo que já tem deliberação."""
    rows = await session.execute(
        select(
            FinalDeliberation.process_instance_id, FinalDeliberation.verdict
        ).where(
            FinalDeliberation.process_instance_id.in_(list(process_ids)),
            FinalDeliberation.deleted_at.is_(None),
        )
    )
    return {process_id: verdict for process_id, verdict in rows}


def verdict_clause(verdict: str) -> ColumnElement[bool]:
    return ProcessInstance.id.in_(
        select(FinalDeliberation.process_instance_id).where(
            FinalDeliberation.verdict == verdict,
            FinalDeliberation.deleted_at.is_(None),
        )
    )


# ---------------------------------------------------------------------------
# Publicação e consulta pública (research R2 e R3)
# ---------------------------------------------------------------------------


async def _publisher(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> None:
    """Quem edita a atividade e tem o cargo BraCVAM; senão, 403."""
    await _editor(session, process_id, user_id)
    if PUBLISHER_ROLE not in await user_cargos(session, user_id, process_id):
        raise AuthorizationError('Só o BraCVAM publica o método.')


async def set_publication(
    session: AsyncSession, process_id: UUID, user_id: UUID, is_public: bool
) -> dict[str, Any]:
    """Publica ou despublica, inclusive com o processo encerrado ou
    arquivado. Não comita."""
    await _publisher(session, process_id, user_id)
    await lock_process(session, process_id)
    await _publisher(session, process_id, user_id)
    deliberation = await _deliberation_of(session, process_id)
    if deliberation is None:
        raise ConflictError(
            'O processo ainda não tem deliberação.', code='invalid_transition'
        )
    if deliberation.is_public != is_public:
        deliberation.is_public = is_public
        deliberation.set_update_audit(user_id)
        run = await session.get_one(ActivityRun, deliberation.activity_run_id)
        session.add(
            _event(
                process_id,
                run,
                user_id,
                'FINAL_DELIBERATION_PUBLICATION_CHANGED',
                {'is_public': is_public},
            )
        )
        await session.flush()
    return await state(session, process_id, user_id)


def _published() -> Select[tuple[FinalDeliberation]]:
    return (
        select(FinalDeliberation)
        .join(
            ProcessInstance,
            ProcessInstance.id == FinalDeliberation.process_instance_id,
        )
        .where(
            FinalDeliberation.is_public.is_(True),
            FinalDeliberation.deleted_at.is_(None),
            ProcessInstance.deleted_at.is_(None),
        )
    )


async def list_public_methods(
    session: AsyncSession, *, verdict: str | None, page: int, per_page: int
) -> tuple[list[dict[str, Any]], int]:
    """Métodos publicados, do mais recente para o mais antigo."""
    stmt = _published()
    if verdict is not None:
        stmt = stmt.where(FinalDeliberation.verdict == verdict)
    items, total = await paginate_query(
        session,
        stmt,
        order_by=(
            FinalDeliberation.decided_at.desc(),
            FinalDeliberation.id.desc(),
        ),
        page=page,
        per_page=per_page,
    )
    processes = {
        process.id: process
        for process in await session.scalars(
            select(ProcessInstance).where(
                ProcessInstance.id.in_([i.process_instance_id for i in items])
            )
        )
    }
    templates = await template_refs(
        session, [p.template_version_id for p in processes.values()]
    )
    methods = []
    for item in items:
        process = processes[item.process_instance_id]
        methods.append({
            'code': process.code,
            'title': process.title,
            'template': templates[process.template_version_id],
            'verdict': item.verdict,
            'recommendations': item.recommendations,
            'decided_at': item.decided_at,
        })
    return methods, total


async def public_report_file(
    session: AsyncSession, settings: Settings, code: str
) -> tuple[Artifact, Path, str]:
    # O caractere nulo não existe em código nenhum, e o PostgreSQL o recusa.
    deliberation = (
        await session.scalar(_published().where(ProcessInstance.code == code))
        if '\x00' not in code
        else None
    )
    if deliberation is None:
        raise NotFoundError('Método não encontrado.')
    return await _report_file(session, settings, deliberation, code)
