"""Processo com a avaliação do Comitê ad hoc aberta (Spec 056).

``EVALUATION_TEMPLATE`` é o ``RECEIPT_TEMPLATE`` da Spec 055 com a fase 4
real do template 1. ``evaluation_process`` parte de ``results_process``,
designa os pareceristas, o Grupo Gestor e o Gerente do Estudo e confirma os
resultados de cada laboratório; a confirmação do último abre a avaliação.
"""

import json
from copy import deepcopy
from types import SimpleNamespace
from uuid import UUID

from sqlalchemy import func, select

from pivma.bootstrap_process_templates import load_yaml_template
from pivma.core import adhoc_evaluation_service
from pivma.core.authorization import (
    ADMINISTRATIVE_PERMISSIONS,
    PROCESS_PARTICIPANTS_MANAGE,
    USERS_MANAGE,
)
from pivma.core.database.models import (
    ActivityInstance,
    ActivityRun,
    AdhocOpinion,
    Alert,
    Artifact,
    Assignment,
    AuditEvent,
    BlindLabel,
    StudySubstance,
)
from tests.conftest import _make_rbac_user
from tests.factories.bench_closure_factory import (
    confirm_results,
    results_process,
)
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user
from tests.factories.sample_receipt_factory import (
    RECEIPT_TEMPLATE,
    TEMPLATES_DIR,
)

PHASE_4_KEY = 'phase_4_evaluation_conclusion'
ACTIVITY_KEY = adhoc_evaluation_service.ACTIVITY_KEY
EVALUATOR = adhoc_evaluation_service.EVALUATOR_ROLE


def _phase_4() -> dict:
    """Fase 4 do template 1, terceira fase do template de teste."""
    data = load_yaml_template(TEMPLATES_DIR / '01_pre_validated_method.yaml')
    phase = deepcopy(
        next(p for p in data['phases'] if p['key'] == PHASE_4_KEY)
    )
    return {**phase, 'order_index': 3}


EVALUATION_TEMPLATE = {
    **RECEIPT_TEMPLATE,
    'process_template': {
        'key': 'adhoc_evaluation_probe',
        'name': 'Avaliação do Comitê ad hoc',
        'version': 1,
    },
    'phases': [*RECEIPT_TEMPLATE['phases'], _phase_4()],
}


async def add_evaluator(session, ctx):
    """Designa um parecerista novo no processo."""
    evaluator = await _user(session)
    await grant_cargo(
        session,
        process_id=ctx.process_id,
        user=evaluator,
        role_key='adhoc_evaluator',
    )
    ctx.evaluators.append(evaluator)
    return evaluator


async def evaluation_process(
    session,
    *,
    lab_count: int = 2,
    evaluator_count: int = 2,
    open: bool = True,  # noqa: A002
    **options,
) -> SimpleNamespace:
    """Processo com os resultados confirmados e a avaliação aberta.

    Os pareceristas (`evaluators`), o Grupo Gestor (`group_manager`) e o
    Gerente do Estudo (`study_manager`) são designados antes dos
    resultados. Sem `open`, o último laboratório não confirma, e a
    avaliação fica bloqueada. `options` vai para ``results_process``.
    """
    ctx = await results_process(
        session,
        lab_count=lab_count,
        process_template=EVALUATION_TEMPLATE,
        **options,
    )
    ctx.sds_artifact_ids = list(
        await session.scalars(
            select(StudySubstance.sds_artifact_id).where(
                StudySubstance.process_instance_id == ctx.process_id
            )
        )
    )
    ctx.evaluators = []
    for _ in range(evaluator_count):
        await add_evaluator(session, ctx)
    ctx.study_manager = await _user(session)
    await grant_cargo(
        session,
        process_id=ctx.process_id,
        user=ctx.study_manager,
        role_key='study_manager',
    )
    confirmed = lab_count if open else lab_count - 1
    for index in range(confirmed):
        await confirm_results(session, ctx, index)
    return ctx


def fixed_label_order(monkeypatch, order) -> None:
    """Troca o sorteio dos rótulos pela ordem de `order` (ids): o primeiro
    da lista recebe o menor número. Ids fora da lista vão para o fim."""
    position = {UUID(str(item)): index for index, item in enumerate(order)}

    def ordered(subject_ids):
        subject_ids.sort(
            key=lambda s: (position.get(s, len(position)), str(s))
        )

    monkeypatch.setattr(adhoc_evaluation_service, '_shuffle', ordered)


def pdf_bytes(text: str = 'parecer') -> bytes:
    return f'%PDF-1.4 {text}'.encode()


# ---------------------------------------------------------------------------
# Chamadas à API
# ---------------------------------------------------------------------------


def url(process_id, path: str = '') -> str:
    return f'/processes/{process_id}/adhoc-evaluation{path}'


def save_opinion(
    client,
    process_id,
    classification='favorable',
    justification='Os dados sustentam a validação.',
):
    """Salva o rascunho com os dois campos: o `PUT` substitui o rascunho
    inteiro."""
    return client.put(
        url(process_id, '/opinion'),
        json={
            'classification': classification,
            'justification': justification,
        },
        headers=ORIGIN,
    )


def attach_pdf(client, process_id, content=None, filename='parecer.pdf'):
    return client.post(
        url(process_id, '/opinion/attachment'),
        files={'file': (filename, content or pdf_bytes(), 'application/pdf')},
        headers=ORIGIN,
    )


def submit_opinion(client, process_id):
    return client.post(url(process_id, '/opinion/submit'), headers=ORIGIN)


def close_evaluation(client, process_id):
    return client.post(url(process_id, '/close'), headers=ORIGIN)


