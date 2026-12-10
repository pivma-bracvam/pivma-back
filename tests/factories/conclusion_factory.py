"""Processo na conclusão: consolidação, deliberação e publicação (Spec 057).

Cada função parte da anterior e segue pela API, até o ponto que o teste
precisa: ``closed_evaluation`` (avaliação do Comitê ad hoc encerrada),
``submitted_consolidation``, ``open_deliberation`` (amostras destinadas) e
``concluded_process`` (deliberação registrada).
"""

from http import HTTPStatus

from sqlalchemy import func, select

from pivma.core.database.models import (
    ActivityInstance,
    ActivityRun,
    Alert,
    Artifact,
    Assignment,
    AuditEvent,
    ClarificationRequest,
    FinalDeliberation,
    Notification,
    ProcessInstance,
    TechnicalConsolidation,
)
from pivma.core.process_engine import utc_now
from tests.factories.adhoc_evaluation_factory import (
    administrator,
    evaluation_process,
    pdf_bytes,
    save_opinion,
    submit_opinion,
)
from tests.factories.adhoc_evaluation_factory import (
    url as evaluation_url,
)
from tests.factories.bench_closure_factory import disposal_payload
from tests.factories.collection_template_factory import ORIGIN, authenticate
from tests.factories.participant_factory import (
    ConflictInterestDeclarationFactory,
    grant_cargo,
)
from tests.factories.sample_factory import _user, assign_lab, lab_user

TEXTS = {
    'divergences': 'Os pareceres divergem sobre a variabilidade.',
    'limitations': 'Dois laboratórios, sem réplica temporal.',
    'complementary_requests': 'Novo ensaio com substância de referência.',
}
DELIBERATION = {
    'verdict': 'validated',
    'justification': 'Os resultados sustentam a validação do método.',
    'recommendations': 'Revisar o método em cinco anos.',
}
REPORT = pdf_bytes('relatório técnico final')


def ok(response, status=HTTPStatus.OK):
    assert response.status_code == status, response.text
    return response.json()


def error_code(response) -> str:
    return response.json()['detail']['code']


# ---------------------------------------------------------------------------
# Chamadas à API
# ---------------------------------------------------------------------------


def consolidation_url(process_id, path: str = '') -> str:
    return f'/processes/{process_id}/technical-consolidation{path}'


def read_panel(client, process_id):
    return client.get(consolidation_url(process_id))


def save_consolidation(client, process_id, **texts):
    """Sem `texts`, salva os três; com algum, só os informados."""
    return client.put(
        consolidation_url(process_id), json=texts or TEXTS, headers=ORIGIN
    )


def submit_consolidation(client, process_id):
    return client.post(
        consolidation_url(process_id, '/submit'), headers=ORIGIN
    )


def clarifications_url(process_id, path: str = '') -> str:
    return f'/processes/{process_id}/clarifications{path}'


def list_clarifications(client, process_id, **params):
    return client.get(clarifications_url(process_id), params=params)


def request_clarification(
    client, process_id, recipient, message='Qual foi o lote do reagente?'
):
    return client.post(
        clarifications_url(process_id),
        json={'recipient_id': str(recipient.id), 'message': message},
        headers=ORIGIN,
    )


def answer_clarification(
    client, process_id, clarification_id, answer='Lote 42, sem desvio.'
):
    return client.post(
        clarifications_url(process_id, f'/{clarification_id}/answer'),
        json={'answer': answer},
        headers=ORIGIN,
    )


def deliberation_url(process_id, path: str = '') -> str:
    return f'/processes/{process_id}/final-deliberation{path}'


def read_deliberation(client, process_id):
    return client.get(deliberation_url(process_id))


def read_report(client, process_id):
    return client.get(deliberation_url(process_id, '/report'))


def deliberate(client, process_id, *, report=('laudo.pdf', REPORT), **fields):
    """Delibera com os campos padrão; campo `None` fica fora do envio."""
    data = {
        key: value
        for key, value in {**DELIBERATION, **fields}.items()
        if value is not None
    }
    files = (
        {'report': (*report, 'application/pdf')} if report is not None else {}
    )
    return client.post(
        deliberation_url(process_id), data=data, files=files, headers=ORIGIN
    )


def publish(client, process_id, is_public=True):
    return client.patch(
        deliberation_url(process_id, '/publication'),
        json={'is_public': is_public},
        headers=ORIGIN,
    )


def dispose_samples(client, ctx, index: int) -> None:
    """O laboratório `index` registra a destinação dos frascos dele."""
    authenticate(client, ctx.lab_users[index])
    ok(
        client.post(
            f'/processes/{ctx.process_id}/sample-disposal',
            json=disposal_payload(ctx.codes[index]),
            headers=ORIGIN,
        ),
        HTTPStatus.CREATED,
    )


# ---------------------------------------------------------------------------
# Cenários
# ---------------------------------------------------------------------------


async def closed_evaluation(
    client, session, *, votes=('favorable', 'unfavorable'), **options
):
    """Um parecerista por voto; o último envio encerra a avaliação.

    `options` vai para ``evaluation_process``.
    """
    ctx = await evaluation_process(
        session, evaluator_count=len(votes), **options
    )
    for evaluator, vote in zip(ctx.evaluators, votes, strict=True):
        authenticate(client, evaluator)
        # A primeira leitura sorteia os rótulos cegos.
        ok(client.get(evaluation_url(ctx.process_id, '/structure')))
        ok(save_opinion(client, ctx.process_id, vote))
        ok(submit_opinion(client, ctx.process_id))
    return ctx


