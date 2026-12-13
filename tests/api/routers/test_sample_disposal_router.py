"""Rotas da destinação das amostras (Spec 055, US3).

Um teste por comportamento do contrato. A base é `disposal_process`: cada
laboratório com os resultados confirmados e `sample_disposal` em andamento.
"""

from decimal import Decimal
from http import HTTPStatus

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from pivma.core.access.authorization import LABORATORY_RUN_NOT_FOUND
from pivma.core.services.samples import disposal as sample_disposal_service
from pivma.core.services.samples.disposal import (
    DISPOSAL_TERM_TEXT,
    DISPOSAL_TERM_VERSION,
)
from pivma.infra.db.models import (
    Artifact,
    AuditEvent,
    Notification,
    SampleDisposal,
    SampleDisposalItem,
)
from tests.factories.bench_closure_factory import (
    assert_confidential,
    bench_snapshot,
    disposal_payload,
    disposal_process,
    run_of,
)
from tests.factories.collection_template_factory import (
    ORIGIN,
    authenticate,
    catalog_manager,
    collection_template,
    linked_process,
)
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user  # noqa: PLC2701
from tests.factories.sample_receipt_factory import PHASE_3_KEY

PDF = b'%PDF-1.4 manifesto de transporte'
LAB_A, LAB_B = 0, 1
SECOND_RUN = 2


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest_asyncio.fixture
async def ctx(session):
    return await disposal_process(session)


def _base(ctx):
    return f'/processes/{ctx.process_id}/sample-disposal'


def _code(response):
    return response.json()['detail']['code']


def _send(client, ctx, payload):
    return client.post(_base(ctx), json=payload, headers=ORIGIN)


def _mtr(client, ctx, content=PDF, filename='mtr.pdf'):
    return client.put(
        f'{_base(ctx)}/mtr',
        files={'file': (filename, content, 'application/pdf')},
        headers=ORIGIN,
    )


