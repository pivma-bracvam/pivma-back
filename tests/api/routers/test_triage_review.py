# ruff: noqa: PLR2004, PLR0914, PLR0915

from http import HTTPStatus
from uuid import uuid4

import pytest

from pivma.core.bootstrap.templates import bootstrap_all_templates
from tests.api.routers.test_rbac_router import authenticate
from tests.factories.submission_factory import submission_values
from tests.factories.user_factory import UserFactory

TRUSTED_ORIGIN = {'Origin': 'https://testserver'}


@pytest.mark.asyncio
async def test_triage_field_review_flow(client, session, bracvam_user):
    await bootstrap_all_templates(session)
    proponente = UserFactory()
    triador = bracvam_user
    session.add(proponente)
    await session.commit()

    # 1. Proponente creates and submits process
    authenticate(client, proponente)
    resp = client.post(
        '/processes',
        json={
            'template_key': 'validated_method_dossier',
            'title': 'Estudo de Triagem e Revisão',
        },
        headers=TRUSTED_ORIGIN,
    )
    process_id = resp.json()['id']

    full_payload = {
        'values': {
            **submission_values(),
            'method_title': 'Método para Triagem',
            'method_description': (
                'Conceito descrito com nomenclatura atual e detalhamento.'
            ),
        }
    }
    client.post(
        f'/processes/{process_id}/activities/proposal_submission/form',
        json=full_payload,
        headers=TRUSTED_ORIGIN,
    )

    # 2. Triador submits field reviews
    authenticate(client, triador)
    review_payload = {
        'reviews': [
            {
                'field_key': 'method_title',
                'status': 'CONFORME',
                'comments': 'Título claro e objetivo.',
            },
            {
                'field_key': 'method_description',
                'status': 'OBSERVACAO',
                'comments': 'Necessário complementar referências.',
            },
        ]
    }
    rev_resp = client.post(
        f'/processes/{process_id}/triage/reviews',
        json=review_payload,
        headers={'Origin': 'https://testserver'},
    )
    assert rev_resp.status_code == HTTPStatus.OK

    # 3. Verify reviews in form endpoint
    form_resp = client.get(
        f'/processes/{process_id}/activities/proposal_submission/form'
    )
    assert form_resp.status_code == HTTPStatus.OK
    reviews = form_resp.json()['reviews']
    assert reviews['method_title']['status'] == 'CONFORME'
    assert reviews['method_description']['status'] == 'OBSERVACAO'


def test_parecer_com_status_fora_do_conjunto_e_recusado(client, bracvam_user):
    # O conjunto fechado vem da Spec 004 (Spec 059, Clarifications).
    authenticate(client, bracvam_user)

    response = client.post(
        f'/processes/{uuid4()}/triage/reviews',
        json={'reviews': [{'field_key': 'method_title', 'status': 'OK'}]},
        headers=TRUSTED_ORIGIN,
    )

    assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    detail = response.json()['detail']
    assert detail['code'] == 'validation_error'
    assert [field['field'] for field in detail['fields']] == [
        'reviews.0.status'
    ]
