"""Template de coleta do processo.

Escolhido na criação (Spec 041, US4) ou vinculado e trocado antes da Etapa 3
pela rota `PUT /processes/{id}/collection-template` (Spec 055, US2).
"""

from http import HTTPStatus
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from pivma import app
from pivma.bootstrap_process_templates import bootstrap_all_templates
from pivma.core.database.models import AuditEvent, ProcessInstance
from tests.factories.collection_template_factory import (
    ORIGIN,
    authenticate,
    catalog_manager,
    collection_template,
    linked_process,
)
from tests.factories.sample_receipt_factory import receipt_process


@pytest_asyncio.fixture
async def templates(session):
    await bootstrap_all_templates(session)


@pytest_asyncio.fixture
async def manager(session, templates):
    return await catalog_manager(session)


@pytest_asyncio.fixture
async def template(session, manager):
    return await collection_template(session, manager)


def _create(client, **fields):
    return client.post(
        '/processes',
        json={
            'template_key': 'pre_validated_method',
            'title': 'Validação de citotoxicidade',
            **fields,
        },
        headers=ORIGIN,
    )


async def _process_count(session):
    return await session.scalar(
        select(func.count()).select_from(ProcessInstance)
    )


def _created_event(client, process_id):
    events = client.get(f'/processes/{process_id}/timeline').json()['data']
    return next(e for e in events if e['event_type'] == 'PROCESS_CREATED')


@pytest.mark.asyncio
async def test_manager_creates_process_with_template(
    client, manager, template
):
    """US4, cenário 1."""
    authenticate(client, manager)

    response = _create(client, collection_template_id=str(template.id))

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert response.json()['collection_template_id'] == str(template.id)


@pytest.mark.asyncio
async def test_read_and_list_show_the_link(client, manager, template):
    """FR-023."""
    authenticate(client, manager)
    linked = _create(client, collection_template_id=str(template.id)).json()
    unlinked = _create(client).json()

    read_linked = client.get(f'/processes/{linked["id"]}').json()
    read_unlinked = client.get(f'/processes/{unlinked["id"]}').json()
    listed = {
        item['id']: item['collection_template_id']
        for item in client.get('/processes').json()['data']
    }

    assert read_linked['collection_template_id'] == str(template.id)
    assert read_unlinked['collection_template_id'] is None
    assert listed == {
        linked['id']: str(template.id),
        unlinked['id']: None,
    }


@pytest.mark.asyncio
async def test_user_creates_process_without_template(client, user, templates):
    """US4, cenário 2."""
    authenticate(client, user)

    response = _create(client)

    assert response.status_code == HTTPStatus.CREATED, response.text
    assert response.json()['collection_template_id'] is None


@pytest.mark.asyncio
async def test_unknown_template_is_not_found(client, session, manager):
    """US4, cenário 3."""
    authenticate(client, manager)
    before = await _process_count(session)

    response = _create(client, collection_template_id=str(uuid4()))

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json()['detail']['code'] == 'not_found'
    assert await _process_count(session) == before


@pytest.mark.asyncio
async def test_user_without_permission_cannot_link_template(
    client, session, user, template
):
    """US4, cenário 4."""
    authenticate(client, user)
    before = await _process_count(session)

    response = _create(client, collection_template_id=str(template.id))

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()['detail']['code'] == 'forbidden'
    assert await _process_count(session) == before


@pytest.mark.asyncio
async def test_permission_is_checked_before_template_existence(
    client, user, templates
):
    """Research R10: o 403 não revela quais templates existem."""
    authenticate(client, user)

    response = _create(client, collection_template_id=str(uuid4()))

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()['detail']['code'] == 'forbidden'


@pytest.mark.asyncio
async def test_process_created_event_carries_the_link(
    client, manager, template
):
    """FR-024."""
    authenticate(client, manager)
    linked = _create(client, collection_template_id=str(template.id)).json()
    unlinked = _create(client).json()

    linked_event = _created_event(client, linked['id'])
    unlinked_event = _created_event(client, unlinked['id'])

    assert linked_event['context_data']['collection_template_id'] == str(
        template.id
    )
    assert 'collection_template_id' not in unlinked_event['context_data']


@pytest.mark.asyncio
async def test_locked_template_is_still_accepted_on_new_process(
    client, session, manager, template
):
    """US3, cenário 6."""
    await linked_process(session, template.id, complete_definition=True)
    authenticate(client, manager)

    response = _create(client, collection_template_id=str(template.id))

    assert response.status_code == HTTPStatus.CREATED, response.text


def test_only_creation_and_link_route_accept_the_link():
    """Spec 041, FR-025, revisto pela Spec 055 (US2): além da criação, só a
    rota de vínculo altera o template do processo."""
    spec = app.openapi()
    schemas = spec['components']['schemas']
    accepting = set()
    for path, operations in spec['paths'].items():
        if not path.startswith('/processes'):
            continue
        for method, operation in operations.items():
            content = operation.get('requestBody', {}).get('content', {})
            for media in content.values():
                ref = media['schema'].get('$ref', '')
                properties = schemas.get(ref.rsplit('/', 1)[-1], {}).get(
                    'properties', {}
                )
                if 'collection_template_id' in properties:
                    accepting.add((method, path))

    assert accepting == {
        ('post', '/processes'),
        ('put', '/processes/{id}/collection-template'),
    }


