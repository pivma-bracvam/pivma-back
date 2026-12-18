"""Estado, estrutura, dados e métricas da avaliação ad hoc (Spec 056, US1).

Contrato em `specs/056-adhoc-evaluation/contracts/adhoc-evaluation-api.md`.
Base: `evaluation_process`, com dois laboratórios, duas substâncias, três
experimentos e duas réplicas por código (24 linhas confirmadas).
"""

import io
import re
from http import HTTPStatus
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from sqlalchemy import select

from pivma.core.services.conclusion.adhoc_evaluation import compute_metrics
from pivma.core.services.execution import results
from pivma.infra.db.models import (
    ActivityInstance,
    Alert,
    BlindLabel,
    LaboratoryResultSubmission,
    Phase,
    Task,
)
from pivma.infra.settings import Settings
from tests.factories.adhoc_evaluation_factory import (
    ACTIVITY_KEY,
    PHASE_4_KEY,
    assert_blind,
    evaluation_process,
    evaluation_run,
    events_of,
    fixed_label_order,
    url,
)
from tests.factories.bench_closure_factory import (
    confirm_results,
    csv_bytes,
    valid_rows,
)
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.sample_receipt_factory import PHASE_3_KEY

ROWS_PER_LAB = 12  # 2 códigos x 3 experimentos x 2 réplicas
# Colunas escritas à mão que o parecerista não recebe (FR-005).
HIDDEN = {'text', 'select'}


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


def _all_rows(client, process_id) -> list[dict]:
    response = client.get(
        url(process_id, '/dataset'), params={'per_page': 100}
    )
    assert response.status_code == HTTPStatus.OK, response.text
    return response.json()['data']


def _number(label: str) -> int:
    return int(re.search(r'#(\d+)$', label).group(1))


async def _labels_of(session, ctx) -> dict:
    rows = await session.execute(
        select(BlindLabel.subject_id, BlindLabel.number).where(
            BlindLabel.process_instance_id == ctx.process_id
        )
    )
    return dict(rows.all())


def _waive(client, ctx, index):
    authenticate(client, ctx.group_manager)
    response = client.post(
        f'/processes/{ctx.process_id}/phases/{PHASE_3_KEY}/laboratory-waivers',
        json={'laboratory_id': str(ctx.labs[index].id), 'reason': 'Parou.'},
        headers=ORIGIN,
    )
    assert response.status_code == HTTPStatus.CREATED, response.text


# ---------------------------------------------------------------------------
# Estado e abertura
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_state_goes_from_blocked_to_open(client, session):
    ctx = await evaluation_process(session, open=False)
    authenticate(client, ctx.evaluators[0])

    blocked = client.get(url(ctx.process_id))
    assert blocked.status_code == HTTPStatus.OK
    assert blocked.json() == {
        'status': 'blocked',
        'run_number': None,
        'opened_at': None,
        'closed_at': None,
    }

    await confirm_results(session, ctx, 1)
    opened = client.get(url(ctx.process_id)).json()
    assert opened['status'] == 'open'
    assert opened['run_number'] == 1
    assert opened['opened_at'] is not None
    assert opened['closed_at'] is None
    assert set(opened) == {'status', 'run_number', 'opened_at', 'closed_at'}


@pytest.mark.asyncio
async def test_last_confirmation_opens_the_evaluation(session):
    ctx = await evaluation_process(session, open=False)
    act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == ctx.process_id,
            ActivityInstance.key == ACTIVITY_KEY,
        )
    )
    # A confirmação do primeiro laboratório não abre a avaliação.
    assert act.status == 'BLOCKED'

    await confirm_results(session, ctx, 1)

    await session.refresh(act)
    phase = await session.get(Phase, act.phase_id)
    assert (act.status, phase.key, phase.status) == (
        'IN_PROGRESS',
        PHASE_4_KEY,
        'IN_PROGRESS',
    )
    run = await evaluation_run(session, ctx.process_id)
    [task] = await session.scalars(
        select(Task).where(Task.activity_run_id == run.id)
    )
    assert (task.status, task.assigned_role) == ('READY', 'adhoc_evaluator')
    opened = list(
        await session.scalars(
            select(Alert.user_id).where(
                Alert.process_instance_id == ctx.process_id,
                Alert.kind == 'task_opened',
                Alert.target_id == task.id,
            )
        )
    )
    assert sorted(opened) == sorted(e.id for e in ctx.evaluators)


