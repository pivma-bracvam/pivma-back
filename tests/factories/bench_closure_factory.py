"""Processo com o fechamento da bancada em andamento (Spec 055).

``results_process`` parte de ``linked_process`` (template de coleta
vinculado, ``RECEIPT_TEMPLATE`` com a Etapa 3 real) e registra o recebimento
conforme de todos os frascos: cada laboratório fica com a execução de
``results_upload`` em andamento.
"""

import csv
import io
from http import HTTPStatus
from types import SimpleNamespace
from uuid import uuid4

from fastapi import UploadFile
from openpyxl import Workbook
from sqlalchemy import func, select

from pivma.core.schemas.samples import SampleReceiptCreate
from pivma.core.services.catalog.collection_templates import (
    active_columns,
    file_header,
)
from pivma.core.services.execution import results as results_service
from pivma.core.services.samples import receipt
from pivma.core.services.samples.disposal import DISPOSAL_TERM_VERSION
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Artifact,
    AuditEvent,
    LaboratoryResultSubmission,
    SampleDisposal,
    SampleDisposalItem,
    SampleReceiptNonconformity,
)
from pivma.infra.settings import Settings
from tests.factories.collection_template_factory import (
    ORIGIN,
    catalog_manager,
    collection_template,
    linked_process,
)
from tests.factories.sample_receipt_factory import (
    RECEIPT_TEMPLATE,
    codes_of,
    receipt_payload,
)

# Uma coluna de cada tipo; só a decimal é obrigatória.
DEFAULT_COLUMNS = (
    {'key': 'observacao', 'label': 'Observação', 'type': 'text'},
    {'key': 'contagem', 'label': 'Contagem', 'type': 'integer'},
    {
        'key': 'absorbancia',
        'label': 'Absorbância',
        'type': 'decimal',
        'required': True,
    },
    {'key': 'data_leitura', 'label': 'Data da leitura', 'type': 'date'},
    {
        'key': 'aspecto',
        'label': 'Aspecto',
        'type': 'select',
        'options': ['Límpido', 'Turvo'],
    },
)
VALID_VALUES = {
    'text': 'Leitura sem intercorrências',
    'integer': '7',
    'decimal': '0.153',
    'date': '2026-12-01',
}


async def results_process(
    session,
    *,
    columns=DEFAULT_COLUMNS,
    lab_count: int = 2,
    resend: bool = False,
    process_template: dict = RECEIPT_TEMPLATE,
    **substance_overrides,
) -> SimpleNamespace:
    """Processo vinculado com `results_upload` aberto em cada laboratório.

    `process_template` é o template de processo de ``receipt_process``.
    O contexto traz, além do de ``linked_process``, o template de coleta
    (`template`), as colunas ativas (`columns`), o cabeçalho do arquivo
    (`header`), os códigos ativos por laboratório (`codes`), na ordem de
    `labs`, e o usuário do perfil BraCVAM que criou o template (`bracvam`).

    Com `resend`, o primeiro frasco do laboratório 0 chega avariado, o Grupo
    de Seleção manda um reserva e o laboratório recebe o frasco novo; o
    código antigo fica em `replaced_code`.
    """
    manager = await catalog_manager(session)
    template = await collection_template(session, manager, columns=columns)
    ctx = await linked_process(
        session,
        template.id,
        complete_definition=True,
        lab_count=lab_count,
        template=process_template,
        **substance_overrides,
    )
    ctx.template = template
    ctx.bracvam = manager
    ctx.columns = await active_columns(session, template.id)
    ctx.header = file_header(ctx.columns)
    ctx.codes = [await codes_of(session, ctx, i) for i in range(lab_count)]
    settings = Settings()

    async def receive(index, code, **overrides):
        data = SampleReceiptCreate(**receipt_payload(**overrides))
        await receipt.register_receipt(
            session,
            settings,
            ctx.process_id,
            code,
            ctx.lab_users[index].id,
            data.model_dump(),
        )
        await session.commit()

    if resend:
        ctx.replaced_code = ctx.codes[0][0]
        await receive(0, ctx.replaced_code, package_state='damaged')
        item_id = await session.scalar(
            select(SampleReceiptNonconformity.id).where(
                SampleReceiptNonconformity.process_instance_id
                == ctx.process_id
            )
        )
        await receipt.decide_nonconformity(
            session,
            settings,
            ctx.process_id,
            item_id,
            ctx.selector.id,
            'resend',
            'Frasco avariado no transporte.',
        )
        await session.commit()
        ctx.codes[0] = await codes_of(session, ctx, 0)
    for index, codes in enumerate(ctx.codes):
        for code in codes:
            await receive(index, code)
    return ctx


async def disposal_process(
    session, *, lab_count: int = 2, **options
) -> SimpleNamespace:
    """Processo com os resultados de todos os laboratórios confirmados.

    Cada laboratório fica com a execução de `sample_disposal` em andamento.
    O arquivo é gravado em `ATTACHMENTS_DIR`, que o teste aponta para um
    diretório temporário. `options` vai para ``results_process``, inclusive
    `process_template`.
    """
    ctx = await results_process(session, lab_count=lab_count, **options)
    for index in range(lab_count):
        await confirm_results(session, ctx, index)
    return ctx


