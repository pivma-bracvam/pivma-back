"""Uploads e confirmações simultâneos dos resultados (Spec 055, US1).

Como em `test_sample_receipt_concurrency.py`, os dados são confirmados fora
da transação do teste para que as requisições concorram de verdade, e todas
as tabelas são esvaziadas ao final.
"""

import asyncio
from http import HTTPStatus

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.app import app
from pivma.core.services.execution.results import RESULTS_KEY
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    LaboratoryResultSubmission,
)
from pivma.infra.db.session import get_session
from tests.api.routers.test_participant_concurrency import run_concurrently
from tests.api.routers.test_sample_receipt_concurrency import (
    _headers,  # noqa: PLC2701
    _session_factory,  # noqa: PLC2701
    _truncate,  # noqa: PLC2701
)
from tests.factories.bench_closure_factory import (
    csv_bytes,
    results_process,
    valid_csv,
    valid_rows,
)
from tests.factories.sample_receipt_factory import PHASE_3_KEY


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


async def _setup(engine):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        return await results_process(session)


def _run(engine, requests):
    app.dependency_overrides[get_session] = _session_factory(engine)
    try:
        with TestClient(app, base_url='https://testserver') as client:
            return list(run_concurrently(client, requests))
    finally:
        app.dependency_overrides.clear()


def _upload(ctx, content):
    url = f'/processes/{ctx.process_id}/results/draft'
    headers = _headers(ctx.lab_users[0].id)
    files = {'file': ('resultados.csv', content, 'text/csv')}
    return lambda client: client.put(url, files=files, headers=headers)


def _submit(ctx, file_id):
    url = f'/processes/{ctx.process_id}/results/draft/submit'
    headers = _headers(ctx.lab_users[0].id)
    body = {'file_id': file_id}
    return lambda client: client.post(url, json=body, headers=headers)


def _waive(ctx):
    url = (
        f'/processes/{ctx.process_id}/phases/{PHASE_3_KEY}/laboratory-waivers'
    )
    headers = _headers(ctx.group_manager.id)
    body = {'laboratory_id': str(ctx.labs[0].id), 'reason': 'Concorrência.'}
    return lambda client: client.post(url, json=body, headers=headers)


async def _bench_state(engine, ctx):
    """Execução de `results_upload` do laboratório 0 e seus envios."""
    async with AsyncSession(engine) as session:
        run = (
            await session.execute(
                select(ActivityRun)
                .join(ActivityInstance)
                .where(
                    ActivityInstance.process_instance_id == ctx.process_id,
                    ActivityInstance.key == RESULTS_KEY,
                    ActivityRun.laboratory_id == ctx.labs[0].id,
                )
            )
        ).scalar_one()
        submissions = list(
            await session.scalars(
                select(LaboratoryResultSubmission).where(
                    LaboratoryResultSubmission.activity_run_id == run.id
                )
            )
        )
        return run.status, submissions


def test_two_uploads_at_once_keep_one_draft(engine):
    ctx = asyncio.run(_setup(engine))
    try:
        broken = csv_bytes(
            ctx.header, valid_rows(ctx, ctx.codes[0])[1:]
        )  # falta uma linha: o rascunho fica com erro
        responses = _run(
            engine, [_upload(ctx, valid_csv(ctx)), _upload(ctx, broken)]
        )

        assert [r.status_code for r in responses] == [
            HTTPStatus.OK,
            HTTPStatus.OK,
        ]
        # O índice único parcial e a trava do processo deixam um registro
        # só por execução; conferido no banco, que a API não expõe.
        _, submissions = asyncio.run(_bench_state(engine, ctx))
        assert [s.status for s in submissions] == ['DRAFT']
    finally:
        asyncio.run(_truncate(engine))


def test_submit_and_waiver_at_once_never_do_both(engine):
    ctx = asyncio.run(_setup(engine))
    try:
        app.dependency_overrides[get_session] = _session_factory(engine)
        with TestClient(app, base_url='https://testserver') as client:
            uploaded = _upload(ctx, valid_csv(ctx))(client)
        app.dependency_overrides.clear()
        assert uploaded.status_code == HTTPStatus.OK, uploaded.text

        submitted, waived = _run(
            engine, [_submit(ctx, uploaded.json()['file_id']), _waive(ctx)]
        )

        assert waived.status_code == HTTPStatus.CREATED, waived.text
        status, submissions = asyncio.run(_bench_state(engine, ctx))
        statuses = [s.status for s in submissions]
        if submitted.status_code == HTTPStatus.OK:
            assert (status, statuses) == ('COMPLETED', ['SUBMITTED'])
        else:
            assert submitted.status_code == HTTPStatus.CONFLICT
            assert (status, statuses) == ('WAIVED', ['DRAFT'])
    finally:
        app.dependency_overrides.clear()
        asyncio.run(_truncate(engine))
