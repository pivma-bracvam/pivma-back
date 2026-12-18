# ruff: noqa: PLR2004
"""Disputas pela mesma execução da IA (Spec 046, FR-016 e FR-016a)."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.errors import ConflictError
from pivma.core.services.processes.processes import delete_process
from pivma.core.services.submission import pre_evaluation as svc
from pivma.core.services.submission.return_review import decide_return_review
from pivma.infra.db.models import (
    Artifact,
    AuditEvent,
    DirectReviewRequest,
    EvaluationRun,
    Notification,
    ProcessInstance,
)
from tests.factories.return_review_factory import (
    committed_return_review,
    count_rows,
    split_outcomes,
)


async def _retry(engine, ctx):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        result = await svc.retry_run(
            session, ctx.evaluation_run_id, ctx.admin.id
        )
        await session.commit()
        return result


async def _contest(engine, ctx):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        result = await decide_return_review(
            session, ctx.process_id, ctx.proponent.id, 'CONTEST_AI', None
        )
        await session.commit()
        return result


async def _execute(engine, ctx):
    async with AsyncSession(engine, expire_on_commit=False) as session:
        await svc._execute(session, ctx.evaluation_run_id)


async def _evaluation_runs(engine, ctx):
    return await count_rows(
        engine,
        EvaluationRun,
        EvaluationRun.process_instance_id == ctx.process_id,
    )


async def _direct_requests(engine, ctx):
    return await count_rows(
        engine,
        DirectReviewRequest,
        DirectReviewRequest.process_instance_id == ctx.process_id,
    )


async def _reports(engine, ctx):
    return await count_rows(
        engine,
        Artifact,
        Artifact.process_instance_id == ctx.process_id,
        Artifact.key == 'ai_pre_evaluation_report',
    )


@pytest.mark.asyncio
async def test_double_retry_creates_one_run(engine, return_email_settings):
    del return_email_settings
    async with committed_return_review(engine, 'ai_failed') as ctx:
        results = await asyncio.gather(
            _retry(engine, ctx), _retry(engine, ctx), return_exceptions=True
        )

        winners, conflicts = split_outcomes(results)
        assert (len(winners), len(conflicts)) == (1, 1)
        assert await _evaluation_runs(engine, ctx) == 2
        assert (
            await count_rows(
                engine,
                AuditEvent,
                AuditEvent.process_instance_id == ctx.process_id,
                AuditEvent.event_type == 'NOTIFICATION_CANCELLED',
            )
            == 1
        )


@pytest.mark.asyncio
async def test_retry_and_contest_race_has_one_winner(engine, monkeypatch):
    original = svc.request_direct_review
    lock_held = asyncio.Event()

    async def slow_contest(*args, **kwargs):
        # A contestação já tem a trava do retorno e segura o commit para o
        # reprocessamento chegar a ela.
        lock_held.set()
        await asyncio.sleep(0.1)
        return await original(*args, **kwargs)

    async def retry_during_contest(ctx):
        await asyncio.wait_for(lock_held.wait(), timeout=5)
        return await _retry(engine, ctx)

    monkeypatch.setattr(svc, 'request_direct_review', slow_contest)
    async with committed_return_review(engine, 'ai_failed') as ctx:
        results = await asyncio.gather(
            _contest(engine, ctx),
            retry_during_contest(ctx),
            return_exceptions=True,
        )

        split_outcomes(results)
        assert isinstance(results[1], ConflictError)
        assert await _evaluation_runs(engine, ctx) == 1
        assert await _direct_requests(engine, ctx) == 1


@pytest.mark.asyncio
async def test_execute_and_retry_race_keeps_one_result(engine):
    async with committed_return_review(engine, 'ai_in_progress') as ctx:
        results = await asyncio.gather(
            _execute(engine, ctx), _retry(engine, ctx), return_exceptions=True
        )

        winners, conflicts = split_outcomes(results)
        assert (len(winners), len(conflicts)) == (1, 1)
        assert results[0] is None
        assert await _evaluation_runs(engine, ctx) == 1
        assert await _reports(engine, ctx) == 1


@pytest.mark.asyncio
async def test_execute_and_contest_race_keeps_one_result(engine):
    async with committed_return_review(engine, 'ai_in_progress') as ctx:
        results = await asyncio.gather(
            _execute(engine, ctx),
            _contest(engine, ctx),
            return_exceptions=True,
        )

        split_outcomes(results)
        assert results[0] is None
        assert await _reports(engine, ctx) == 1
        assert await _direct_requests(engine, ctx) <= 1


@pytest.mark.asyncio
async def test_execute_and_delete_race_does_not_reopen_cancelled_process(
    engine, monkeypatch
):
    original = svc.run_evaluation_pipeline
    pipeline_started = asyncio.Event()
    delete_locked = asyncio.Event()

    async def slow_pipeline(*args, **kwargs):
        pipeline_started.set()
        await asyncio.wait_for(delete_locked.wait(), timeout=5)
        return await original(*args, **kwargs)

    async def delete_while_evaluating(ctx):
        await asyncio.wait_for(pipeline_started.wait(), timeout=5)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            await delete_process(session, ctx.process_id, ctx.proponent.id)
            delete_locked.set()
            # Mantém a trava de ProcessInstance até `_execute` chegar nela.
            await asyncio.sleep(0.05)
            await session.commit()

    monkeypatch.setattr(svc, 'run_evaluation_pipeline', slow_pipeline)
    async with committed_return_review(engine, 'ai_in_progress') as ctx:
        await asyncio.gather(
            _execute(engine, ctx),
            delete_while_evaluating(ctx),
        )

        async with AsyncSession(engine) as check:
            process = await check.scalar(
                select(ProcessInstance)
                .where(ProcessInstance.id == ctx.process_id)
                .execution_options(skip_soft_delete_filter=True)
            )
            run = await check.get(EvaluationRun, ctx.evaluation_run_id)
        assert process is not None
        assert process.status == 'CANCELLED'
        assert process.deleted_at is not None
        assert run is not None
        assert run.status == 'CANCELLED'
        assert await _reports(engine, ctx) == 0
        assert (
            await count_rows(
                engine,
                AuditEvent,
                AuditEvent.process_instance_id == ctx.process_id,
                AuditEvent.event_type.in_(
                    ['AI_PRE_EVALUATION_COMPLETED', 'REVISION_REQUESTED']
                ),
            )
            == 0
        )
        assert (
            await count_rows(
                engine,
                Notification,
                Notification.process_instance_id == ctx.process_id,
                Notification.status != 'CANCELLED',
            )
            == 0
        )


@pytest.mark.asyncio
async def test_sweep_stale_runs_skips_locked_evaluation_run(
    engine, monkeypatch
):
    monkeypatch.setattr(svc, 'engine', engine)
    cutoff = (datetime.now(timezone.utc) + timedelta(minutes=1)).timestamp()
    async with committed_return_review(engine, 'ai_in_progress') as ctx:
        async with AsyncSession(engine, expire_on_commit=False) as holder:
            locked = await holder.scalar(
                select(EvaluationRun)
                .where(EvaluationRun.id == ctx.evaluation_run_id)
                .with_for_update()
            )
            assert locked is not None
            await asyncio.wait_for(svc._sweep_stale_runs(cutoff), timeout=5)
            await holder.rollback()

        async with AsyncSession(engine) as check:
            run = await check.get(EvaluationRun, ctx.evaluation_run_id)
        assert run.status == 'IN_PROGRESS'
        assert (
            await count_rows(
                engine,
                AuditEvent,
                AuditEvent.process_instance_id == ctx.process_id,
                AuditEvent.event_type.in_(
                    ['AI_PRE_EVALUATION_FAILED', 'REVISION_REQUESTED']
                ),
            )
            == 0
        )