async def _with_cargo(session, ctx, role_key):
    user = await _user(session)
    await grant_cargo(
        session, process_id=ctx.process_id, user=user, role_key=role_key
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


async def _submitted(client, ctx, index=LAB_A):
    authenticate(client, ctx.lab_users[index])
    response = _send(client, ctx, disposal_payload(ctx.codes[index]))
    assert response.status_code == HTTPStatus.CREATED, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Inventário (T063, T064)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_inventory_lists_received_vials_and_the_term(client, session):
    ctx = await disposal_process(
        session, resend=True, vial_nominal_quantity=5.0, vial_unit='mL'
    )
    authenticate(client, ctx.lab_users[LAB_A])

    response = client.get(f'{_base(ctx)}/inventory')

    assert response.status_code == HTTPStatus.OK, response.text
    body = response.json()
    vials = {v['code']: v for v in body['vials']}
    assert set(vials) == {ctx.replaced_code, *ctx.codes[LAB_A]}
    assert vials[ctx.replaced_code]['replaced'] is True
    for code in ctx.codes[LAB_A]:
        assert vials[code] == {
            'code': code,
            'nominal_quantity': '5.0',
            'unit': 'mL',
            'replaced': False,
        }
    assert body['laboratory']['id'] == str(ctx.labs[LAB_A].id)
    assert body['run_number'] == 1
    assert body['mtr'] is None
    assert body['term'] == {
        'version': DISPOSAL_TERM_VERSION,
        'text': DISPOSAL_TERM_TEXT,
    }
    assert_confidential(ctx, response, other_labs=[LAB_B])


@pytest.mark.parametrize('who', ['group_manager', 'statistician'])
@pytest.mark.asyncio
async def test_inventory_is_404_for_who_is_not_the_laboratory(
    client, session, ctx, who
):
    user = (
        ctx.group_manager
        if who == 'group_manager'
        else await _with_cargo(session, ctx, who)
    )
    authenticate(client, user)

    response = client.get(f'{_base(ctx)}/inventory')

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'


@pytest.mark.asyncio
async def test_inventory_after_submission_is_409(client, ctx):
    await _submitted(client, ctx)

    response = client.get(f'{_base(ctx)}/inventory')

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'


# ---------------------------------------------------------------------------
# Envio (T065, T066, T067)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_balanced_submission_completes_the_run(client, session, ctx):
    notifications = await session.scalar(
        select(func.count()).select_from(Notification)
    )
    payload = disposal_payload(ctx.codes[LAB_A])
    payload['items'][0].update(method='autoclaving', tracking_code='AUT-01')

    authenticate(client, ctx.lab_users[LAB_A])
    response = _send(client, ctx, payload)

    assert response.status_code == HTTPStatus.CREATED, response.text
    body = response.json()
    assert body['accepted_by']['id'] == str(ctx.lab_users[LAB_A].id)
    assert body['accepted_at']
    assert body['term'] == {
        'version': DISPOSAL_TERM_VERSION,
        'text': DISPOSAL_TERM_TEXT,
    }
    assert body['mtr'] is None
    assert [i['code'] for i in body['items']] == sorted(ctx.codes[LAB_A])
    assert body['items'][0]['received_quantity'] == '5.000000'
    disposal = await session.scalar(select(SampleDisposal))
    assert disposal.created_by == ctx.lab_users[LAB_A].id
    assert disposal.term_text == DISPOSAL_TERM_TEXT
    assert disposal.term_version == DISPOSAL_TERM_VERSION
    assert disposal.term_accepted_at is not None
    items = list(await session.scalars(select(SampleDisposalItem)))
    assert len(items) == len(ctx.codes[LAB_A])
    assert {i.received_quantity for i in items} == {Decimal('5.0')}
    assert len(
        await _events(session, ctx.process_id, 'SAMPLE_DISPOSAL_SUBMITTED')
    )
    assert (await run_of(session, ctx, 'sample_disposal')).status == (
        'COMPLETED'
    )
    assert (await run_of(session, ctx, 'sample_disposal', LAB_B)).status == (
        'IN_PROGRESS'
    )
    # FR-024: nenhum e-mail novo (conferido no banco).
    assert (
        await session.scalar(select(func.count()).select_from(Notification))
        == notifications
    )


@pytest.mark.asyncio
async def test_unbalanced_item_is_refused_pointing_the_item(
    client, session, ctx
):
    payload = disposal_payload(ctx.codes[LAB_A])
    payload['items'][1]['disposed_quantity'] = '1.7'
    authenticate(client, ctx.lab_users[LAB_A])
    before = await bench_snapshot(session, ctx.process_id)

    response = _send(client, ctx, payload)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'mass_balance_mismatch'
    assert [f['field'] for f in response.json()['detail']['fields']] == [
        'items.1'
    ]
    assert await bench_snapshot(session, ctx.process_id) == before


def _negative(payload):
    payload['items'][0]['consumed_quantity'] = '-1'


def _not_accepted(payload):
    payload['term_accepted'] = False


def _no_term(payload):
    del payload['term_accepted']


def _no_term_version(payload):
    del payload['term_version']


def _return_without_tracking(payload):
    payload['items'][0]['method'] = 'return'


def _unknown_method(payload):
    payload['items'][0]['method'] = 'enterrar'


@pytest.mark.parametrize(
    'change',
    [
        _negative,
        _not_accepted,
        _no_term,
        _no_term_version,
        _return_without_tracking,
        _unknown_method,
    ],
)
@pytest.mark.asyncio
async def test_invalid_body_is_refused(client, session, ctx, change):
    payload = disposal_payload(ctx.codes[LAB_A])
    change(payload)
    authenticate(client, ctx.lab_users[LAB_A])
    before = await bench_snapshot(session, ctx.process_id)

    response = _send(client, ctx, payload)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'validation_error'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_term_changed_after_reading_is_refused(
    client, session, ctx, monkeypatch
):
    # O laboratório leu a versão vigente; antes do envio, o termo mudou.
    payload = disposal_payload(ctx.codes[LAB_A])
    monkeypatch.setattr(
        sample_disposal_service,
        'DISPOSAL_TERM_VERSION',
        DISPOSAL_TERM_VERSION + 1,
    )
    authenticate(client, ctx.lab_users[LAB_A])
    before = await bench_snapshot(session, ctx.process_id)

    response = _send(client, ctx, payload)

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'disposal_term_outdated'
    assert await bench_snapshot(session, ctx.process_id) == before


def _missing(ctx):
    return ctx.codes[LAB_A][1:]


def _repeated(ctx):
    return [*ctx.codes[LAB_A], ctx.codes[LAB_A][0]]


def _other_lab(ctx):
    return [*ctx.codes[LAB_A], ctx.codes[LAB_B][0]]


@pytest.mark.parametrize('codes', [_missing, _repeated, _other_lab])
@pytest.mark.asyncio
async def test_codes_must_match_the_inventory(client, session, ctx, codes):
    authenticate(client, ctx.lab_users[LAB_A])
    before = await bench_snapshot(session, ctx.process_id)

    response = _send(client, ctx, disposal_payload(codes(ctx)))

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    assert _code(response) == 'inventory_mismatch'
    assert ctx.codes[LAB_B][0] not in response.text
    assert await bench_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# MTR (T068, T069)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_second_mtr_replaces_the_first(client, session, ctx):
    authenticate(client, ctx.lab_users[LAB_A])

    first = _mtr(client, ctx)
    second = _mtr(client, ctx, filename='mtr-corrigido.pdf')

    assert first.status_code == HTTPStatus.OK, first.text
    assert second.status_code == HTTPStatus.OK, second.text
    assert second.json()['filename'] == 'mtr-corrigido.pdf'
    old = await session.get(
        Artifact, first.json()['id'], populate_existing=True
    )
    assert old.status == 'SUPERSEDED'
    assert (
        len(
            await _events(
                session, ctx.process_id, 'SAMPLE_DISPOSAL_MTR_ATTACHED'
            )
        )
        == SECOND_RUN
    )
    inventory = client.get(f'{_base(ctx)}/inventory').json()
    assert inventory['mtr']['id'] == second.json()['id']
    sent = _send(client, ctx, disposal_payload(ctx.codes[LAB_A])).json()
    assert sent['mtr']['id'] == second.json()['id']
    downloaded = client.get(f'{_base(ctx)}/{ctx.labs[LAB_A].id}/mtr')
    assert downloaded.status_code == HTTPStatus.OK
    assert downloaded.content == PDF


@pytest.mark.parametrize(
    ('content', 'filename', 'status', 'code'),
    [
        (b'texto qualquer', 'mtr.pdf', 422, 'invalid_mtr_file'),
        (PDF, 'mtr.png', 422, 'extension_not_allowed'),
        (b'', 'mtr.pdf', 400, 'empty_file'),
        (b'%PDF-' + b'x' * 1024 * 1024, 'mtr.pdf', 413, 'file_too_large'),
    ],
)
@pytest.mark.asyncio
async def test_invalid_mtr_records_nothing(  # noqa: PLR0913, PLR0917
    client, session, ctx, monkeypatch, content, filename, status, code
):
    monkeypatch.setenv('ATTACHMENT_MAX_SIZE_MB', '1')
    authenticate(client, ctx.lab_users[LAB_A])
    before = await bench_snapshot(session, ctx.process_id)

    response = _mtr(client, ctx, content, filename)

    assert response.status_code == status, response.text
    assert _code(response) == code
    assert await bench_snapshot(session, ctx.process_id) == before


# ---------------------------------------------------------------------------
# Estado e origem (T070, T071, T073)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_after_submission_new_submission_and_mtr_are_refused(
    client, ctx
):
    await _submitted(client, ctx)

    again = _send(client, ctx, disposal_payload(ctx.codes[LAB_A]))
    mtr = _mtr(client, ctx)

    for response in (again, mtr):
        assert response.status_code == HTTPStatus.CONFLICT
        assert _code(response) == 'invalid_transition'


