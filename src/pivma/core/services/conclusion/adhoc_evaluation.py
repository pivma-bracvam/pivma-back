"""Avaliação independente do Comitê ad hoc (Spec 056; issue #32).

Cada especialista do comitê lê os resultados confirmados da bancada sob
rótulos cegos de laboratório e de substância, consulta as métricas
descritivas, salva um rascunho de parecer, anexa um PDF opcional e envia.
A avaliação encerra sozinha quando todo parecerista efetivo enviou, ou a
gestão a encerra antes, com ao menos um parecer enviado.

Acesso (research R5): a matriz decide quem vê a atividade (senão, `404`);
o cargo `adhoc_evaluator` efetivo separa o comitê da gestão (senão,
`403`). O acesso vem antes de qualquer checagem de estado. As escritas
travam o processo (`_lock_process`), que serializa envio, encerramento,
revogação e desativação de conta (research R9). Nenhuma função comita: o
router comita.
"""

import math
import secrets
import statistics
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.access_matrix import current_access_matrix
from pivma.core.access.authorization import (
    effective_permission_codes,
    has_current_conflict,
    is_process_manager,
    user_cargos,
)
from pivma.core.errors import AuthorizationError, ConflictError, NotFoundError
from pivma.core.references import user_refs
from pivma.core.services.catalog.collection_templates import (
    RESERVED_COLUMN_KEYS,
    active_columns,
)
from pivma.core.services.execution.results import (
    RESULTS_KEY,
    SUPERSEDED,
    artifact_filename,
    artifact_path,
    process_collection_template,
    stored_artifact,
)
from pivma.core.services.notifications import alerts
from pivma.core.services.processes.attachments import (
    AttachmentError,
    Upload,
    store_upload,
    validate_extension,
)
from pivma.core.services.samples.definition import SampleValidationError
from pivma.core.workflow.engine import (
    advance_from,
    complete_run,
    ensure_process_mutable,
    lock_process,
    utc_now,
)
from pivma.core.workflow.states import IMMUTABLE_PROCESS_STATUSES
from pivma.infra.db.models import (
    AccessProfile,
    ActivityInstance,
    ActivityRun,
    AdhocOpinion,
    Artifact,
    Assignment,
    AuditEvent,
    BlindLabel,
    BlindSampleCode,
    LaboratoryResultSubmission,
    ProcessInstance,
    User,
    UserAccessProfile,
)
from pivma.infra.settings import Settings
from pivma.infra.storage import (
    attachment_abspath,
    attachment_relpath,
    remove_file_best_effort,
)

ACTIVITY_KEY = 'adhoc_evaluation'
EVALUATOR_ROLE = 'adhoc_evaluator'
MANAGEMENT_ROLES = ('group_manager', 'study_manager')
LABORATORY, SUBSTANCE = 'laboratory', 'substance'
DRAFT, SUBMITTED = 'DRAFT', 'SUBMITTED'
PDF_KEY = 'adhoc_opinion_pdf'
PDF_MIME = 'application/pdf'
PDF_SIGNATURE = b'%PDF-'
_BYTES_PER_MB = 1024 * 1024
NUMERIC_COLUMN_TYPES = frozenset({'integer', 'decimal'})
# Texto livre e rótulos de opção são escritos à mão e podem nomear o
# laboratório ou a substância; o parecerista não os recebe (FR-005).
HIDDEN_COLUMN_TYPES = frozenset({'text', 'select'})
PERMISSION_CONFLICT = 'adhoc_evaluator_permission_conflict'
REASON_ALL_SUBMITTED = 'all_submitted'
REASON_CLOSED_BY_MANAGER = 'closed_by_manager'
CODE_KEY, EXPERIMENT_KEY, REPLICATE_KEY = RESERVED_COLUMN_KEYS
_SIX_PLACES = Decimal('0.000001')

ACTIVITY_NOT_FOUND = f'Atividade {ACTIVITY_KEY!r} não encontrada.'
OPINION_NOT_FOUND = 'Nenhum parecer seu nesta avaliação.'
FILE_NOT_FOUND = 'Arquivo não encontrado.'


# ---------------------------------------------------------------------------
# Acesso e execução vigente (research R5)
# ---------------------------------------------------------------------------