@pytest.mark.asyncio
async def test_waiver_before_results_opens_with_one_laboratory(
    client, session
):
    ctx = await evaluation_process(session, open=False)

    _waive(client, ctx, 1)

    authenticate(client, ctx.evaluators[0])
    assert client.get(url(ctx.process_id)).json()['status'] == 'open'
    rows = _all_rows(client, ctx.process_id)
    assert {row['laboratory'] for row in rows} == {'Laboratório Cego #1'}
    assert len(rows) == ROWS_PER_LAB


# ---------------------------------------------------------------------------
# Estrutura e linhas
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_structure_lists_columns_and_labels(client, session):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])

    response = client.get(url(ctx.process_id, '/structure'))

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    shown = sorted(
        (c for c in ctx.columns if c.column_type not in HIDDEN),
        key=lambda c: c.position,
    )
    assert body['columns'] == [
        {
            'key': f'coluna_{number}',
            'label': f'Coluna #{number}',
            'column_type': c.column_type,
            'required': c.required,
            'options': None,
            'position': number,
        }
        for number, c in enumerate(shown, start=1)
    ]
    # Quem monta o catálogo escreve chave, rótulo, texto livre e opções:
    # nada disso chega ao parecerista (FR-005).
    for c in ctx.columns:
        assert f'"{c.key}"' not in response.text, c.key
        assert f'"{c.label}"' not in response.text, c.label
    for hidden in ('Límpido', 'Turvo'):
        assert hidden not in response.text
    assert body['laboratories'] == [
        'Laboratório Cego #1',
        'Laboratório Cego #2',
    ]
    assert body['substances'] == ['Substância #1', 'Substância #2']
    assert_blind(ctx, response, viewer=ctx.evaluators[0])


@pytest.mark.asyncio
async def test_column_named_after_the_substance_does_not_reach_the_evaluator(
    client, session
):
    # Quem monta o catálogo dá à coluna o nome da primeira substância do
    # processo, que a fábrica chama de `Substância 0`.
    ctx = await evaluation_process(
        session,
        columns=(
            {
                'key': 'conc_substancia_0',
                'label': 'Concentração de Substância 0 (mg/L)',
                'type': 'decimal',
                'required': True,
            },
        ),
    )
    authenticate(client, ctx.evaluators[0])

    for path in ('/structure', '/dataset', '/metrics'):
        response = client.get(url(ctx.process_id, path))

        assert response.status_code == HTTPStatus.OK, path
        assert 'conc_substancia_0' not in response.text, path
        assert 'Concentração de' not in response.text, path
        assert 'coluna_1' in response.text, path
        assert_blind(ctx, response, viewer=ctx.evaluators[0])


@pytest.mark.asyncio
async def test_rows_carry_labels_and_normalized_values(client, session):
    ctx = await evaluation_process(session, open=False)
    # O último laboratório escreve o próprio nome na observação, de texto
    # livre: a coluna não chega ao parecerista.
    rows = valid_rows(ctx, ctx.codes[1])
    for row in rows:
        row[3] = f'Lido no {ctx.labs[1].name}'
    upload = UploadFile(
        file=io.BytesIO(csv_bytes(ctx.header, rows)), filename='r.csv'
    )
    user_id = ctx.lab_users[1].id
    draft = await results.upload_draft(
        session, Settings(), ctx.process_id, user_id, upload
    )
    await session.commit()
    await results.submit_draft(
        session, ctx.process_id, user_id, draft['file_id']
    )
    await session.commit()
    authenticate(client, ctx.evaluators[0])

    response = client.get(
        url(ctx.process_id, '/dataset'), params={'per_page': 100}
    )

    assert response.status_code == HTTPStatus.OK
    data = response.json()['data']
    assert set(data[0]) == {
        'laboratory',
        'substance',
        'experiment',
        'replicate',
        'values',
    }
    values = [row['values'] for row in data]
    # Contagem, absorbância e data da leitura, pela posição no template.
    filled = {
        'coluna_1': 7,
        'coluna_2': '0.153',
        'coluna_3': '2026-12-01',
    }
    assert {tuple(sorted(v)) for v in values} == {tuple(sorted(filled))}
    assert 'Lido no' not in response.text
    assert 'Leitura sem intercorrências' not in response.text
    # A opção escolhida também não chega: o rótulo pode ser o nome químico.
    assert 'Límpido' not in response.text
    for value in values:
        assert {k: value[k] for k in filled} == filled
    assert 'codigo_amostra' not in response.text
    assert_blind(ctx, response, viewer=ctx.evaluators[0])