async def participants_manager(session):
    """Quem gere qualquer cargo (`process.participants.manage`): o template
    de teste não tem a fase 2, de onde viria a edição por cargo."""
    return await _make_rbac_user(
        session,
        system_key=None,
        name='Gestão de participantes',
        codes=(PROCESS_PARTICIPANTS_MANAGE,),
    )


async def administrator(session):
    """Administrador que desativa contas (`DELETE /users/{id}`)."""
    return await _make_rbac_user(
        session,
        system_key='administrator',
        name='Administrador',
        codes=(*ADMINISTRATIVE_PERMISSIONS, USERS_MANAGE),
    )


async def assignment_id(session, process_id, user, role_key):
    return await session.scalar(
        select(Assignment.id).where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user.id,
            Assignment.role_key == role_key,
            Assignment.revoked_at.is_(None),
        )
    )


async def revoke(client, session, ctx, user, *, actor, role_key=EVALUATOR):  # noqa: PLR0913
    """`actor` revoga a designação `role_key` de `user` pela API."""
    target = await assignment_id(session, ctx.process_id, user, role_key)
    authenticate(client, actor)
    return client.delete(
        f'/processes/{ctx.process_id}/participants/{target}', headers=ORIGIN
    )


def deactivate(client, admin, user):
    authenticate(client, admin)
    return client.delete(f'/users/{user.id}', headers=ORIGIN)


def reopen_results(client, ctx, index=0):
    """O Grupo Gestor reabre o envio dos resultados do laboratório."""
    authenticate(client, ctx.group_manager)
    return client.post(
        f'/processes/{ctx.process_id}/activities/results_upload/'
        f'laboratories/{ctx.labs[index].id}/reopen',
        json={'reason': 'Arquivo trocado.'},
        headers=ORIGIN,
    )


# ---------------------------------------------------------------------------
# Leituras do banco
# ---------------------------------------------------------------------------


async def evaluation_snapshot(session, process_id) -> tuple:
    """O que "nada gravado" compara (tasks.md): linhas de pareceres,
    rótulos, artefatos, eventos e alerts do processo e o status da
    atividade e das execuções da avaliação."""

    async def count(model):
        return await session.scalar(
            select(func.count())
            .select_from(model)
            .where(model.process_instance_id == process_id)
        )

    act_status = await session.scalar(
        select(ActivityInstance.status)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == ACTIVITY_KEY,
        )
        .execution_options(populate_existing=True)
    )
    runs = await session.execute(
        select(ActivityRun.id, ActivityRun.status)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == ACTIVITY_KEY,
        )
        .order_by(ActivityRun.run_number)
        .execution_options(populate_existing=True)
    )
    opinions = await session.execute(
        select(
            AdhocOpinion.id,
            AdhocOpinion.status,
            AdhocOpinion.classification,
            AdhocOpinion.justification,
            AdhocOpinion.pdf_artifact_id,
        )
        .where(AdhocOpinion.process_instance_id == process_id)
        .order_by(AdhocOpinion.id)
        .execution_options(populate_existing=True)
    )
    return (
        await count(AdhocOpinion),
        await count(BlindLabel),
        await count(Artifact),
        await count(AuditEvent),
        await count(Alert),
        act_status,
        [tuple(row) for row in runs],
        [tuple(row) for row in opinions],
    )


async def evaluation_run(session, process_id, run_number=None):
    """Execução da avaliação: a de `run_number` ou a mais recente."""
    stmt = (
        select(ActivityRun)
        .join(ActivityInstance)
        .where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == ACTIVITY_KEY,
        )
        .order_by(ActivityRun.run_number.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )
    if run_number is not None:
        stmt = stmt.where(ActivityRun.run_number == run_number)
    return await session.scalar(stmt)


async def opinion_number(session, process_id, user) -> int | None:
    """Número sorteado no encerramento para o parecer de `user`.

    Consulta direta: o sorteio é aleatório, e o teste precisa saber qual
    número coube a quem para chegar à rota pelo número.
    """
    return await session.scalar(
        select(AdhocOpinion.evaluator_number)
        .where(
            AdhocOpinion.process_instance_id == process_id,
            AdhocOpinion.evaluator_user_id == user.id,
            AdhocOpinion.deleted_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


async def events_of(session, process_id, event_type) -> list[AuditEvent]:
    return list(
        await session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.process_instance_id == process_id,
                AuditEvent.event_type == event_type,
            )
            .order_by(AuditEvent.created_at)
        )
    )


def _quoted(value) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def assert_blind(ctx, response, *, viewer) -> None:
    """Cego (tasks.md): o corpo não traz laboratório, código cego,
    substância real, SDS, proponente nem o outro parecerista.

    Nomes de pessoa e `username` vão entre aspas, como valores JSON, para
    que `test1` não case com o `test12` de quem lê.
    """
    body = response.text
    loose = [
        *(str(lab.id) for lab in ctx.labs),
        *(lab.name for lab in ctx.labs),
        *(code for codes in ctx.codes for code in codes),
        *([ctx.replaced_code] if getattr(ctx, 'replaced_code', None) else []),
        str(ctx.creator.id),
        ctx.creator.email,
    ]
    for substance in ctx.substances:
        loose.extend([
            str(substance['id']),
            substance['chemical_name'],
            substance['cas_number'],
            substance['lot'],
            substance['reference_classification'],
        ])
    loose.extend(str(i) for i in ctx.sds_artifact_ids if i is not None)
    loose.append('sds.pdf')
    quoted = [_quoted(ctx.creator.username), _quoted(ctx.creator.full_name)]
    for other in ctx.evaluators:
        if other.id == viewer.id:
            continue
        loose.extend([str(other.id), other.email])
        quoted.extend([_quoted(other.username), _quoted(other.full_name)])
    for value in loose:
        assert value not in body, value
    for value in quoted:
        assert value not in body, value