# ---------------------------------------------------------------------------
# Vínculo e troca antes da Etapa 3 (Spec 055, US2)
# ---------------------------------------------------------------------------

LINKED = 'COLLECTION_TEMPLATE_LINKED'


def _link(client, process_id, template_id, headers=ORIGIN):
    return client.put(
        f'/processes/{process_id}/collection-template',
        json={'collection_template_id': str(template_id)},
        headers=headers,
    )


async def _link_state(session, process_id):
    """Vínculo gravado e eventos de vínculo do processo, lidos no banco."""
    process = await session.scalar(
        select(ProcessInstance)
        .where(ProcessInstance.id == process_id)
        .execution_options(populate_existing=True)
    )
    events = await session.scalar(
        select(func.count()).where(
            AuditEvent.process_instance_id == process_id,
            AuditEvent.event_type == LINKED,
        )
    )
    return process.collection_template_id, events


@pytest_asyncio.fixture
async def open_process(session):
    """Processo sem template, com as amostras em definição (sem Etapa 3)."""
    return await receipt_process(session, freeze=False)


@pytest.mark.asyncio
async def test_link_without_previous_template_records_the_event(
    client, session, manager, template, open_process
):
    """US2, cenário 1."""
    authenticate(client, manager)

    response = _link(client, open_process.process_id, template.id)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json() == {
        'process_id': str(open_process.process_id),
        'collection_template': {'id': str(template.id), 'name': template.name},
        'previous_collection_template': None,
    }
    event = await session.scalar(
        select(AuditEvent).where(
            AuditEvent.process_instance_id == open_process.process_id,
            AuditEvent.event_type == LINKED,
        )
    )
    assert event.activity_run_id is None
    assert event.context_data == {
        'previous_collection_template_id': None,
        'collection_template_id': str(template.id),
    }


@pytest.mark.asyncio
async def test_switching_template_returns_the_previous_one(
    client, session, manager, template, open_process
):
    """US2, cenário 2."""
    other = await collection_template(session, manager)
    authenticate(client, manager)
    _link(client, open_process.process_id, template.id)

    response = _link(client, open_process.process_id, other.id)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()['previous_collection_template'] == {
        'id': str(template.id),
        'name': template.name,
    }
    detail = client.get(f'/processes/{open_process.process_id}').json()
    assert detail['collection_template_id'] == str(other.id)


@pytest.mark.asyncio
async def test_linking_the_same_template_records_nothing(
    client, session, manager, template, open_process
):
    """Contrato: o mesmo template já vinculado responde 200 sem evento."""
    authenticate(client, manager)
    _link(client, open_process.process_id, template.id)
    before = await _link_state(session, open_process.process_id)

    response = _link(client, open_process.process_id, template.id)

    assert response.status_code == HTTPStatus.OK, response.text
    assert response.json()['previous_collection_template']['id'] == str(
        template.id
    )
    assert await _link_state(session, open_process.process_id) == before


@pytest.mark.asyncio
@pytest.mark.parametrize('actor', ['group_manager', 'creator'])
async def test_process_roles_without_permission_cannot_link(
    client, session, template, open_process, actor
):
    """US2, cenário 4: Grupo Gestor e proponente recebem 403."""
    before = await _link_state(session, open_process.process_id)
    authenticate(client, getattr(open_process, actor))

    response = _link(client, open_process.process_id, template.id)

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()['detail']['code'] == 'forbidden'
    assert await _link_state(session, open_process.process_id) == before


@pytest.mark.asyncio
async def test_unknown_template_is_not_found_on_link(
    client, manager, open_process
):
    authenticate(client, manager)

    response = _link(client, open_process.process_id, uuid4())

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json()['detail']['code'] == 'not_found'


@pytest.mark.asyncio
async def test_unknown_process_is_not_found_on_link(client, manager, template):
    authenticate(client, manager)

    response = _link(client, uuid4(), template.id)

    assert response.status_code == HTTPStatus.NOT_FOUND
    assert response.json()['detail']['code'] == 'not_found'


@pytest.mark.asyncio
async def test_link_after_stage_3_started_is_refused(
    client, session, manager, template
):
    """US2, cenário 3: o recebimento aberto é a Etapa 3 começada."""
    ctx = await receipt_process(session, freeze=True)
    before = await _link_state(session, ctx.process_id)
    authenticate(client, manager)

    response = _link(client, ctx.process_id, template.id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'stage_3_started'
    assert await _link_state(session, ctx.process_id) == before


@pytest.mark.asyncio
async def test_link_on_archived_process_is_refused(
    client, session, manager, template, open_process
):
    # O arquivamento tem testes próprios; aqui o status é gravado direto.
    open_process.process.status = 'ARCHIVED'
    await session.commit()
    authenticate(client, manager)

    response = _link(client, open_process.process_id, template.id)

    assert response.status_code == HTTPStatus.CONFLICT
    assert response.json()['detail']['code'] == 'invalid_transition'
    assert await _link_state(session, open_process.process_id) == (None, 0)


@pytest.mark.asyncio
async def test_link_without_trusted_origin_is_refused(
    client, session, manager, template, open_process
):
    authenticate(client, manager)

    response = _link(client, open_process.process_id, template.id, {})

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()['detail']['code'] == 'invalid_origin'
    assert await _link_state(session, open_process.process_id) == (None, 0)