async def process_activity(
    session: AsyncSession, process_id: UUID, key: str
) -> ActivityInstance | None:
    """Atividade `key` do processo não excluído."""
    return await session.scalar(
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


async def _viewer(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityInstance, set[str]]:
    """Atividade e cargos de quem a vê pela matriz; senão, 404."""
    act = await process_activity(session, process_id, ACTIVITY_KEY)
    if act is None:
        raise NotFoundError(ACTIVITY_NOT_FOUND)
    cargos = await user_cargos(session, user_id, process_id)
    if not current_access_matrix().allows(cargos, ACTIVITY_KEY, 'view'):
        raise NotFoundError(ACTIVITY_NOT_FOUND)
    return act, cargos


def _permission_conflict(message: str) -> ConflictError:
    return ConflictError(message, code=PERMISSION_CONFLICT)


async def ensure_without_permissions(
    session: AsyncSession, user_id: UUID
) -> None:
    """O parecerista não tem permissão de perfil de acesso (FR-006, FR-028).

    Toda permissão de perfil vale na plataforma inteira, e várias abrem
    identidades: `process.participants.manage` lista os participantes,
    `triage.review` mostra a proposta, Administrador e BraCVAM têm todas.
    """
    if await effective_permission_codes(session, user_id):
        raise _permission_conflict(
            'Quem tem perfil de acesso com permissão não pode ser '
            'parecerista ad hoc.'
        )


async def lock_held_profiles(session: AsyncSession, user_id: UUID) -> None:
    """Designação: trava em `KEY SHARE` os perfis que o usuário tem.

    `create_assignment` chama depois de gravar a designação, cuja chave
    estrangeira já trava a linha do usuário em `KEY SHARE`. A concessão de
    perfil, que trava o usuário em `FOR UPDATE`, e a edição das permissões,
    que trava o perfil em `FOR UPDATE`, esperam a designação ou são
    esperadas por ela; quem chega depois vê o que o outro gravou. A ordem
    é a de toda a plataforma: conta, perfis na ordem dos ids, vínculo.
    """
    await session.execute(
        select(AccessProfile.id)
        .join(
            UserAccessProfile,
            UserAccessProfile.profile_id == AccessProfile.id,
        )
        .where(
            UserAccessProfile.user_id == user_id,
            UserAccessProfile.deleted_at.is_(None),
        )
        .order_by(AccessProfile.id)
        .with_for_update(of=AccessProfile, key_share=True)
    )


async def ensure_not_active_evaluator(
    session: AsyncSession, user_ids: Collection[UUID]
) -> None:
    """Permissão de perfil não chega a quem é parecerista ad hoc em
    processo que ainda muda (FR-028). Quem chama trava antes a conta, na
    concessão, ou o perfil, na edição das permissões."""
    if not user_ids:
        return
    held = await session.scalar(
        select(Assignment.id)
        .join(
            ProcessInstance,
            ProcessInstance.id == Assignment.process_instance_id,
        )
        .where(
            Assignment.user_id.in_(user_ids),
            Assignment.role_key == EVALUATOR_ROLE,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
            ProcessInstance.deleted_at.is_(None),
            ProcessInstance.status.not_in(IMMUTABLE_PROCESS_STATUSES),
        )
        .limit(1)
    )
    if held is not None:
        raise _permission_conflict(
            'O usuário é parecerista ad hoc em processo em andamento; '
            'revogue a designação antes de dar a ele uma permissão.'
        )


async def may_receive_profile(session: AsyncSession, user_id: UUID) -> bool:
    """Bootstrap: trava o usuário e diz se ele pode receber um perfil
    oficial, que tem permissão (FR-028)."""
    await session.execute(
        select(User.id).where(User.id == user_id).with_for_update()
    )
    try:
        await ensure_not_active_evaluator(session, [user_id])
    except ConflictError:
        return False
    return True


async def ensure_holders_not_evaluators(
    session: AsyncSession, profile_id: UUID
) -> None:
    """Antes de dar permissão a um perfil: nenhum titular é parecerista
    ad hoc (FR-028). Quem chama trava antes o perfil em `FOR UPDATE`, que
    espera a concessão e a designação em curso sem travar contas."""
    holders = list(
        await session.scalars(
            select(UserAccessProfile.user_id).where(
                UserAccessProfile.profile_id == profile_id,
                UserAccessProfile.deleted_at.is_(None),
            )
        )
    )
    await ensure_not_active_evaluator(session, holders)


async def _evaluator(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ActivityInstance:
    """Rotas do comitê: quem vê a atividade sem o cargo efetivo, 403."""
    act, cargos = await _viewer(session, process_id, user_id)
    if EVALUATOR_ROLE not in cargos:
        raise AuthorizationError('Rota exclusiva do Comitê ad hoc.')
    # Permissão que chegou depois da designação por um caminho sem a
    # checagem da FR-028, como o perfil oficial reativado no bootstrap.
    await ensure_without_permissions(session, user_id)
    return act


async def _manager(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ActivityInstance:
    """Rotas da gestão: o parecerista recebe 403."""
    act, cargos = await _viewer(session, process_id, user_id)
    if EVALUATOR_ROLE in cargos:
        raise AuthorizationError('Rota exclusiva da gestão do processo.')
    return act


async def current_run(
    session: AsyncSession, act: ActivityInstance
) -> ActivityRun | None:
    """Execução vigente: a aberta, com a atividade em andamento, ou a
    concluída mais recente, com a atividade concluída.

    Atividade bloqueada não tem execução vigente, mesmo com uma execução
    concluída de antes da reabertura dos resultados (`_reblock_dependents`
    a mantém `COMPLETED`).
    """
    wanted = {'IN_PROGRESS': 'IN_PROGRESS', 'COMPLETED': 'COMPLETED'}.get(
        act.status
    )
    if wanted is None:
        return None
    return await session.scalar(
        select(ActivityRun)
        .where(
            ActivityRun.activity_instance_id == act.id,
            ActivityRun.status == wanted,
            ActivityRun.deleted_at.is_(None),
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


async def _require_run(
    session: AsyncSession, act: ActivityInstance
) -> ActivityRun:
    run = await current_run(session, act)
    if run is None:
        raise ConflictError(
            'A avaliação do Comitê ad hoc não está aberta.',
            code='invalid_transition',
        )
    return run


def _require_open(run: ActivityRun) -> None:
    if run.status != 'IN_PROGRESS':
        raise ConflictError(
            'A avaliação do Comitê ad hoc já foi encerrada.',
            code='adhoc_evaluation_closed',
        )


def _require_closed(run: ActivityRun) -> None:
    if run.status != 'COMPLETED':
        raise ConflictError(
            'Os pareceres ficam disponíveis depois do encerramento.',
            code='adhoc_evaluation_in_progress',
        )


async def _evaluator_run(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityInstance, ActivityRun]:
    act = await _evaluator(session, process_id, user_id)
    return act, await _require_run(session, act)


async def _reader_run(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityInstance, ActivityRun]:
    act = await _manager(session, process_id, user_id)
    return act, await _require_run(session, act)


async def _locked_evaluator_run(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ProcessInstance, ActivityRun]:
    """Escrita do parecerista: acesso, trava, processo mutável e, sob a
    trava, de novo o acesso e a execução aberta."""
    await _evaluator(session, process_id, user_id)
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    _act, run = await _evaluator_run(session, process_id, user_id)
    _require_open(run)
    return process, run


def audit_event(
    process_id: UUID,
    run: ActivityRun,
    user_id: UUID,
    event_type: str,
    context: dict[str, Any],
) -> AuditEvent:
    return AuditEvent(
        process_instance_id=process_id,
        activity_run_id=run.id,
        user_id=user_id,
        event_type=event_type,
        context_data=context,
    )


# ---------------------------------------------------------------------------
# Estado
# ---------------------------------------------------------------------------


async def state(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Estado da avaliação para quem vê a atividade, sem contagens."""
    act, _ = await _viewer(session, process_id, user_id)
    return await activity_state(session, act)


async def activity_state(
    session: AsyncSession, act: ActivityInstance
) -> dict[str, Any]:
    run = await current_run(session, act)
    if run is None:
        return {
            'status': 'blocked',
            'run_number': None,
            'opened_at': None,
            'closed_at': None,
        }
    return {
        'status': 'open' if run.status == 'IN_PROGRESS' else 'closed',
        'run_number': run.run_number,
        'opened_at': run.started_at,
        'closed_at': run.completed_at if run.status == 'COMPLETED' else None,
    }


# ---------------------------------------------------------------------------
# Dados confirmados e rótulos (research R3 e R4)
# ---------------------------------------------------------------------------


async def _confirmed_submissions(
    session: AsyncSession, process_id: UUID
) -> list[LaboratoryResultSubmission]:
    """Envio confirmado da execução vigente concluída de cada laboratório.

    A execução vigente é a de maior número. Laboratório reaberto e depois
    dispensado tem a execução vigente `WAIVED` e fica de fora, embora o
    envio da execução substituída continue gravado.
    """
    results_act = await session.scalar(
        select(ActivityInstance.id).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == RESULTS_KEY,
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if results_act is None:
        return []
    runs = await session.execute(
        select(ActivityRun.id, ActivityRun.laboratory_id, ActivityRun.status)
        .where(
            ActivityRun.activity_instance_id == results_act,
            ActivityRun.laboratory_id.is_not(None),
            ActivityRun.deleted_at.is_(None),
        )
        .order_by(ActivityRun.laboratory_id, ActivityRun.run_number.desc())
    )
    current: dict[UUID, tuple[UUID, str]] = {}
    for run_id, laboratory_id, status in runs:
        current.setdefault(laboratory_id, (run_id, status))
    run_ids = [
        run_id for run_id, status in current.values() if status == 'COMPLETED'
    ]
    if not run_ids:
        return []
    return list(
        await session.scalars(
            select(LaboratoryResultSubmission).where(
                LaboratoryResultSubmission.activity_run_id.in_(run_ids),
                LaboratoryResultSubmission.status == SUBMITTED,
                LaboratoryResultSubmission.deleted_at.is_(None),
            )
        )
    )


async def _substances_by_code(
    session: AsyncSession, process_id: UUID
) -> dict[str, UUID]:
    """Substância de cada código cego do processo, inclusive o excluído
    por reenvio, que pode estar nas linhas."""
    rows = await session.execute(
        select(BlindSampleCode.code, BlindSampleCode.substance_id)
        .where(BlindSampleCode.process_instance_id == process_id)
        .execution_options(skip_soft_delete_filter=True)
    )
    return {code: substance_id for code, substance_id in rows}


async def blind_labels(
    session: AsyncSession, process_id: UUID
) -> dict[tuple[str, UUID], int]:
    rows = await session.execute(
        select(
            BlindLabel.subject_type, BlindLabel.subject_id, BlindLabel.number
        ).where(
            BlindLabel.process_instance_id == process_id,
            BlindLabel.deleted_at.is_(None),
        )
    )
    return {(kind, subject): number for kind, subject, number in rows}


def _shuffle(subject_ids: list[UUID]) -> None:
    """Sorteio dos números; os testes trocam por uma ordem fixa."""
    secrets.SystemRandom().shuffle(subject_ids)


def _missing(
    labels: dict[tuple[str, UUID], int], subjects: dict[str, set[UUID]]
) -> dict[str, list[UUID]]:
    return {
        kind: sorted((s for s in ids if (kind, s) not in labels), key=str)
        for kind, ids in subjects.items()
    }


async def ensure_labels(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process_id: UUID,
    run: ActivityRun,
    user_id: UUID,
    laboratory_ids: Iterable[UUID],
    substance_ids: Iterable[UUID],
) -> dict[tuple[str, UUID], int]:
    """Rótulos dos sujeitos pedidos, criando os que faltam (research R3).

    Sem rótulo novo, nada é gravado. Com algum faltando, trava o processo,
    relê e cria os que ainda faltam com números sorteados a partir do maior
    já usado, e grava `ADHOC_LABELS_DRAWN` só com as contagens. Processo
    imutável não ganha rótulo: a leitura responde como as escritas.
    """
    subjects = {LABORATORY: set(laboratory_ids), SUBSTANCE: set(substance_ids)}
    labels = await blind_labels(session, process_id)
    if not any(_missing(labels, subjects).values()):
        return labels
    await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    labels = await blind_labels(session, process_id)
    missing = _missing(labels, subjects)
    if not any(missing.values()):
        return labels
    for kind, ids in missing.items():
        start = max(
            (n for (k, _), n in labels.items() if k == kind), default=0
        )
        _shuffle(ids)
        for offset, subject_id in enumerate(ids, start=1):
            label = BlindLabel(
                process_instance_id=process_id,
                subject_type=kind,
                subject_id=subject_id,
                number=start + offset,
            )
            label.set_creation_audit(user_id)
            session.add(label)
            labels[kind, subject_id] = start + offset
    await session.flush()
    session.add(
        audit_event(
            process_id,
            run,
            user_id,
            'ADHOC_LABELS_DRAWN',
            {
                'laboratory_count': len(missing[LABORATORY]),
                'substance_count': len(missing[SUBSTANCE]),
            },
        )
    )
    return labels


def laboratory_label(number: int) -> str:
    return f'Laboratório Cego #{number}'


def substance_label(number: int) -> str:
    return f'Substância #{number}'


async def _labeled_rows(
    session: AsyncSession, process_id: UUID, run: ActivityRun, user_id: UUID
) -> tuple[list[dict[str, Any]], dict[tuple[str, UUID], int]]:
    """Linhas confirmadas com os números dos rótulos, ordenadas, e os
    rótulos dos sujeitos que aparecem nelas."""
    submissions = await _confirmed_submissions(session, process_id)
    by_code = await _substances_by_code(session, process_id)
    raw = [
        (submission.laboratory_id, by_code[row['values'][CODE_KEY]], row)
        for submission in submissions
        for row in submission.rows
    ]
    labels = await ensure_labels(
        session,
        process_id,
        run,
        user_id,
        {laboratory for laboratory, _, _ in raw},
        {substance for _, substance, _ in raw},
    )
    rows = [
        {
            'laboratory': labels[LABORATORY, laboratory],
            'substance': labels[SUBSTANCE, substance],
            'experiment': row['values'][EXPERIMENT_KEY],
            'replicate': row['values'][REPLICATE_KEY],
            'values': row['values'],
        }
        for laboratory, substance, row in raw
    ]
    rows.sort(
        key=lambda r: (
            r['laboratory'],
            r['substance'],
            r['experiment'],
            r['replicate'],
        )
    )
    used = {(LABORATORY, laboratory) for laboratory, _, _ in raw} | {
        (SUBSTANCE, substance) for _, substance, _ in raw
    }
    return rows, {key: labels[key] for key in used}


@dataclass(frozen=True)
class BlindColumn:
    """Coluna como o parecerista a vê: chave e rótulo pela ordem.

    Quem monta o catálogo escreve a chave e o rótulo, e eles podem nomear
    a substância (`Concentração de Formaldeído`); o parecerista recebe
    `coluna_1` e `Coluna #1` (FR-005). `source` guarda a chave original,
    só para ler os valores.
    """

    key: str
    label: str
    column_type: str
    required: bool
    position: int
    source: str
    options: None = None


async def _columns(
    session: AsyncSession, process_id: UUID
) -> list[BlindColumn]:
    """Colunas que o parecerista recebe, sem texto livre nem seleção."""
    template = await process_collection_template(session, process_id)
    shown = sorted(
        (
            c
            for c in await active_columns(session, template.id)
            if c.column_type not in HIDDEN_COLUMN_TYPES
        ),
        key=lambda c: c.position,
    )
    return [
        BlindColumn(
            key=f'coluna_{number}',
            label=f'Coluna #{number}',
            column_type=c.column_type,
            required=c.required,
            position=number,
            source=c.key,
        )
        for number, c in enumerate(shown, start=1)
    ]


def _blind_values(
    values: dict[str, Any], columns: list[BlindColumn]
) -> dict[str, Any]:
    return {c.key: values.get(c.source) for c in columns}


async def structure(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Colunas do template de coleta e rótulos com resultado confirmado."""
    _act, run = await _evaluator_run(session, process_id, user_id)
    columns = await _columns(session, process_id)
    _rows, labels = await _labeled_rows(session, process_id, run, user_id)
    return {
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
        'laboratories': [
            laboratory_label(n)
            for n in sorted(
                n for (k, _), n in labels.items() if k == LABORATORY
            )
        ],
        'substances': [
            substance_label(n)
            for n in sorted(
                n for (k, _), n in labels.items() if k == SUBSTANCE
            )
        ],
    }


async def dataset(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> list[dict[str, Any]]:
    """Linhas confirmadas com rótulos, sem código cego (research R4)."""
    _act, run = await _evaluator_run(session, process_id, user_id)
    columns = await _columns(session, process_id)
    rows, _ = await _labeled_rows(session, process_id, run, user_id)
    return [
        {
            'laboratory': laboratory_label(row['laboratory']),
            'substance': substance_label(row['substance']),
            'experiment': row['experiment'],
            'replicate': row['replicate'],
            'values': _blind_values(row['values'], columns),
        }
        for row in rows
    ]


# ---------------------------------------------------------------------------
# Métricas (research R8)
# ---------------------------------------------------------------------------


def _round(value: Decimal | None) -> float | None:
    """Seis casas, metade para o par; nulo fora do alcance do número JSON.

    A coleta aceita decimais de qualquer tamanho: o contexto local cabe
    a parte inteira mais as seis casas, que a precisão padrão (28 dígitos)
    não cabe a partir de 10²². Acima de ~1,8 × 10³⁰⁸ o valor não vira
    número de ponto flutuante, e a estatística volta nula.
    """
    if value is None:
        return None
    with localcontext() as context:
        context.prec = max(context.prec, value.adjusted() + 1 + 6)
        number = float(value.quantize(_SIX_PLACES, rounding=ROUND_HALF_EVEN))
    return number if math.isfinite(number) else None


def _summary(values: list[Decimal]) -> dict[str, Decimal | None]:
    """Média, desvio amostral e CV; desvio com duas medidas ou mais, CV
    com desvio e média diferente de zero."""
    mean = statistics.mean(values)
    sd = statistics.stdev(values) if len(values) > 1 else None
    cv = sd / abs(mean) * 100 if sd is not None and mean != 0 else None
    return {'mean': mean, 'sd': sd, 'cv_percent': cv}


def compute_metrics(rows: Iterable[dict], columns: Iterable) -> list[dict]:
    """Métricas descritivas por coluna numérica e substância.

    `rows` traz `laboratory` e `substance` (números dos rótulos) e
    `values` (valores normalizados, decimal como texto com ponto). Célula
    vazia fica fora. Entradas pela posição da coluna e pelo número da
    substância; laboratórios pelo número do rótulo.
    """
    numeric = sorted(
        (c for c in columns if c.column_type in NUMERIC_COLUMN_TYPES),
        key=lambda c: c.position,
    )
    grouped: dict[str, dict[int, dict[int, list[Decimal]]]] = {
        c.key: defaultdict(lambda: defaultdict(list)) for c in numeric
    }
    for row in rows:
        for column in numeric:
            value = row['values'].get(column.key)
            if value is None:
                continue
            grouped[column.key][row['substance']][row['laboratory']].append(
                Decimal(str(value))
            )
    entries = []
    for column in numeric:
        for substance, by_lab in sorted(grouped[column.key].items()):
            laboratories = []
            means = []
            for laboratory, values in sorted(by_lab.items()):
                summary = _summary(values)
                means.append(summary['mean'])
                laboratories.append({
                    'laboratory': laboratory_label(laboratory),
                    'n': len(values),
                    **{k: _round(v) for k, v in summary.items()},
                })
            inter = _summary(means)
            entries.append({
                'column': column.key,
                'substance': substance_label(substance),
                'laboratories': laboratories,
                'interlaboratory': {
                    'laboratory_count': len(means),
                    **{k: _round(v) for k, v in inter.items()},
                },
            })
    return entries


async def metrics(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Relatório calculado na consulta, sem gravar."""
    _act, run = await _evaluator_run(session, process_id, user_id)
    columns = await _columns(session, process_id)
    rows, _ = await _labeled_rows(session, process_id, run, user_id)
    blind = [
        {**row, 'values': _blind_values(row['values'], columns)}
        for row in rows
    ]
    return {'entries': compute_metrics(blind, columns)}


# ---------------------------------------------------------------------------
# Parecer próprio (research R6 e R7)
# ---------------------------------------------------------------------------


async def _opinion_of(
    session: AsyncSession, run_id: UUID, user_id: UUID
) -> AdhocOpinion | None:
    return await session.scalar(
        select(AdhocOpinion)
        .where(
            AdhocOpinion.activity_run_id == run_id,
            AdhocOpinion.evaluator_user_id == user_id,
            AdhocOpinion.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


async def _new_opinion(
    session: AsyncSession, process_id: UUID, run: ActivityRun, user_id: UUID
) -> AdhocOpinion:
    """Rascunho vazio, sem número: o sorteio é no encerramento (FR-014)."""
    opinion = AdhocOpinion(
        process_instance_id=process_id,
        activity_run_id=run.id,
        evaluator_user_id=user_id,
    )
    opinion.set_creation_audit(user_id)
    session.add(opinion)
    return opinion


def _require_draft(opinion: AdhocOpinion | None) -> None:
    if opinion is not None and opinion.status == SUBMITTED:
        raise ConflictError(
            'O parecer já foi enviado e não muda mais.',
            code='adhoc_opinion_submitted',
        )


async def _attachment(
    session: AsyncSession,
    artifact_id: UUID | None,
    filename: str | None = None,
) -> dict[str, Any] | None:
    if artifact_id is None:
        return None
    artifact = await stored_artifact(session, artifact_id)
    return {
        'filename': filename or artifact_filename(artifact),
        'size': artifact.file_size,
    }


async def _opinion_public(
    session: AsyncSession, opinion: AdhocOpinion
) -> dict[str, Any]:
    await session.flush()
    await session.refresh(opinion)
    users = await user_refs(session, [opinion.created_by, opinion.updated_by])
    return {
        'id': opinion.id,
        'evaluator_number': opinion.evaluator_number,
        'status': opinion.status.lower(),
        'classification': opinion.classification,
        'justification': opinion.justification,
        'attachment': await _attachment(session, opinion.pdf_artifact_id),
        'submitted_at': opinion.submitted_at,
        'created_at': opinion.created_at,
        'updated_at': opinion.updated_at,
        'created_by': users.get(opinion.created_by),
        'updated_by': users.get(opinion.updated_by),
    }


async def get_own_opinion(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    _act, run = await _evaluator_run(session, process_id, user_id)
    opinion = await _opinion_of(session, run.id, user_id)
    if opinion is None:
        raise NotFoundError(OPINION_NOT_FOUND)
    return await _opinion_public(session, opinion)


async def save_draft(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    classification: str | None,
    justification: str | None,
) -> dict[str, Any]:
    """Cria ou substitui o rascunho inteiro: campo omitido fica vazio."""
    _process, run = await _locked_evaluator_run(session, process_id, user_id)
    opinion = await _opinion_of(session, run.id, user_id)
    _require_draft(opinion)
    if opinion is None:
        opinion = await _new_opinion(session, process_id, run, user_id)
    opinion.classification = classification
    opinion.justification = justification
    opinion.set_update_audit(user_id)
    await session.flush()
    session.add(
        audit_event(
            process_id,
            run,
            user_id,
            'ADHOC_OPINION_DRAFT_SAVED',
            {'opinion_id': str(opinion.id)},
        )
    )
    return await _opinion_public(session, opinion)


async def store_pdf(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    run: ActivityRun,
    user_id: UUID,
    upload: Upload,
    *,
    key: str,
    invalid_code: str,
) -> Artifact:
    """Grava o PDF como `Artifact` da execução; em erro, desfaz tudo.

    O `metadata_payload` não traz quem enviou: o artefato é da execução,
    que outras pessoas veem.
    """
    # O PostgreSQL não guarda o caractere nulo.
    filename = (upload.filename or '').replace('\x00', '')
    artifact = Artifact(
        process_instance_id=process_id,
        activity_run_id=run.id,
        key=key,
        name=(filename or f'{key}.pdf')[:255],
        mime_type=PDF_MIME,
        metadata_payload={
            'original_filename': filename,
            'extension': 'pdf',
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
        raise SampleValidationError(
            invalid_code, 'O arquivo não é um PDF válido.'
        )
    return artifact


async def attach_pdf(
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    upload: Upload,
) -> dict[str, Any]:
    """Anexa ou substitui o PDF; sem rascunho, cria o rascunho vazio."""
    _process, run = await _locked_evaluator_run(session, process_id, user_id)
    opinion = await _opinion_of(session, run.id, user_id)
    _require_draft(opinion)
    validate_extension(upload.filename, {'pdf'})
    artifact = await store_pdf(
        session,
        settings,
        process_id,
        run,
        user_id,
        upload,
        key=PDF_KEY,
        invalid_code='invalid_opinion_file',
    )
    if opinion is None:
        opinion = await _new_opinion(session, process_id, run, user_id)
    elif opinion.pdf_artifact_id is not None:
        previous = await stored_artifact(session, opinion.pdf_artifact_id)
        previous.status = SUPERSEDED
        previous.set_update_audit(user_id)
    opinion.pdf_artifact_id = artifact.id
    opinion.set_update_audit(user_id)
    await session.flush()
    session.add(
        audit_event(
            process_id,
            run,
            user_id,
            'ADHOC_OPINION_PDF_ATTACHED',
            {'opinion_id': str(opinion.id), 'artifact_id': str(artifact.id)},
        )
    )
    return await _opinion_public(session, opinion)


async def own_pdf_file(
    session: AsyncSession, settings: Settings, process_id: UUID, user_id: UUID
) -> tuple[Artifact, Path, str]:
    """PDF do próprio parecer, com o nome original."""
    _act, run = await _evaluator_run(session, process_id, user_id)
    opinion = await _opinion_of(session, run.id, user_id)
    if opinion is None or opinion.pdf_artifact_id is None:
        raise NotFoundError(FILE_NOT_FOUND)
    artifact = await stored_artifact(session, opinion.pdf_artifact_id)
    return (
        artifact,
        artifact_path(settings, artifact),
        artifact_filename(artifact),
    )


def _missing_fields(opinion: AdhocOpinion) -> list[dict[str, str]]:
    missing = []
    if opinion.classification is None:
        missing.append('classification')
    if opinion.justification is None or not opinion.justification.strip():
        missing.append('justification')
    return [
        {
            'location': 'body',
            'field': field,
            'code': 'missing',
            'message': 'Campo obrigatório para enviar o parecer.',
        }
        for field in missing
    ]


async def submit_opinion(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Envia o rascunho completo; pode encerrar a avaliação (R9)."""
    process, run = await _locked_evaluator_run(session, process_id, user_id)
    opinion = await _opinion_of(session, run.id, user_id)
    if opinion is None:
        raise NotFoundError(OPINION_NOT_FOUND)
    _require_draft(opinion)
    fields = _missing_fields(opinion)
    if fields:
        raise SampleValidationError(
            'validation_error',
            'Classificação e justificativa são obrigatórias no envio.',
            fields=fields,
        )
    opinion.status = SUBMITTED
    opinion.submitted_at = utc_now()
    opinion.set_update_audit(user_id)
    await session.flush()
    session.add(
        audit_event(
            process_id,
            run,
            user_id,
            'ADHOC_OPINION_SUBMITTED',
            {'opinion_id': str(opinion.id)},
        )
    )
    await maybe_close(session, process, user_id)
    return await _opinion_public(session, opinion)


# ---------------------------------------------------------------------------
# Encerramento (research R9)
# ---------------------------------------------------------------------------


async def submitted_opinions(
    session: AsyncSession, run_id: UUID
) -> list[AdhocOpinion]:
    return list(
        await session.scalars(
            select(AdhocOpinion)
            .where(
                AdhocOpinion.activity_run_id == run_id,
                AdhocOpinion.status == SUBMITTED,
                AdhocOpinion.deleted_at.is_(None),
            )
            .order_by(AdhocOpinion.evaluator_number)
            .execution_options(populate_existing=True)
        )
    )


async def effective_evaluators(
    session: AsyncSession, process_id: UUID
) -> set[UUID]:
    """Designação ativa de `adhoc_evaluator` com conta ativa."""
    ids = await alerts.participant_user_ids(
        session, process_id, role_keys=[EVALUATOR_ROLE]
    )
    if not ids:
        return set()
    return set(
        await session.scalars(
            select(User.id).where(User.id.in_(ids), User.deleted_at.is_(None))
        )
    )


async def closing_recipients(
    session: AsyncSession, process_id: UUID
) -> set[UUID]:
    """Quem recebe o alert do encerramento da avaliação: a gestão."""
    return await alerts.participant_user_ids(
        session, process_id, role_keys=MANAGEMENT_ROLES
    )


async def _close(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    act: ActivityInstance,
    run: ActivityRun,
    actor_id: UUID,
    reason: str,
    submitted: list[AdhocOpinion],
) -> None:
    """Conclui a execução e sorteia os números dos pareceres enviados.

    O número sai só aqui: atribuído no primeiro rascunho, ele revelaria ao
    parecerista que outro membro já começou (FR-014). O sorteio também não
    segue a ordem de envio.
    """
    numbers = list(range(1, len(submitted) + 1))
    secrets.SystemRandom().shuffle(numbers)
    for opinion, number in zip(submitted, numbers, strict=True):
        opinion.evaluator_number = number
    await complete_run(session, run, act, actor_id=actor_id)
    await advance_from(session, process, act, actor_id=actor_id)
    context = {'reason': reason, 'submitted_count': len(submitted)}
    session.add(
        audit_event(
            process.id, run, actor_id, 'ADHOC_EVALUATION_CLOSED', context
        )
    )
    await alerts.alert_process(
        session,
        kind=alerts.ADHOC_EVALUATION_CLOSED,
        process=process,
        user_ids=await closing_recipients(session, process.id),
        actor_id=actor_id,
        params=context,
    )


async def maybe_close(
    session: AsyncSession, process: ProcessInstance, actor_id: UUID
) -> None:
    """Encerra a avaliação aberta quando há ao menos um parecer enviado e
    todo parecerista efetivo enviou. Recebe o processo já travado."""
    if process.status in IMMUTABLE_PROCESS_STATUSES:
        return
    act = await process_activity(session, process.id, ACTIVITY_KEY)
    if act is None or act.status != 'IN_PROGRESS':
        return
    run = await current_run(session, act)
    if run is None:
        return
    submitted = await submitted_opinions(session, run.id)
    if not submitted:
        return
    senders = {opinion.evaluator_user_id for opinion in submitted}
    if await effective_evaluators(session, process.id) <= senders:
        await _close(
            session,
            process,
            act,
            run,
            actor_id,
            REASON_ALL_SUBMITTED,
            submitted,
        )


async def lock_evaluator_processes(
    session: AsyncSession, user_id: UUID
) -> list[ProcessInstance]:
    """Trava, em ordem de id, os processos em que a conta tem designação
    ativa de `adhoc_evaluator`.

    A desativação de conta chama esta função antes de travar a linha do
    usuário: a escrita do parecer trava o processo e depois pede `FOR KEY
    SHARE` no usuário, então a ordem inversa daria deadlock (research R9).
    """
    process_ids = await session.scalars(
        select(Assignment.process_instance_id).where(
            Assignment.user_id == user_id,
            Assignment.role_key == EVALUATOR_ROLE,
            Assignment.revoked_at.is_(None),
            Assignment.deleted_at.is_(None),
        )
    )
    return [
        await lock_process(session, process_id)
        for process_id in sorted(set(process_ids))
    ]


async def _require_manager(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> ActivityInstance:
    """Gestão do processo sem conflito de interesse vigente; senão, 403."""
    act, _ = await _viewer(session, process_id, user_id)
    if not await is_process_manager(
        session, user_id, process_id
    ) or await has_current_conflict(session, user_id, process_id):
        raise AuthorizationError(
            'Só a gestão do processo encerra a avaliação.'
        )
    return act


async def close_by_manager(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """Encerramento pela gestão, com ao menos um parecer enviado."""
    await _require_manager(session, process_id, user_id)
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    act = await _require_manager(session, process_id, user_id)
    run = await _require_run(session, act)
    _require_open(run)
    submitted = await submitted_opinions(session, run.id)
    if not submitted:
        raise ConflictError(
            'Nenhum parecer foi enviado ainda.', code='adhoc_opinion_missing'
        )
    await _close(
        session,
        process,
        act,
        run,
        user_id,
        REASON_CLOSED_BY_MANAGER,
        submitted,
    )
    return await activity_state(session, act)


# ---------------------------------------------------------------------------
# Acompanhamento e leitura dos pareceres (research R11)
# ---------------------------------------------------------------------------


def _name_key(ref) -> tuple:
    """`full_name` crescente, vazio por último, depois `username`."""
    return (not ref.full_name, ref.full_name or '', ref.username)


async def evaluator_progress(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> list[dict[str, Any]]:
    """Pareceristas efetivos e os que enviaram e saíram, sem conteúdo."""
    _act, run = await _reader_run(session, process_id, user_id)
    effective = await effective_evaluators(session, process_id)
    opinions = {
        opinion.evaluator_user_id: opinion
        for opinion in await session.scalars(
            select(AdhocOpinion).where(
                AdhocOpinion.activity_run_id == run.id,
                AdhocOpinion.deleted_at.is_(None),
            )
        )
    }
    submitted = {
        uid for uid, opinion in opinions.items() if opinion.status == SUBMITTED
    }
    people = await user_refs(session, effective | submitted)
    items = []
    for uid in effective | submitted:
        opinion = opinions.get(uid)
        items.append({
            'evaluator': people[uid],
            'status': (
                'not_started' if opinion is None else opinion.status.lower()
            ),
            'submitted_at': opinion.submitted_at if opinion else None,
            'active': uid in effective,
        })
    return sorted(items, key=lambda i: _name_key(i['evaluator']))


async def _closed_reader(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[ActivityRun, bool]:
    """Execução encerrada e se quem lê é do comitê."""
    act, cargos = await _viewer(session, process_id, user_id)
    run = await _require_run(session, act)
    _require_closed(run)
    return run, EVALUATOR_ROLE in cargos


def _peer_filename(opinion: AdhocOpinion, user_id: UUID) -> str | None:
    """Nome do PDF de outro parecerista, sem o nome que ele escolheu."""
    if opinion.evaluator_user_id == user_id:
        return None
    return f'parecer-{opinion.evaluator_number}.pdf'


async def list_opinions(
    session: AsyncSession, process_id: UUID, user_id: UUID
) -> tuple[list[dict[str, Any]], bool]:
    """Pareceres enviados da execução encerrada e se a forma é a do
    parecerista (sem identidade)."""
    run, peer = await _closed_reader(session, process_id, user_id)
    submitted = await submitted_opinions(session, run.id)
    people = (
        {}
        if peer
        else await user_refs(session, [o.evaluator_user_id for o in submitted])
    )
    items = []
    for opinion in submitted:
        item = {
            'evaluator_number': opinion.evaluator_number,
            'classification': opinion.classification,
            'justification': opinion.justification,
            'attachment': await _attachment(
                session,
                opinion.pdf_artifact_id,
                _peer_filename(opinion, user_id) if peer else None,
            ),
            'submitted_at': opinion.submitted_at,
        }
        if peer:
            item['is_mine'] = opinion.evaluator_user_id == user_id
        else:
            item['evaluator'] = people[opinion.evaluator_user_id]
        items.append(item)
    return items, peer


async def opinion_pdf_file(
    session: AsyncSession,
    settings: Settings,
    process_id: UUID,
    user_id: UUID,
    evaluator_number: int,
) -> tuple[Artifact, Path, str]:
    """PDF de um parecer enviado, pelo número, depois do encerramento."""
    run, peer = await _closed_reader(session, process_id, user_id)
    opinion = next(
        (
            o
            for o in await submitted_opinions(session, run.id)
            if o.evaluator_number == evaluator_number
        ),
        None,
    )
    if opinion is None or opinion.pdf_artifact_id is None:
        raise NotFoundError(FILE_NOT_FOUND)
    artifact = await stored_artifact(session, opinion.pdf_artifact_id)
    filename = (_peer_filename(opinion, user_id) if peer else None) or (
        artifact_filename(artifact)
    )
    return artifact, artifact_path(settings, artifact), filename
