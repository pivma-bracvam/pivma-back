"""Jornada: quem já tem conta aceita o convite pelo link (Spec 052, US2, R11).

Persona: a gestora do Grupo Gestor, que compõe a equipe. Ela convida como
Estatística o e-mail de uma pessoa que já tem conta, escrito em maiúsculas.
O cadastro não comprova a posse do e-mail, então o convite fica pendente e
segue por e-mail, como para quem não tem conta. A estatística entra, aceita
pelo link e passa a ter o cargo; a gestora a vê na lista e o convite aceito.
"""

from http import HTTPStatus
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from pivma.core.database.models import Notification
from tests.conftest import email_settings
from tests.factories.submission_factory import submission_values
from tests.integration.journeys.conftest import (
    bootstrap_fresh_deploy,
    log_in,
    log_out,
    make_bracvam,
    sign_up,
)
from tests.integration.journeys.sample_steps import designate, ok


@pytest.mark.asyncio
async def test_gestora_convida_quem_ja_tem_conta_e_a_pessoa_aceita_pelo_link(
    journey_client, session, monkeypatch, use_settings
):
    client = journey_client
    use_settings(email_settings())
    await bootstrap_fresh_deploy(session, monkeypatch)
    make_bracvam(client, 'helena')
    gestora = SimpleNamespace(**sign_up(client, 'marta'))
    estatistica = sign_up(client, 'estela')
    sign_up(client, 'proponente')
    log_in(client, 'proponente')
    process_id = ok(
        client.post(
            '/processes',
            json={'template_key': 'pre_validated_method', 'title': 'Método'},
        ),
        HTTPStatus.CREATED,
    )['id']
    ok(
        client.post(
            f'/processes/{process_id}/activities/proposal_submission/form',
            json={'values': submission_values('Ensaio RhCE')},
        )
    )
    log_out(client)
    log_in(client, 'helena')
    ok(
        client.post(
            f'/processes/{process_id}/triage/decision',
            json={'outcome': 'APPROVED', 'justification': 'Completa.'},
        )
    )

    # 1. O BraCVAM designa a gestora no Grupo Gestor.
    designate(client, process_id, gestora, 'group_manager')
    log_out(client)

    # 2. A gestora convida o e-mail da estatística, em maiúsculas. O
    #    convite fica pendente: a conta ainda não comprovou o e-mail.
    log_in(client, 'marta')
    invites = f'/processes/{process_id}/participants/invites'
    invite = ok(
        client.post(
            invites,
            json={
                'email': estatistica['email'].upper(),
                'role_key': 'statistician',
                'channel': 'email',
            },
        ),
        HTTPStatus.CREATED,
    )
    assert invite['status'] == 'pending'
    assert invite['accepted_by'] is None
    log_out(client)

    # 3. O envio fica no banco, fora da API: o link do convite vai para o
    #    e-mail convidado, sem aviso de designação.
    queued = await session.scalars(
        select(Notification.kind).where(
            Notification.process_instance_id == process_id,
            Notification.recipient == estatistica['email'].upper(),
        )
    )
    assert list(queued) == ['invite_email']

    # 4. A estatística entra, ainda sem cargo, e aceita pelo link.
    log_in(client, 'estela')
    scopes = ok(client.get('/auth/me'))['access']['scopes']
    assert process_id not in {s['process_id'] for s in scopes}
    accepted = ok(client.post(f'/invites/{invite["token"]}/accept'))
    assert accepted['role_key'] == 'statistician'
    scopes = ok(client.get('/auth/me'))['access']['scopes']
    assert {s['process_id']: s['roles'] for s in scopes} == {
        process_id: ['statistician']
    }
    log_out(client)

    # 5. A gestora vê a estatística na lista e o convite aceito.
    log_in(client, 'marta')
    participants = ok(client.get(f'/processes/{process_id}/participants'))
    assert {
        (p['user']['id'], p['role_key']) for p in participants['data']
    } >= {(estatistica['id'], 'statistician')}
    [listed] = [
        i for i in ok(client.get(invites))['data'] if i['id'] == invite['id']
    ]
    assert listed['status'] == 'accepted'
    assert listed['accepted_by'] == estatistica['id']
