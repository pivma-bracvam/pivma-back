"""Isolamento, sigilo e limites de cargo nos resultados (Spec 055, US1).

O laboratório A confirma o envio; o laboratório B e os cargos do processo
leem ou recebem 404 conforme a matriz de acesso (R2).
"""

from http import HTTPStatus

import pytest
import pytest_asyncio

from pivma.core.access.authorization import LABORATORY_RUN_NOT_FOUND
from tests.factories.bench_closure_factory import (
    assert_confidential,
    csv_bytes,
    results_process,
    submit,
    upload,
    valid_csv,
    valid_rows,
)
from tests.factories.collection_template_factory import authenticate
from tests.factories.participant_factory import grant_cargo
from tests.factories.sample_factory import _user  # noqa: PLC2701

LAB_A, LAB_B = 0, 1


@pytest.fixture(autouse=True)
def _attachments_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('ATTACHMENTS_DIR', str(tmp_path / 'attach'))


@pytest_asyncio.fixture
async def ctx(session):
    return await results_process(session)


@pytest_asyncio.fixture
async def submitted(client, ctx):
    """O laboratório A confirmou o envio; B não enviou nada."""
    authenticate(client, ctx.lab_users[LAB_A])
    assert upload(client, ctx.process_id, valid_csv(ctx)).status_code == (
        HTTPStatus.OK
    )
    assert submit(client, ctx.process_id).status_code == HTTPStatus.OK
    return ctx


async def _with_cargo(session, ctx, role_key):
    user = await _user(session)
    await grant_cargo(
        session, process_id=ctx.process_id, user=user, role_key=role_key
    )
    return user


async def _reader(session, ctx, who, global_users=None):
    """Usuário do cargo `who`: perfis globais vêm de `global_users` (as
    fixtures do conftest); os cargos já no contexto, dele; os demais, de uma
    designação nova."""
    if global_users and who in global_users:
        return global_users[who]
    if who == 'group_manager':
        return ctx.group_manager
    if who == 'proponent':
        return ctx.creator
    if who == 'sample_selection_group':
        return ctx.selector
    return await _with_cargo(session, ctx, who)


def _base(ctx):
    return f'/processes/{ctx.process_id}/results'


def _code(response):
    return response.json()['detail']['code']


# ---------------------------------------------------------------------------
# Isolamento entre laboratórios (T042, T043)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_lab_b_never_gets_the_draft_of_lab_a(client, ctx):
    authenticate(client, ctx.lab_users[LAB_A])
    uploaded = upload(client, ctx.process_id, valid_csv(ctx))
    assert uploaded.status_code == HTTPStatus.OK
    # Mesmo com o arquivo de A em mãos, B não lê as linhas dele.
    file_id = uploaded.json()['file_id']

    authenticate(client, ctx.lab_users[LAB_B])
    draft = client.get(f'{_base(ctx)}/draft')
    rows = client.get(f'{_base(ctx)}/draft/rows', params={'file_id': file_id})

    assert draft.status_code == HTTPStatus.NOT_FOUND
    assert _code(draft) == 'results_draft_not_found'
    assert rows.status_code == HTTPStatus.NOT_FOUND
    assert ctx.codes[LAB_A][0] not in draft.text + rows.text


@pytest.mark.asyncio
async def test_lab_b_gets_404_on_the_results_of_lab_a(client, submitted):
    ctx = submitted
    authenticate(client, ctx.lab_users[LAB_B])

    response = client.get(f'{_base(ctx)}/{ctx.labs[LAB_A].id}')

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert _code(response) == 'not_found'


@pytest.mark.asyncio
async def test_code_of_lab_b_in_the_file_of_lab_a_is_unknown(client, ctx):
    other = ctx.codes[LAB_B][0]
    rows = [*valid_rows(ctx, ctx.codes[LAB_A]), *valid_rows(ctx, [other])]
    authenticate(client, ctx.lab_users[LAB_A])

    response = upload(client, ctx.process_id, csv_bytes(ctx.header, rows))

    assert response.status_code == HTTPStatus.OK, response.text
    errors = response.json()['errors']
    assert {e['code'] for e in errors} == {'unknown_code'}
    assert all(other not in e['message'] for e in errors)
    assert_confidential(ctx, response, other_labs=[LAB_B])


@pytest.mark.parametrize('suffix', ['', '/rows', '/file'])
@pytest.mark.asyncio
async def test_404_of_other_lab_equals_lab_without_submission(
    client, session, submitted, suffix
):
    ctx = submitted
    authenticate(client, ctx.lab_users[LAB_B])
    from_lab_b = client.get(f'{_base(ctx)}/{ctx.labs[LAB_A].id}{suffix}')
    authenticate(client, await _with_cargo(session, ctx, 'statistician'))
    without_submission = client.get(
        f'{_base(ctx)}/{ctx.labs[LAB_B].id}{suffix}'
    )

    assert from_lab_b.status_code == HTTPStatus.NOT_FOUND
    assert without_submission.status_code == HTTPStatus.NOT_FOUND
    assert from_lab_b.json() == without_submission.json()
    assert from_lab_b.json()['detail']['message'] == LABORATORY_RUN_NOT_FOUND