async def submitted_consolidation(client, session, **options):
    """O Grupo Gestor envia a consolidação."""
    ctx = await closed_evaluation(client, session, **options)
    authenticate(client, ctx.group_manager)
    ok(save_consolidation(client, ctx.process_id))
    ok(submit_consolidation(client, ctx.process_id))
    return ctx


async def open_deliberation(client, session, **options):
    """Todos os laboratórios destinam as amostras: a deliberação abre."""
    ctx = await submitted_consolidation(client, session, **options)
    for index in range(len(ctx.labs)):
        dispose_samples(client, ctx, index)
    return ctx


async def concluded_process(
    client, session, *, verdict='validated', **options
):
    """O Grupo Gestor registra a deliberação; o processo encerra."""
    ctx = await open_deliberation(client, session, **options)
    authenticate(client, ctx.group_manager)
    ok(
        deliberate(client, ctx.process_id, verdict=verdict),
        HTTPStatus.CREATED,
    )
    return ctx


async def cast(session, ctx) -> dict:
    """Uma pessoa por cargo da matriz, mais `outsider`, de fora."""
    people = {
        'admin': await administrator(session),
        'bracvam': ctx.bracvam,
        'group_manager': ctx.group_manager,
        'study_manager': ctx.study_manager,
        'adhoc_evaluator': ctx.evaluators[0],
        'participating_laboratory': ctx.lab_users[0],
        'sample_selection_group': ctx.selector,
        'lead_laboratory': await lab_user(session, ctx.labs[0]),
        'outsider': await _user(session),
    }
    await assign_lab(
        session,
        ctx.process_id,
        ctx.labs[0],
        role_key='lead_laboratory',
        user=people['lead_laboratory'],
    )
    for role_key in (
        'statistician',
        'peer_reviewer',
        'proponent',
        'sponsor',
        'regulatory_observer',
        'collaborator',
    ):
        people[role_key] = await _user(session)
        await grant_cargo(
            session,
            process_id=ctx.process_id,
            user=people[role_key],
            role_key=role_key,
        )
    return people


def timeline(client, process_id) -> list[dict]:
    """Linha do tempo como a pessoa logada a lê."""
    response = client.get(
        f'/processes/{process_id}/timeline', params={'per_page': 100}
    )
    return ok(response)['data']


async def end_process(session, process_id, status) -> None:
    """Encerra o processo direto no banco, sem passar pela deliberação."""
    process = await session.get(ProcessInstance, process_id)
    process.status = status
    process.closed_at = utc_now()
    process.closure_reason = 'Encerrado no teste.'
    await session.commit()


def status_by_cargo(client, people, request) -> dict:
    """Resposta de `request` a cada pessoa, por cargo; `None`, sem login."""
    found = {}
    for cargo, user in people.items():
        authenticate(client, user)
        found[cargo] = request().status_code
    client.cookies.clear()
    found[None] = request().status_code
    return found


async def declare_conflict(session, process_id, user, role_key=None) -> None:
    """Conflito vigente; com `role_key`, dá antes o cargo à pessoa."""
    if role_key is not None:
        await grant_cargo(
            session, process_id=process_id, user=user, role_key=role_key
        )
    assignment = await session.scalar(
        select(Assignment).where(
            Assignment.process_instance_id == process_id,
            Assignment.user_id == user.id,
            Assignment.revoked_at.is_(None),
        )
    )
    session.add(
        ConflictInterestDeclarationFactory(
            assignment=assignment, has_conflict=True
        )
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Leituras do banco
# ---------------------------------------------------------------------------


async def conclusion_snapshot(session, process_id) -> tuple:
    """O que "nada muda" compara (tasks.md): o processo, as atividades e
    execuções, o conteúdo das três tabelas e a contagem de artefatos,
    eventos, alerts e e-mails."""

    async def count(model):
        return await session.scalar(
            select(func.count())
            .select_from(model)
            .where(model.process_instance_id == process_id)
        )

    async def rows(stmt):
        result = await session.execute(
            stmt.execution_options(populate_existing=True)
        )
        return [tuple(row) for row in result]

    async def contents(model):
        return await rows(
            select(*model.__table__.columns)
            .where(model.process_instance_id == process_id)
            .order_by(model.id)
        )

    return (
        await contents(TechnicalConsolidation),
        await contents(ClarificationRequest),
        await contents(FinalDeliberation),
        await rows(
            select(ProcessInstance.status, ProcessInstance.closed_at).where(
                ProcessInstance.id == process_id
            )
        ),
        await rows(
            select(
                ActivityInstance.key,
                ActivityInstance.status,
                ActivityRun.id,
                ActivityRun.status,
            )
            .outerjoin(
                ActivityRun,
                ActivityRun.activity_instance_id == ActivityInstance.id,
            )
            .where(ActivityInstance.process_instance_id == process_id)
            .order_by(ActivityInstance.key, ActivityRun.id)
        ),
        *[
            await count(model)
            for model in (Artifact, AuditEvent, Alert, Notification)
        ],
    )
