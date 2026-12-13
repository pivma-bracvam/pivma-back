"""Rotas de resultados: template, rascunho, confirmação e consulta (Spec 055,
US1).

Um teste por comportamento do contrato. A base é `results_process`: cada
laboratório com o recebimento concluído e `results_upload` em andamento.
"""

import io
from http import HTTPStatus
from uuid import uuid4

import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy import func, select

from pivma.core.services.execution.results import (
    MAX_RESULT_ROWS,
    RESULTS_MAX_BYTES,
)
from pivma.infra.db.models import (
    Artifact,
    AuditEvent,
    LaboratoryResultSubmission,
    Notification,
)
from tests.factories.bench_closure_factory import (
    bench_snapshot,
    csv_bytes,
    results_process,
    run_of,
    submit,
    upload,
    valid_csv,
    valid_rows,
    xlsx_bytes,
)
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user  # noqa: PLC2701

RESERVED = ['codigo_amostra', 'experimento', 'replica']
FIRST_DATA_LINE = 2  # o cabeçalho é a linha 1
SECOND_RUN = 2


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest_asyncio.fixture
async def ctx(session):
    return await results_process(session)


async def _statistician(session, ctx):
    user = await _user(session)
    await grant_cargo(
        session, process_id=ctx.process_id, user=user, role_key='statistician'
    )
    return user


async def _events(session, process_id, event_type):
    return list(
        await session.scalars(
            select(AuditEvent).where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.event_type == event_type,
            )
        )
    )


def _code(response):
    return response.json()['detail']['code']


async def _confirm(client, ctx, index=0):
    authenticate(client, ctx.lab_users[index])
    uploaded = upload(client, ctx.process_id, valid_csv(ctx, index))
    assert uploaded.status_code == HTTPStatus.OK, uploaded.text
    confirmed = submit(client, ctx.process_id)
    assert confirmed.status_code == HTTPStatus.OK, confirmed.text
    return confirmed.json()


# ---------------------------------------------------------------------------
# Template e arquivo-modelo (T033)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_template_shows_columns_minimums_and_reserved(client, ctx):
    authenticate(client, ctx.lab_users[0])

    response = client.get(f'/processes/{ctx.process_id}/results/template')

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body['collection_template'] == {
        'id': str(ctx.template.id),
        'name': ctx.template.name,
    }
    assert body['min_experiments'] == ctx.template.min_experiments
    assert body['min_replicates'] == ctx.template.min_replicates
    assert body['reserved_columns'] == RESERVED
    assert [c['key'] for c in body['columns']] == ctx.header[3:]
    assert body['columns'][2] == {
        'key': 'absorbancia',
        'label': 'Absorbância',
        'column_type': 'decimal',
        'required': True,
        'options': None,
        'position': 3,
    }


@pytest.mark.asyncio
async def test_template_file_has_the_spec_041_header(client, ctx):
    authenticate(client, ctx.lab_users[0])
    url = f'/processes/{ctx.process_id}/results/template/file'

    as_csv = client.get(url, params={'format': 'csv'})
    as_xlsx = client.get(url, params={'format': 'xlsx'})

    assert as_csv.status_code == HTTPStatus.OK, as_csv.text
    assert 'attachment' in as_csv.headers['content-disposition']
    assert as_csv.content == csv_bytes(ctx.header, [])
    sheet = load_workbook(io.BytesIO(as_xlsx.content)).active
    assert [cell.value for cell in sheet[1]] == ctx.header


@pytest.mark.asyncio
async def test_template_routes_without_collection_template(
    client, session, ctx
):
    # O vínculo é desfeito no banco: o processo da factory já o tem.
    ctx.process.collection_template_id = None
    await session.commit()
    authenticate(client, ctx.lab_users[0])
    base = f'/processes/{ctx.process_id}/results/template'

    for response in (
        client.get(base),
        client.get(f'{base}/file', params={'format': 'csv'}),
    ):
        assert response.status_code == HTTPStatus.CONFLICT
        assert _code(response) == 'collection_template_missing'


# ---------------------------------------------------------------------------
# Rascunho (T034 a T037)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_csv_creates_a_draft(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    rows = valid_rows(ctx, ctx.codes[0])

    response = upload(client, ctx.process_id, valid_csv(ctx))

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body['status'] == 'DRAFT'
    assert body['error_count'] == 0
    assert body['errors'] == []
    assert body['row_count'] == len(rows)
    assert body['run_number'] == 1
    assert body['laboratory']['id'] == str(ctx.labs[0].id)
    assert body['file_format'] == 'csv'
    [event] = await _events(session, ctx.process_id, 'RESULTS_DRAFT_UPLOADED')
    assert event.context_data['submission_id'] == body['id']
    assert event.context_data['row_count'] == len(rows)