# ---------------------------------------------------------------------------
# Leitura por cargo (T044, T045, T046)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    'who',
    ['statistician', 'group_manager', 'study_manager', 'admin', 'bracvam'],
)
@pytest.mark.asyncio
async def test_readers_see_confirmed_results_of_lab_a(  # noqa: PLR0913, PLR0917
    client, session, submitted, ai_eval_admin, who
):
    ctx = submitted
    # O perfil BraCVAM já existe: é o de quem criou o template de coleta.
    global_users = {'admin': ai_eval_admin, 'bracvam': ctx.bracvam}
    authenticate(client, await _reader(session, ctx, who, global_users))
    lab_a = ctx.labs[LAB_A].id

    listed = client.get(_base(ctx))
    detail = client.get(f'{_base(ctx)}/{lab_a}')
    rows = client.get(f'{_base(ctx)}/{lab_a}/rows')
    template = client.get(f'{_base(ctx)}/template')

    for response in (listed, detail, rows, template):
        assert response.status_code == HTTPStatus.OK, response.text
        assert_confidential(ctx, response)
    assert [s['laboratory']['id'] for s in listed.json()['data']] == [
        str(lab_a)
    ]
    assert rows.json()['pagination']['total_items'] == len(
        valid_rows(ctx, ctx.codes[LAB_A])
    )


@pytest.mark.parametrize(
    'who', ['proponent', 'sample_selection_group', 'sponsor']
)
@pytest.mark.asyncio
async def test_roles_without_view_get_404(client, session, submitted, who):
    ctx = submitted
    authenticate(client, await _reader(session, ctx, who))
    lab_a = ctx.labs[LAB_A].id

    responses = [
        client.get(_base(ctx)),
        client.get(f'{_base(ctx)}/{lab_a}'),
        client.get(f'{_base(ctx)}/{lab_a}/rows'),
        client.get(f'{_base(ctx)}/{lab_a}/file'),
        client.get(f'{_base(ctx)}/template'),
        client.get(f'{_base(ctx)}/template/file', params={'format': 'csv'}),
    ]

    for response in responses:
        assert response.status_code == HTTPStatus.NOT_FOUND, response.text
        assert _code(response) == 'not_found'


@pytest.mark.asyncio
async def test_statistician_never_reads_a_draft(client, session, ctx):
    authenticate(client, ctx.lab_users[LAB_A])
    uploaded = upload(client, ctx.process_id, valid_csv(ctx))
    assert uploaded.status_code == HTTPStatus.OK
    file_id = uploaded.json()['file_id']
    authenticate(client, await _with_cargo(session, ctx, 'statistician'))

    draft = client.get(f'{_base(ctx)}/draft')
    rows = client.get(f'{_base(ctx)}/draft/rows', params={'file_id': file_id})
    listed = client.get(_base(ctx))

    assert draft.status_code == HTTPStatus.NOT_FOUND
    assert rows.status_code == HTTPStatus.NOT_FOUND
    assert listed.status_code == HTTPStatus.OK
    assert listed.json()['data'] == []


# ---------------------------------------------------------------------------
# Escrita negada e linha do tempo (T047)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('who', ['statistician', 'group_manager'])
@pytest.mark.asyncio
async def test_viewers_cannot_upload_or_submit(client, session, ctx, who):
    authenticate(client, await _reader(session, ctx, who))

    uploaded = upload(client, ctx.process_id, valid_csv(ctx))
    submitted = submit(client, ctx.process_id)

    assert uploaded.status_code == HTTPStatus.FORBIDDEN, uploaded.text
    assert submitted.status_code == HTTPStatus.FORBIDDEN, submitted.text


def _event_types(client, ctx):
    response = client.get(
        f'/processes/{ctx.process_id}/timeline', params={'per_page': 100}
    )
    assert response.status_code == HTTPStatus.OK, response.text
    return {e['event_type'] for e in response.json()['data']}


@pytest.mark.asyncio
async def test_timeline_shows_submission_to_statistician_not_to_lab_b(
    client, session, submitted
):
    ctx = submitted
    authenticate(client, await _with_cargo(session, ctx, 'statistician'))
    statistician = _event_types(client, ctx)
    authenticate(client, ctx.lab_users[LAB_B])
    lab_b = _event_types(client, ctx)

    assert 'RESULTS_SUBMITTED' in statistician
    assert 'RESULTS_SUBMITTED' not in lab_b