@pytest.mark.asyncio
async def test_archived_process_refuses_the_submission(client, session, ctx):
    # O arquivamento tem testes próprios; o status é gravado direto.
    ctx.process.status = 'ARCHIVED'
    await session.commit()
    authenticate(client, ctx.lab_users[LAB_A])

    response = _send(client, ctx, disposal_payload(ctx.codes[LAB_A]))

    assert response.status_code == HTTPStatus.CONFLICT
    assert _code(response) == 'invalid_transition'


@pytest.mark.asyncio
async def test_writes_without_trusted_origin_are_refused(client, session, ctx):
    authenticate(client, ctx.lab_users[LAB_A])
    before = await bench_snapshot(session, ctx.process_id)

    sent = client.post(_base(ctx), json=disposal_payload(ctx.codes[LAB_A]))
    mtr = client.put(
        f'{_base(ctx)}/mtr',
        files={'file': ('mtr.pdf', PDF, 'application/pdf')},
    )

    for response in (sent, mtr):
        assert response.status_code == HTTPStatus.FORBIDDEN
        assert _code(response) == 'invalid_origin'
    assert await bench_snapshot(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_waived_laboratory_closes_with_empty_inventory(client, session):
    # Nenhum frasco recebido: a gestão dispensa o laboratório B antes.
    template = await collection_template(
        session, await catalog_manager(session)
    )
    ctx = await linked_process(session, template.id, complete_definition=True)
    authenticate(client, ctx.group_manager)
    waived = client.post(
        f'/processes/{ctx.process_id}/phases/{PHASE_3_KEY}/laboratory-waivers',
        json={'laboratory_id': str(ctx.labs[LAB_B].id), 'reason': 'Parou.'},
        headers=ORIGIN,
    )
    assert waived.status_code == HTTPStatus.CREATED, waived.text
    authenticate(client, ctx.lab_users[LAB_B])

    inventory = client.get(
        f'/processes/{ctx.process_id}/sample-disposal/inventory'
    )
    sent = client.post(
        f'/processes/{ctx.process_id}/sample-disposal',
        json=disposal_payload([]),
        headers=ORIGIN,
    )

    assert inventory.status_code == HTTPStatus.OK, inventory.text
    assert inventory.json()['vials'] == []
    assert sent.status_code == HTTPStatus.CREATED, sent.text
    assert sent.json()['items'] == []
    assert (await run_of(session, ctx, 'sample_disposal', LAB_B)).status == (
        'COMPLETED'
    )


@pytest.mark.asyncio
async def test_reopened_run_takes_a_new_disposal(client, ctx):
    first = await _submitted(client, ctx)
    authenticate(client, ctx.group_manager)
    reopened = client.post(
        f'/processes/{ctx.process_id}/activities/sample_disposal/'
        f'laboratories/{ctx.labs[LAB_A].id}/reopen',
        json={'reason': 'Quantidade consumida informada errada.'},
        headers=ORIGIN,
    )
    assert reopened.status_code == HTTPStatus.CREATED, reopened.text
    latest = f'{_base(ctx)}/{ctx.labs[LAB_A].id}'
    assert client.get(latest).json()['id'] == first['id']

    second = await _submitted(client, ctx)

    assert second['run_number'] == SECOND_RUN
    authenticate(client, ctx.group_manager)
    assert client.get(latest).json()['id'] == second['id']


# ---------------------------------------------------------------------------
# Leitura por cargo e isolamento (T072)
# ---------------------------------------------------------------------------


async def _reader(session, ctx, who, admin):
    if who == 'admin':
        return admin
    if who == 'bracvam':
        return ctx.bracvam
    if who == 'group_manager':
        return ctx.group_manager
    if who == 'sample_selection_group':
        return ctx.selector
    if who == 'proponent':
        return ctx.creator
    return await _with_cargo(session, ctx, who)


@pytest.mark.parametrize(
    'who',
    [
        'admin',
        'bracvam',
        'group_manager',
        'study_manager',
        'sample_selection_group',
    ],
)
@pytest.mark.asyncio
async def test_readers_see_the_disposal_of_lab_a(  # noqa: PLR0913, PLR0917
    client, session, ctx, ai_eval_admin, who
):
    authenticate(client, ctx.lab_users[LAB_A])
    assert _mtr(client, ctx).status_code == HTTPStatus.OK
    await _submitted(client, ctx)
    authenticate(client, await _reader(session, ctx, who, ai_eval_admin))
    lab_a = ctx.labs[LAB_A].id

    listed = client.get(_base(ctx))
    detail = client.get(f'{_base(ctx)}/{lab_a}')
    mtr = client.get(f'{_base(ctx)}/{lab_a}/mtr')

    for response in (listed, detail, mtr):
        assert response.status_code == HTTPStatus.OK, response.text
    for response in (listed, detail):
        assert_confidential(ctx, response)
    assert [d['laboratory']['id'] for d in listed.json()['data']] == [
        str(lab_a)
    ]
    assert listed.json()['data'][0]['item_count'] == len(ctx.codes[LAB_A])


@pytest.mark.parametrize('who', ['statistician', 'proponent'])
@pytest.mark.asyncio
async def test_roles_without_view_get_404(client, session, ctx, who):
    await _submitted(client, ctx)
    authenticate(client, await _reader(session, ctx, who, None))
    lab_a = ctx.labs[LAB_A].id

    for url in (
        _base(ctx),
        f'{_base(ctx)}/{lab_a}',
        f'{_base(ctx)}/{lab_a}/mtr',
    ):
        response = client.get(url)
        assert response.status_code == HTTPStatus.NOT_FOUND, url
        assert _code(response) == 'not_found'


@pytest.mark.parametrize('suffix', ['', '/mtr'])
@pytest.mark.asyncio
async def test_404_of_other_lab_equals_lab_without_disposal(
    client, session, ctx, suffix
):
    authenticate(client, ctx.lab_users[LAB_A])
    assert _mtr(client, ctx).status_code == HTTPStatus.OK
    await _submitted(client, ctx)
    authenticate(client, ctx.lab_users[LAB_B])
    from_lab_b = client.get(f'{_base(ctx)}/{ctx.labs[LAB_A].id}{suffix}')
    authenticate(client, ctx.group_manager)
    without = client.get(f'{_base(ctx)}/{ctx.labs[LAB_B].id}{suffix}')

    assert from_lab_b.status_code == HTTPStatus.NOT_FOUND
    assert without.status_code == HTTPStatus.NOT_FOUND
    assert from_lab_b.json() == without.json()
    assert from_lab_b.json()['detail']['message'] == LABORATORY_RUN_NOT_FOUND


# ---------------------------------------------------------------------------
# Ordenação e paginação (T074)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_is_ordered_by_laboratory_name_and_paginates(
    client, session
):
    ctx = await disposal_process(session, lab_count=3)
    for index in range(3):
        await _submitted(client, ctx, index)
    authenticate(client, ctx.group_manager)

    listed = client.get(_base(ctx)).json()
    first = client.get(_base(ctx), params={'per_page': 1}).json()
    second = client.get(
        _base(ctx), params={'per_page': 1, 'page': SECOND_RUN}
    ).json()

    names = [d['laboratory']['name'] for d in listed['data']]
    assert names == sorted(lab.name for lab in ctx.labs)
    assert listed['sort'] == {'by': 'laboratory', 'order': 'asc'}
    assert [d['id'] for d in first['data']] == [listed['data'][0]['id']]
    assert first['pagination']['total_items'] == len(ctx.labs)
    assert [d['id'] for d in second['data']] == [listed['data'][1]['id']]
