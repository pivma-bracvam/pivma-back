"""Catálogo de templates de coleta de dados (Spec 041, issue #26).

O template define as colunas do arquivo de resultados da Etapa 3 e os
mínimos de experimentos e réplicas. A estrutura trava quando a Etapa 3 de um
processo vinculado começa (Spec 042, research R9); o travamento é calculado
por consulta, sem marcador gravado (research R2).

Toda alteração estrutural trava antes a linha do template, a mesma que os
dois caminhos que abrem a Etapa 3 travam: a aprovação da homologação da
estrutura e, nos processos das versões anteriores do template, a conclusão
das amostras. As operações se serializam (FR-019, research R4). Sob essa
trava, as regras de chave e posição não têm corrida (research R5).
"""

import csv
import io
from typing import Any
from uuid import UUID

from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.errors import ConflictError, NotFoundError, ValidationError
from pivma.core.listing import paginate_query
from pivma.core.process_engine import (
    ensure_process_mutable,
)
from pivma.core.schemas.catalog import MAX_INTEGER
from pivma.core.workflow.engine import lock_process
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    AuditEvent,
    CollectionTemplate,
    CollectionTemplateColumn,
    Phase,
    ProcessInstance,
)

# Colunas fixas do arquivo, na ordem do cabeçalho.
RESERVED_COLUMN_KEYS = ('codigo_amostra', 'experimento', 'replica')
MINIMUM_FIELDS = ('min_experiments', 'min_replicates')
CSV_MEDIA_TYPE = 'text/csv; charset=utf-8'
XLSX_MEDIA_TYPE = (
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
)
XLSX_SHEET_TITLE = 'resultados'
STAGE_3_PHASE_KEY = 'phase_3_validation_execution'


# ---------------------------------------------------------------------------
# Consultas e travamento
# ---------------------------------------------------------------------------


async def get_template(
    session: AsyncSession, template_id: UUID
) -> CollectionTemplate:
    template = await session.get(CollectionTemplate, template_id)
    if template is None:
        raise NotFoundError('Template de coleta não encontrado.')
    return template


async def list_templates(
    session: AsyncSession, page: int, per_page: int
) -> tuple[list[CollectionTemplate], int, set[UUID]]:
    """Página do catálogo por nome e os ids travados dela."""
    items, total = await paginate_query(
        session,
        select(CollectionTemplate),
        order_by=(func.lower(CollectionTemplate.name), CollectionTemplate.id),
        page=page,
        per_page=per_page,
    )
    locked = await locked_template_ids(session, [t.id for t in items])
    return items, total, locked


async def active_columns(
    session: AsyncSession, template_id: UUID
) -> list[CollectionTemplateColumn]:
    """Colunas ativas do template, por posição."""
    return list(
        await session.scalars(
            select(CollectionTemplateColumn)
            .where(
                CollectionTemplateColumn.collection_template_id == template_id,
                CollectionTemplateColumn.deleted_at.is_(None),
            )
            .order_by(CollectionTemplateColumn.position)
        )
    )


async def locked_template_ids(
    session: AsyncSession, template_ids: list[UUID]
) -> set[UUID]:
    """Templates com um processo vinculado cuja Etapa 3 começou.

    A Etapa 3 começa quando abre a primeira execução de uma atividade da
    fase 3 (research R9). As execuções não somem: o template continua
    travado depois que o processo termina ou é excluído (FR-017, research
    R2). Excluir o processo antes da Etapa 3 não cria execução e não trava.
    """
    return set(
        await session.scalars(
            select(ProcessInstance.collection_template_id)
            .distinct()
            .join(Phase, Phase.process_instance_id == ProcessInstance.id)
            .join(ActivityInstance, ActivityInstance.phase_id == Phase.id)
            .join(
                ActivityRun,
                ActivityRun.activity_instance_id == ActivityInstance.id,
            )
            .where(
                ProcessInstance.collection_template_id.in_(template_ids),
                Phase.key == STAGE_3_PHASE_KEY,
            )
            .execution_options(skip_soft_delete_filter=True)
        )
    )