@pytest.mark.asyncio
async def test_rows_come_only_from_the_current_completed_run(client, session):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.group_manager)
    reopened = client.post(
        f'/processes/{ctx.process_id}/activities/results_upload/'
        f'laboratories/{ctx.labs[0].id}/reopen',
        json={'reason': 'Arquivo trocado.'},
        headers=ORIGIN,
    )
    assert reopened.status_code == HTTPStatus.CREATED, reopened.text
    _waive(client, ctx, 0)
    authenticate(client, ctx.evaluators[0])

    rows = _all_rows(client, ctx.process_id)

    assert len(rows) == ROWS_PER_LAB
    assert {row['laboratory'] for row in rows} == {'Laboratório Cego #1'}
    # O envio confirmado da execução substituída continua gravado; a API
    # não o expõe.
    kept = await session.scalar(
        select(LaboratoryResultSubmission.status).where(
            LaboratoryResultSubmission.laboratory_id == ctx.labs[0].id
        )
    )
    assert kept == 'SUBMITTED'
    labels = await _labels_of(session, ctx)
    assert ctx.labs[0].id not in labels


@pytest.mark.asyncio
async def test_resent_vial_rows_keep_the_substance_label(client, session):
    ctx = await evaluation_process(session, resend=True)
    authenticate(client, ctx.evaluators[0])

    rows = _all_rows(client, ctx.process_id)

    pairs = {(row['laboratory'], row['substance']) for row in rows}
    assert pairs == {
        (lab, substance)
        for lab in ('Laboratório Cego #1', 'Laboratório Cego #2')
        for substance in ('Substância #1', 'Substância #2')
    }
    assert len(rows) == 2 * ROWS_PER_LAB


@pytest.mark.asyncio
async def test_rows_are_ordered_by_laboratory_substance_experiment_replicate(
    client, session
):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])

    rows = _all_rows(client, ctx.process_id)

    keys = [
        (
            _number(r['laboratory']),
            _number(r['substance']),
            r['experiment'],
            r['replicate'],
        )
        for r in rows
    ]
    assert keys == sorted(keys)
    assert keys == [
        (lab, substance, experiment, replicate)
        for lab in (1, 2)
        for substance in (1, 2)
        for experiment in (1, 2, 3)
        for replicate in (1, 2)
    ]


@pytest.mark.asyncio
async def test_rows_are_paginated_with_the_standard_envelope(client, session):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])
    ordered = _all_rows(client, ctx.process_id)

    default = client.get(url(ctx.process_id, '/dataset')).json()
    first = client.get(
        url(ctx.process_id, '/dataset'), params={'per_page': 1}
    ).json()
    second = client.get(
        url(ctx.process_id, '/dataset'), params={'per_page': 1, 'page': 2}
    ).json()

    assert len(default['data']) == 20  # noqa: PLR2004
    assert default['filters_applied'] == {}
    assert default['sort'] == {'by': 'laboratory', 'order': 'asc'}
    assert first['data'] == ordered[:1]
    assert first['pagination']['total_items'] == 2 * ROWS_PER_LAB
    assert first['pagination']['has_next'] is True
    assert second['data'] == ordered[1:2]


