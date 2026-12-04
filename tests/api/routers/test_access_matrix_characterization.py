"""Caracterização das quatro rotas por cargo (Spec 051, research R8).

No processo de teste, cada cargo chama o andamento, o `/tasks`, a linha do
tempo e o `/participants`. A resposta inteira, com ids trocados por rótulos e
datas trocadas por `<data>`, é comparada com a referência gravada antes da
matriz de acesso, a partir do código anterior à feature (SC-004, FR-014).
O arquivo de teste e a referência não mudam depois da troca: uma diferença é
regressão.

Sem a referência, o teste grava a resposta atual e falha pedindo nova
execução.
"""

import json
import re
from http import HTTPStatus
from pathlib import Path

import pytest

from tests.api.routers.test_rbac_router import authenticate
from tests.factories.access_matrix_factory import matrix_labels, matrix_process

REFERENCE = Path(__file__).parent / 'data/access_matrix_characterization.json'
ROUTES = {
    'progress': '/processes/{id}/progress',
    'tasks': '/tasks?process_id={id}&per_page=100',
    'timeline': '/processes/{id}/timeline?per_page=100',
    'participants': '/processes/{id}/participants?per_page=100',
}
UUID = re.compile(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}.*)?')


def _normalize(value, labels: dict[str, str]):
    """Troca ids e nomes variáveis por rótulos e datas por `<data>`.

    Id sem rótulo vira `id_<n>`, na ordem em que aparece na resposta. Lista
    de textos sai ordenada: no teste, tudo roda numa transação, e a ordem
    por data de criação ou por id empata ao acaso.
    """
    if isinstance(value, dict):
        return {k: _normalize(v, labels) for k, v in value.items()}
    if isinstance(value, list):
        items = [_normalize(v, labels) for v in value]
        if all(isinstance(v, str) for v in items):
            return sorted(items)
        return items
    if isinstance(value, str):
        return _normalize_text(value, labels)
    return value


def _normalize_text(value: str, labels: dict[str, str]) -> str:
    if value in labels:
        return labels[value]
    if UUID.fullmatch(value):
        unlabeled = sum(v.startswith('id_') for v in labels.values())
        labels[value] = f'id_{unlabeled + 1}'
        return labels[value]
    if DATE.fullmatch(value):
        return '<data>'
    return value


def _response(client, route: str, process_id) -> dict:
    response = client.get(ROUTES[route].format(id=process_id))
    if response.status_code != HTTPStatus.OK:
        return {'status': response.status_code}
    return response.json()


@pytest.mark.asyncio
@pytest.mark.parametrize('route', list(ROUTES))
async def test_cada_cargo_recebe_a_resposta_da_referencia(
    client, session, ai_eval_admin, bracvam_user, route
):
    ctx = await matrix_process(session, client, ai_eval_admin, bracvam_user)
    labels = await matrix_labels(session, ctx)

    actual = {}
    for label, user in ctx.viewers.items():
        authenticate(client, user)
        actual[label] = _normalize(
            _response(client, route, ctx.process_id), dict(labels)
        )
        if route == 'tasks' and 'data' in actual[label]:
            # As tarefas empatam no prazo e na criação (mesma transação).
            actual[label]['data'].sort(key=lambda task: task['id'])

    reference = json.loads(REFERENCE.read_text()) if REFERENCE.exists() else {}
    if route not in reference:
        reference[route] = actual
        REFERENCE.parent.mkdir(exist_ok=True)
        REFERENCE.write_text(
            json.dumps(reference, ensure_ascii=False, indent=2, sort_keys=True)
            + '\n'
        )
        pytest.fail(f'Referência de {route!r} gravada; rode de novo.')
    for label in ctx.viewers:
        assert actual[label] == reference[route][label], label