async def confirm_results(session, ctx, index: int) -> None:
    """O laboratório `index` envia o arquivo válido e confirma."""
    user_id = ctx.lab_users[index].id
    upload = UploadFile(
        file=io.BytesIO(valid_csv(ctx, index)), filename='resultados.csv'
    )
    draft = await results_service.upload_draft(
        session, Settings(), ctx.process_id, user_id, upload
    )
    await session.commit()
    await results_service.submit_draft(
        session, ctx.process_id, user_id, draft['file_id']
    )
    await session.commit()


def disposal_payload(codes, **overrides) -> dict:
    """Envio com o balanço fechado de cada frasco e o termo aceito."""
    return {
        'term_accepted': True,
        'term_version': DISPOSAL_TERM_VERSION,
        'items': [
            {
                'code': code,
                'received_quantity': '5.0',
                'consumed_quantity': '3.2',
                'disposed_quantity': '1.8',
                'unit': 'mL',
                'method': 'certified_disposal',
            }
            for code in codes
        ],
        **overrides,
    }


def _value(column) -> str:
    if column.column_type == 'select':
        return column.options[0]
    return VALID_VALUES[column.column_type]


def valid_rows(ctx, codes) -> list[list[str]]:
    """Linhas mínimas válidas: cada código com os mínimos do template."""
    template, columns = ctx.template, ctx.columns
    return [
        [
            code,
            str(experiment),
            str(replicate),
            *(_value(column) for column in columns),
        ]
        for code in codes
        for experiment in range(1, template.min_experiments + 1)
        for replicate in range(1, template.min_replicates + 1)
    ]


def csv_bytes(
    header, rows, *, sep: str = ';', encoding: str = 'utf-8-sig'
) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=sep)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue().encode(encoding)


def xlsx_bytes(header, rows) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(list(header))
    for row in rows:
        sheet.append(list(row))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Chamadas à API e leituras do banco
# ---------------------------------------------------------------------------


def upload(client, process_id, content: bytes, filename='resultados.csv'):
    return client.put(
        f'/processes/{process_id}/results/draft',
        files={'file': (filename, content, 'application/octet-stream')},
        headers=ORIGIN,
    )


def submit(client, process_id, file_id=None):
    """Confirma o rascunho; sem `file_id`, o da prévia vigente.

    Sem rascunho não há prévia, e um identificador qualquer basta.
    """
    if file_id is None:
        draft = client.get(f'/processes/{process_id}/results/draft')
        file_id = (
            draft.json()['file_id']
            if draft.status_code == HTTPStatus.OK
            else str(uuid4())
        )
    return client.post(
        f'/processes/{process_id}/results/draft/submit',
        json={'file_id': str(file_id)},
        headers=ORIGIN,
    )


def valid_csv(ctx, index=0) -> bytes:
    return csv_bytes(ctx.header, valid_rows(ctx, ctx.codes[index]))


async def bench_snapshot(session, process_id) -> tuple:
    """O que "nada gravado" compara (tasks.md): linhas das tabelas da
    bancada, artefatos e eventos do processo e o status das execuções."""

    async def count(model, *where):
        return await session.scalar(
            select(func.count()).select_from(model).where(*where)
        )

    disposal_ids = select(SampleDisposal.id).where(
        SampleDisposal.process_instance_id == process_id
    )
    runs = await session.execute(
        select(ActivityRun.id, ActivityRun.status)
        .join(ActivityInstance)
        .where(ActivityInstance.process_instance_id == process_id)
        .order_by(ActivityRun.id)
        .execution_options(populate_existing=True)
    )
    return (
        await count(
            LaboratoryResultSubmission,
            LaboratoryResultSubmission.process_instance_id == process_id,
        ),
        await count(
            SampleDisposal, SampleDisposal.process_instance_id == process_id
        ),
        await count(
            SampleDisposalItem,
            SampleDisposalItem.disposal_id.in_(disposal_ids),
        ),
        await count(Artifact, Artifact.process_instance_id == process_id),
        await count(AuditEvent, AuditEvent.process_instance_id == process_id),
        [tuple(row) for row in runs],
    )


async def run_of(session, ctx, key, index=0) -> ActivityRun:
    """Execução vigente do laboratório `index` na atividade `key`."""
    return await session.scalar(
        select(ActivityRun)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == ctx.process_id,
            ActivityInstance.key == key,
            ActivityRun.laboratory_id == ctx.labs[index].id,
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def assert_confidential(ctx, response, *, other_labs=()) -> None:
    """Sigilo (tasks.md): sem nome químico, CAS nem nome de outro
    laboratório no corpo."""
    body = response.text
    for substance in ctx.substances:
        assert substance['chemical_name'] not in body
        assert substance['cas_number'] not in body
    for index in other_labs:
        assert ctx.labs[index].name not in body