@pytest.mark.asyncio
async def test_per_page_above_the_limit_is_rejected(client, session):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])

    response = client.get(
        url(ctx.process_id, '/dataset'), params={'per_page': 101}
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert response.json()['detail']['code'] == 'validation_error'


# ---------------------------------------------------------------------------
# Rótulos
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_labels_follow_the_draw_not_the_designation_order(
    client, session, monkeypatch
):
    ctx = await evaluation_process(session)
    substances = [s['id'] for s in ctx.substances]
    fixed_label_order(
        monkeypatch, [ctx.labs[1].id, ctx.labs[0].id, *reversed(substances)]
    )
    authenticate(client, ctx.evaluators[0])

    response = client.get(url(ctx.process_id, '/structure'))

    assert response.status_code == HTTPStatus.OK
    labels = await _labels_of(session, ctx)
    # O laboratório designado por último sai como "Laboratório Cego #1".
    assert (labels[ctx.labs[1].id], labels[ctx.labs[0].id]) == (1, 2)
    assert [labels[s] for s in substances] == [2, 1]
    assert_blind(ctx, response, viewer=ctx.evaluators[0])


@pytest.mark.asyncio
async def test_labels_are_the_same_for_every_evaluator_and_read(
    client, session
):
    ctx = await evaluation_process(session)
    reads = []
    for evaluator in (*ctx.evaluators, ctx.evaluators[0]):
        authenticate(client, evaluator)
        reads.append(_all_rows(client, ctx.process_id))

    assert reads[0] == reads[1] == reads[2]
    labels = await session.scalars(
        select(BlindLabel.subject_type).where(
            BlindLabel.process_instance_id == ctx.process_id
        )
    )
    assert sorted(labels) == ['laboratory'] * 2 + ['substance'] * 2


@pytest.mark.asyncio
async def test_waived_laboratory_without_results_gets_no_label(
    client, session
):
    ctx = await evaluation_process(session, open=False)
    _waive(client, ctx, 1)
    authenticate(client, ctx.evaluators[0])

    _all_rows(client, ctx.process_id)

    labels = await _labels_of(session, ctx)
    assert ctx.labs[0].id in labels
    assert ctx.labs[1].id not in labels


@pytest.mark.asyncio
async def test_first_access_records_the_draw_once(client, session):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])
    client.get(url(ctx.process_id, '/structure'))
    authenticate(client, ctx.evaluators[1])
    client.get(url(ctx.process_id, '/structure'))

    [event] = await events_of(session, ctx.process_id, 'ADHOC_LABELS_DRAWN')
    assert event.context_data == {'laboratory_count': 2, 'substance_count': 2}
    assert event.user_id == ctx.evaluators[0].id


async def _archive(session, ctx) -> None:
    # O arquivamento tem testes próprios; o status é gravado direto.
    ctx.process.status = 'ARCHIVED'
    await session.commit()


@pytest.mark.parametrize('path', ['/structure', '/dataset', '/metrics'])
@pytest.mark.asyncio
async def test_archived_process_without_labels_refuses_the_draw(
    client, session, path
):
    """T144: a leitura não sorteia rótulos em processo imutável."""
    ctx = await evaluation_process(session)
    await _archive(session, ctx)
    authenticate(client, ctx.evaluators[0])

    response = client.get(url(ctx.process_id, path))

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'invalid_transition'
    session.expire_all()
    labels = await session.scalars(
        select(BlindLabel).where(
            BlindLabel.process_instance_id == ctx.process_id
        )
    )
    assert list(labels) == []
    assert await events_of(session, ctx.process_id, 'ADHOC_LABELS_DRAWN') == []


@pytest.mark.asyncio
async def test_archived_process_keeps_serving_labels_already_drawn(
    client, session
):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])
    before = client.get(url(ctx.process_id, '/structure')).json()
    await _archive(session, ctx)

    response = client.get(url(ctx.process_id, '/structure'))

    assert response.status_code == HTTPStatus.OK
    assert response.json() == before


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_metrics_match_compute_metrics_over_the_same_rows(
    client, session
):
    ctx = await evaluation_process(session)
    authenticate(client, ctx.evaluators[0])
    rows = [
        {
            'laboratory': _number(r['laboratory']),
            'substance': _number(r['substance']),
            'values': r['values'],
        }
        for r in _all_rows(client, ctx.process_id)
    ]
    columns = [
        SimpleNamespace(**c)
        for c in client.get(url(ctx.process_id, '/structure')).json()[
            'columns'
        ]
    ]

    response = client.get(url(ctx.process_id, '/metrics'))

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert set(body) == {'entries'}
    assert [(e['column'], e['substance']) for e in body['entries']] == [
        ('coluna_1', 'Substância #1'),
        ('coluna_1', 'Substância #2'),
        ('coluna_2', 'Substância #1'),
        ('coluna_2', 'Substância #2'),
    ]
    assert body['entries'] == compute_metrics(rows, columns)
    assert [
        lab['laboratory'] for lab in body['entries'][0]['laboratories']
    ] == ['Laboratório Cego #1', 'Laboratório Cego #2']
    assert_blind(ctx, response, viewer=ctx.evaluators[0])