@pytest.mark.asyncio
async def test_equivalent_xlsx_creates_the_same_draft(client, ctx):
    authenticate(client, ctx.lab_users[0])
    rows = valid_rows(ctx, ctx.codes[0])

    response = upload(
        client,
        ctx.process_id,
        xlsx_bytes(ctx.header, rows),
        'resultados.xlsx',
    )

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert (body['file_format'], body['error_count'], body['row_count']) == (
        'xlsx',
        0,
        len(rows),
    )


@pytest.mark.asyncio
async def test_second_upload_replaces_the_draft(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    first = upload(client, ctx.process_id, valid_csv(ctx)).json()

    second = upload(client, ctx.process_id, valid_csv(ctx), 'novo.csv')

    assert second.status_code == HTTPStatus.OK, second.text
    assert second.json()['id'] == first['id']
    assert second.json()['filename'] == 'novo.csv'
    artifacts = {
        a.status
        for a in await session.scalars(
            select(Artifact)
            .where(Artifact.key == 'results_file')
            .execution_options(populate_existing=True)
        )
    }
    assert artifacts == {'SUPERSEDED', 'SUBMITTED'}


@pytest.mark.parametrize(
    ('filename', 'content', 'status', 'code'),
    [
        (
            'resultados.xls',
            b'qualquer',
            HTTPStatus.UNPROCESSABLE_ENTITY,
            'extension_not_allowed',
        ),
        ('resultados.csv', b'', HTTPStatus.BAD_REQUEST, 'empty_file'),
        (
            'resultados.xlsx',
            b'PK\x03\x04 planilha corrompida',
            HTTPStatus.UNPROCESSABLE_ENTITY,
            'invalid_results_file',
        ),
        (
            'resultados.xlsx',
            b'codigo_amostra;experimento;replica\n',
            HTTPStatus.UNPROCESSABLE_ENTITY,
            'invalid_results_file',
        ),
    ],
    ids=['xls', 'empty', 'corrupted_xlsx', 'csv_named_xlsx'],
)
@pytest.mark.asyncio
async def test_unreadable_upload_records_nothing(  # noqa: PLR0913, PLR0917
    client, session, ctx, filename, content, status, code
):
    authenticate(client, ctx.lab_users[0])
    before = await bench_snapshot(session, ctx.process_id)

    response = upload(client, ctx.process_id, content, filename)

    assert response.status_code == status
    assert _code(response) == code
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_file_above_5_mb_records_nothing(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    before = await bench_snapshot(session, ctx.process_id)

    response = upload(
        client, ctx.process_id, b'x' * (RESULTS_MAX_BYTES + 1), 'big.csv'
    )

    assert response.status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    assert _code(response) == 'file_too_large'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_more_than_ten_thousand_rows_records_nothing(
    client, session, ctx
):
    authenticate(client, ctx.lab_users[0])
    row = valid_rows(ctx, ctx.codes[0])[0]
    content = csv_bytes(ctx.header, [row] * (MAX_RESULT_ROWS + 1))
    before = await bench_snapshot(session, ctx.process_id)

    response = upload(client, ctx.process_id, content)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'invalid_results_file'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_header_only_file_reports_every_code_missing(client, ctx):
    authenticate(client, ctx.lab_users[0])

    response = upload(client, ctx.process_id, csv_bytes(ctx.header, []))

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    assert body['row_count'] == 0
    assert sorted((e['code'], e['line']) for e in body['errors']) == [
        ('missing_code', None)
    ] * len(ctx.codes[0])


# ---------------------------------------------------------------------------
# Confirmação (T038 a T041)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_submit_without_draft_records_nothing(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    before = await bench_snapshot(session, ctx.process_id)

    response = submit(client, ctx.process_id)

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'results_draft_not_found'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_submit_with_errors_records_nothing(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    upload(client, ctx.process_id, csv_bytes(ctx.header, []))
    before = await bench_snapshot(session, ctx.process_id)

    response = submit(client, ctx.process_id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'results_draft_invalid'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_submit_of_a_replaced_preview_records_nothing(
    client, session, ctx
):
    # A primeira aba mostra a prévia do arquivo A; a segunda troca o
    # rascunho pelo arquivo B. A confirmação da primeira aba é recusada.
    authenticate(client, ctx.lab_users[0])
    reviewed = upload(client, ctx.process_id, valid_csv(ctx)).json()
    replaced = upload(client, ctx.process_id, valid_csv(ctx)).json()
    assert replaced['file_id'] != reviewed['file_id']
    before = await bench_snapshot(session, ctx.process_id)

    response = submit(client, ctx.process_id, reviewed['file_id'])

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'results_draft_changed'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_next_page_of_a_replaced_preview_is_refused(client, ctx):
    # A primeira aba leu a página 1 do arquivo A; a segunda troca o
    # rascunho pelo arquivo B. A página 2 pedida pela primeira aba não
    # pode vir do arquivo B.
    authenticate(client, ctx.lab_users[0])
    rows = f'/processes/{ctx.process_id}/results/draft/rows'
    reviewed = upload(client, ctx.process_id, valid_csv(ctx)).json()
    first = client.get(
        rows, params={'per_page': 1, 'file_id': reviewed['file_id']}
    )
    upload(client, ctx.process_id, valid_csv(ctx))

    second = client.get(
        rows,
        params={'per_page': 1, 'page': 2, 'file_id': reviewed['file_id']},
    )

    assert first.status_code == HTTPStatus.OK, first.text
    assert second.status_code == HTTPStatus.CONFLICT
    assert _code(second) == 'results_draft_changed'


@pytest.mark.asyncio
async def test_preview_rows_without_the_file_are_refused(client, ctx):
    authenticate(client, ctx.lab_users[0])
    upload(client, ctx.process_id, valid_csv(ctx))

    response = client.get(f'/processes/{ctx.process_id}/results/draft/rows')

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY


@pytest.mark.asyncio
async def test_submit_without_the_reviewed_file_is_refused(
    client, session, ctx
):
    authenticate(client, ctx.lab_users[0])
    upload(client, ctx.process_id, valid_csv(ctx))
    before = await bench_snapshot(session, ctx.process_id)

    response = client.post(
        f'/processes/{ctx.process_id}/results/draft/submit', headers=ORIGIN
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_submit_completes_the_laboratory_run(client, session, ctx):
    notifications = await session.scalar(
        select(func.count()).select_from(Notification)
    )

    body = await _confirm(client, ctx)

    assert body['laboratory']['id'] == str(ctx.labs[0].id)
    assert body['submitted_by']['id'] == str(ctx.lab_users[0].id)
    submission = await session.scalar(
        select(LaboratoryResultSubmission).execution_options(
            populate_existing=True
        )
    )
    assert submission.status == 'SUBMITTED'
    assert submission.submitted_at is not None
    assert submission.submitted_by == ctx.lab_users[0].id
    assert len(await _events(session, ctx.process_id, 'RESULTS_SUBMITTED'))
    assert (await run_of(session, ctx, 'results_upload')).status == (
        'COMPLETED'
    )
    assert (await run_of(session, ctx, 'sample_disposal')).status == (
        'IN_PROGRESS'
    )
    assert (await run_of(session, ctx, 'results_upload', 1)).status == (
        'IN_PROGRESS'
    )
    assert (await run_of(session, ctx, 'sample_disposal', 1)).status == (
        'BLOCKED'
    )
    # FR-024: nenhum e-mail novo (conferido no banco).
    assert (
        await session.scalar(select(func.count()).select_from(Notification))
        == notifications
    )


@pytest.mark.asyncio
async def test_after_submission_new_upload_and_submit_are_refused(client, ctx):
    await _confirm(client, ctx)

    again = upload(client, ctx.process_id, valid_csv(ctx))
    resubmit = submit(client, ctx.process_id)

    for response in (again, resubmit):
        assert response.status_code == HTTPStatus.CONFLICT
        assert _code(response) == 'invalid_transition'


@pytest.mark.asyncio
async def test_upload_on_archived_process_is_refused(client, session, ctx):
    # O arquivamento tem testes próprios; o status é gravado direto.
    ctx.process.status = 'ARCHIVED'
    await session.commit()
    authenticate(client, ctx.lab_users[0])

    response = upload(client, ctx.process_id, valid_csv(ctx))

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'


@pytest.mark.asyncio
async def test_writes_without_trusted_origin_are_refused(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    before = await bench_snapshot(session, ctx.process_id)

    uploaded = client.put(
        f'/processes/{ctx.process_id}/results/draft',
        files={'file': ('r.csv', valid_csv(ctx), 'text/csv')},
    )
    submitted = client.post(
        f'/processes/{ctx.process_id}/results/draft/submit',
        json={'file_id': str(uuid4())},
    )

    for response in (uploaded, submitted):
        assert response.status_code == HTTPStatus.FORBIDDEN
        assert _code(response) == 'invalid_origin'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_reopened_run_takes_a_new_submission(client, ctx):
    first = await _confirm(client, ctx)
    authenticate(client, ctx.group_manager)
    reopened = client.post(
        f'/processes/{ctx.process_id}/activities/results_upload/'
        f'laboratories/{ctx.labs[0].id}/reopen',
        json={'reason': 'Planilha com unidade errada.'},
        headers=ORIGIN,
    )
    assert reopened.status_code == HTTPStatus.CREATED, reopened.text
    latest = f'/processes/{ctx.process_id}/results/{ctx.labs[0].id}'

    assert client.get(latest).json()['id'] == first['id']

    authenticate(client, ctx.lab_users[0])
    draft = upload(client, ctx.process_id, valid_csv(ctx)).json()
    assert draft['run_number'] == SECOND_RUN
    assert draft['id'] != first['id']
    authenticate(client, ctx.group_manager)
    assert client.get(latest).json()['run_number'] == 1

    authenticate(client, ctx.lab_users[0])
    second = submit(client, ctx.process_id)
    assert second.status_code == HTTPStatus.OK, second.text
    authenticate(client, ctx.group_manager)
    assert client.get(latest).json()['id'] == draft['id']
    assert client.get(latest).json()['run_number'] == SECOND_RUN


# ---------------------------------------------------------------------------
# Ordenação e paginação (T048, T049)
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def three_labs(session):
    return await results_process(session, lab_count=3)


@pytest.mark.asyncio
async def test_list_is_ordered_by_laboratory_name(client, session, three_labs):
    ctx = three_labs
    for index in (2, 0, 1):
        await _confirm(client, ctx, index)
    authenticate(client, await _statistician(session, ctx))

    response = client.get(f'/processes/{ctx.process_id}/results')

    assert response.status_code == HTTPStatus.OK, response.text
    names = [item['laboratory']['name'] for item in response.json()['data']]
    assert names == sorted(lab.name for lab in ctx.labs)
    assert response.json()['sort'] == {'by': 'laboratory', 'order': 'asc'}


@pytest.mark.asyncio
async def test_rows_come_in_file_order(client, session, ctx):
    authenticate(client, ctx.lab_users[0])
    preview = upload(client, ctx.process_id, valid_csv(ctx)).json()
    draft = client.get(
        f'/processes/{ctx.process_id}/results/draft/rows',
        params={'per_page': 100, 'file_id': preview['file_id']},
    ).json()
    submit(client, ctx.process_id)
    authenticate(client, await _statistician(session, ctx))
    confirmed = client.get(
        f'/processes/{ctx.process_id}/results/{ctx.labs[0].id}/rows',
        params={'per_page': 100},
    ).json()

    for page in (draft, confirmed):
        lines = [row['line'] for row in page['data']]
        assert lines == sorted(lines)
        assert lines[0] == FIRST_DATA_LINE


@pytest.mark.asyncio
async def test_lists_paginate(client, session, three_labs):
    ctx = three_labs
    for index in range(3):
        await _confirm(client, ctx, index)
    statistician = await _statistician(session, ctx)
    authenticate(client, statistician)
    base = f'/processes/{ctx.process_id}/results'
    lab_rows = f'{base}/{ctx.labs[0].id}/rows'
    total_rows = len(valid_rows(ctx, ctx.codes[0]))

    first = client.get(base, params={'per_page': 1}).json()
    second = client.get(base, params={'per_page': 1, 'page': 2}).json()
    rows_1 = client.get(lab_rows, params={'per_page': 1}).json()
    rows_2 = client.get(lab_rows, params={'per_page': 1, 'page': 2}).json()

    expected = sorted(lab.name for lab in ctx.labs)
    assert first['pagination']['total_items'] == len(expected)
    assert [i['laboratory']['name'] for i in first['data']] == expected[:1]
    assert [i['laboratory']['name'] for i in second['data']] == expected[1:2]
    assert rows_1['pagination']['total_items'] == total_rows
    assert [r['line'] for r in rows_1['data']] == [FIRST_DATA_LINE]
    assert [r['line'] for r in rows_2['data']] == [FIRST_DATA_LINE + 1]

    authenticate(client, ctx.lab_users[0])
    file_id = client.get(f'{base}/draft').json()['file_id']
    draft_page = client.get(
        f'{base}/draft/rows',
        params={'per_page': 1, 'page': 2, 'file_id': file_id},
    ).json()
    assert draft_page['pagination']['total_items'] == total_rows
    assert [r['line'] for r in draft_page['data']] == [FIRST_DATA_LINE + 1]