async def lock_template_row(
    session: AsyncSession, template_id: UUID
) -> CollectionTemplate:
    """Trava a linha do template até o fim da transação (FR-019, R4).

    Chamada pelas alterações estruturais e pelos dois caminhos que abrem a
    Etapa 3: ``governance.structure_approval.execute_structure_decision`` e
    ``samples.definition.complete_sample_definition``.
    """
    template = await session.scalar(
        select(CollectionTemplate)
        .where(CollectionTemplate.id == template_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if template is None:
        raise NotFoundError('Template de coleta não encontrado.')
    return template


async def _ensure_unlocked(session: AsyncSession, template_id: UUID) -> None:
    if template_id in await locked_template_ids(session, [template_id]):
        raise ConflictError(
            'A estrutura do template está travada: um processo vinculado '
            'já começou a Etapa 3.',
            code='template_locked',
        )


async def _stage_3_started(session: AsyncSession, process_id: UUID) -> bool:
    """Alguma atividade da fase 3 do processo já abriu execução (R9)."""
    run_id = await session.scalar(
        select(ActivityRun.id)
        .join(
            ActivityInstance,
            ActivityInstance.id == ActivityRun.activity_instance_id,
        )
        .join(Phase, Phase.id == ActivityInstance.phase_id)
        .where(
            Phase.process_instance_id == process_id,
            Phase.key == STAGE_3_PHASE_KEY,
        )
        .limit(1)
        .execution_options(skip_soft_delete_filter=True)
    )
    return run_id is not None


async def link_to_process(
    session: AsyncSession, process_id: UUID, template_id: UUID, user_id: UUID
) -> tuple[CollectionTemplate, CollectionTemplate | None]:
    """Vincula ou troca o template de coleta do processo (Spec 055, R4).

    Sob a trava do processo, a mesma da aprovação da homologação, que abre
    a Etapa 3: as duas se serializam. Devolve o template e o anterior. O
    mesmo template já vinculado não grava nada. Sem commit.
    """
    process = await lock_process(session, process_id)
    await ensure_process_mutable(session, process_id)
    template = await get_template(session, template_id)
    previous_id = process.collection_template_id
    previous = (
        await session.get(CollectionTemplate, previous_id)
        if previous_id is not None
        else None
    )
    if await _stage_3_started(session, process_id):
        raise ConflictError(
            'A Etapa 3 do processo já começou; o template de coleta não '
            'pode mais mudar.',
            code='stage_3_started',
        )
    if previous_id == template_id:
        return template, previous
    process.collection_template_id = template_id
    process.set_update_audit(user_id)
    session.add(
        AuditEvent(
            process_instance_id=process_id,
            user_id=user_id,
            event_type='COLLECTION_TEMPLATE_LINKED',
            context_data={
                'previous_collection_template_id': (
                    str(previous_id) if previous_id is not None else None
                ),
                'collection_template_id': str(template_id),
            },
        )
    )
    return template, previous


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------


async def create_template(
    session: AsyncSession, actor_id: UUID, data: dict[str, Any]
) -> CollectionTemplate:
    template = CollectionTemplate(**data)
    template.set_creation_audit(actor_id)
    session.add(template)
    await session.flush()
    await session.refresh(template)
    return template


async def update_template(
    session: AsyncSession,
    template_id: UUID,
    actor_id: UUID,
    changes: dict[str, Any],
) -> CollectionTemplate:
    """Aplica os campos enviados.

    Um mínimo só conta como mudança estrutural quando difere do valor atual,
    relido sob a trava (research R3).
    """
    if any(field in changes for field in MINIMUM_FIELDS):
        template = await lock_template_row(session, template_id)
        if any(
            field in changes and changes[field] != getattr(template, field)
            for field in MINIMUM_FIELDS
        ):
            await _ensure_unlocked(session, template_id)
    else:
        template = await get_template(session, template_id)
    for field, value in changes.items():
        setattr(template, field, value)
    template.set_update_audit(actor_id)
    await session.flush()
    await session.refresh(template)
    return template


# ---------------------------------------------------------------------------
# Colunas
# ---------------------------------------------------------------------------


def _check_column(
    state: dict[str, Any], others: list[CollectionTemplateColumn]
) -> None:
    """Regras de uma coluna no estado final, contra as outras ativas."""
    if state['key'] in RESERVED_COLUMN_KEYS:
        raise ConflictError(
            'A chave é reservada às colunas fixas do arquivo.',
            code='reserved_key',
        )
    if any(other.key == state['key'] for other in others):
        raise ConflictError(
            'Já existe uma coluna ativa com esta chave.', code='duplicate_key'
        )
    if any(other.position == state['position'] for other in others):
        raise ConflictError(
            'Já existe uma coluna ativa nesta posição.', code='position_taken'
        )
    options = state['options']
    if state['type'] == 'select':
        if not options or len(set(options)) != len(options):
            raise ValidationError(
                'O tipo select exige ao menos uma opção, sem repetição.',
                code='invalid_options',
            )
    elif options is not None:
        raise ValidationError(
            'Só o tipo select aceita opções.', code='invalid_options'
        )


def _model_fields(state: dict[str, Any]) -> dict[str, Any]:
    return {
        'key': state['key'],
        'label': state['label'],
        'column_type': state['type'],
        'required': state['required'],
        'options': state['options'],
        'position': state['position'],
    }


async def _columns_under_lock(
    session: AsyncSession, template_id: UUID
) -> list[CollectionTemplateColumn]:
    """Trava o template e devolve as colunas ativas.

    Quem chama confere a coluna antes de `_ensure_unlocked`: coluna
    inexistente é 404 mesmo com o template travado.
    """
    await lock_template_row(session, template_id)
    return await active_columns(session, template_id)


def _column(
    columns: list[CollectionTemplateColumn], column_id: UUID
) -> CollectionTemplateColumn:
    column = next((c for c in columns if c.id == column_id), None)
    if column is None:
        raise NotFoundError('Coluna não encontrada.')
    return column


async def add_column(
    session: AsyncSession,
    template_id: UUID,
    actor_id: UUID,
    data: dict[str, Any],
) -> CollectionTemplateColumn:
    """Sem posição, a coluna vai para o fim: maior posição ativa + 1."""
    columns = await _columns_under_lock(session, template_id)
    await _ensure_unlocked(session, template_id)
    state = dict(data)
    if state['position'] is None:
        state['position'] = max((c.position for c in columns), default=0) + 1
        if state['position'] > MAX_INTEGER:
            raise ConflictError(
                'Não há posição depois da última coluna; informe a posição.',
                code='position_limit_reached',
            )
    _check_column(state, columns)
    column = CollectionTemplateColumn(
        collection_template_id=template_id, **_model_fields(state)
    )
    column.set_creation_audit(actor_id)
    session.add(column)
    await session.flush()
    await session.refresh(column)
    return column


async def update_column(
    session: AsyncSession,
    template_id: UUID,
    column_id: UUID,
    actor_id: UUID,
    changes: dict[str, Any],
) -> CollectionTemplateColumn:
    """Valida o estado resultante, sem contar a própria coluna."""
    columns = await _columns_under_lock(session, template_id)
    column = _column(columns, column_id)
    await _ensure_unlocked(session, template_id)
    state = {
        'key': column.key,
        'label': column.label,
        'type': column.column_type,
        'required': column.required,
        'options': column.options,
        'position': column.position,
        **changes,
    }
    _check_column(state, [c for c in columns if c.id != column_id])
    for field, value in _model_fields(state).items():
        setattr(column, field, value)
    column.set_update_audit(actor_id)
    await session.flush()
    await session.refresh(column)
    return column


async def delete_column(
    session: AsyncSession, template_id: UUID, column_id: UUID, actor_id: UUID
) -> None:
    """Exclusão lógica: libera a chave e a posição (FR-010)."""
    columns = await _columns_under_lock(session, template_id)
    column = _column(columns, column_id)
    await _ensure_unlocked(session, template_id)
    column.set_deletion_audit(actor_id)


# ---------------------------------------------------------------------------
# Arquivo-modelo (research R7)
# ---------------------------------------------------------------------------


def file_header(columns: list[CollectionTemplateColumn]) -> list[str]:
    """Colunas fixas e as chaves das ativas por posição crescente."""
    ordered = sorted(columns, key=lambda column: column.position)
    return [*RESERVED_COLUMN_KEYS, *(column.key for column in ordered)]


def render_csv(header: list[str]) -> bytes:
    """Uma linha, separada por `;`, em UTF-8 com BOM para o Excel."""
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=';').writerow(header)
    return buffer.getvalue().encode('utf-8-sig')


def render_xlsx(header: list[str]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = XLSX_SHEET_TITLE
    sheet.append(header)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
