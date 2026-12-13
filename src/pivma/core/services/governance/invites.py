"""Convite de designação por link (Spec 028).

Um convite oferece um papel de processo a um e-mail de quem ainda não tem
conta. O aceite cria uma `Assignment` pelo mesmo caminho da designação
direta (Spec 006) — este módulo nunca duplica essa regra, só resolve o que é
específico do convite: token, expiração, correspondência de e-mail e o ciclo
pending/accepted/revoked de uma única linha mutável (research.md R1/R2).

O convite para o e-mail de uma conta ativa que comprovou a posse do e-mail
designa a conta na hora e nasce `accepted` (Spec 052, research R6 e R11).
Sem essa prova, que hoje nenhuma conta tem, o convite fica pendente.
"""

import hashlib
import secrets
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import LABORATORY_ROLE_KEYS
from pivma.core.errors import ConflictError, NotFoundError
from pivma.core.process_engine import (  # noqa: PLC2701
    _find_role_assignment_activity,
    _maybe_close_role_assignment_activity,
)
from pivma.core.references import audit_user_refs, laboratory_refs, user_refs
from pivma.core.schemas.common import ProcessRef
from pivma.core.schemas.governance import InviteDeliveryPublic, InvitePublic
from pivma.core.services.accounts import contact_verification
from pivma.core.services.governance.participants import (
    create_assignment,
    queue_assignment_email,
)
from pivma.infra.db.models import (
    AuditEvent,
    Laboratory,
    ProcessInstance,
    RoleAssignmentInvite,
    User,
)
from pivma.infra.notifications.channels import email_channel_available
from pivma.infra.notifications.outbox import (
    cancel_pending_notifications,
    enqueue_notification,
    latest_by_subject,
)
from pivma.infra.notifications.renderers import INVITE_EMAIL
from pivma.infra.settings import Settings

PENDING = 'pending'
ACCEPTED = 'accepted'
REVOKED = 'revoked'

EMAIL_CHANNEL = 'email'
INVITE_SUBJECT = 'role_assignment_invite'


def generate_invite_token() -> str:
    """Token bruto de uso único, devolvido só na criação/reenvio."""
    return secrets.token_urlsafe(32)


def hash_invite_token(token: str) -> str:
    """Hash determinístico persistido em `token_hash` — nunca o valor bruto."""
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def compute_expires_at(hours: int, *, now: datetime | None = None) -> datetime:
    base = now if now is not None else datetime.utcnow()
    return base + timedelta(hours=hours)


def mask_email(email: str) -> str:
    """E-mail mascarado para a pré-visualização pública do convite."""
    local, _, domain = email.partition('@')
    if not domain:
        return email
    if len(local) <= 1:
        masked_local = '*' * len(local)
    else:
        masked_local = local[0] + '*' * (len(local) - 1)
    return f'{masked_local}@{domain}'


def is_expired(
    invite: RoleAssignmentInvite, *, now: datetime | None = None
) -> bool:
    """Expirado é estado derivado — nunca gravado (data-model.md §1)."""
    current = now if now is not None else datetime.utcnow()
    return invite.status == PENDING and invite.expires_at < current


async def invite_public_kwargs(
    session: AsyncSession, invite: RoleAssignmentInvite
) -> dict:
    """Campos comuns a `InvitePublic`/`InviteCreatedResponse`.

    Compartilhado entre os dois routers que expõem convites
    (``process_participants`` e ``invites``). Para listas, prefira
    `invite_publics`, que carrega as referências em lote.
    """
    process = await session.get(ProcessInstance, invite.process_instance_id)
    laboratories = await laboratory_refs(session, [invite.laboratory_id])
    deliveries = await latest_by_subject(session, INVITE_SUBJECT, [invite.id])
    people = await user_refs(session, _audit_ids([invite]))
    return _invite_fields(invite, process, laboratories, deliveries, people)


async def invite_publics(
    session: AsyncSession,
    process: ProcessInstance,
    invites: list[RoleAssignmentInvite],
) -> list[InvitePublic]:
    """Convites de um processo com as referências carregadas em lote."""
    laboratories = await laboratory_refs(
        session, [invite.laboratory_id for invite in invites]
    )
    deliveries = await latest_by_subject(
        session, INVITE_SUBJECT, [invite.id for invite in invites]
    )
    people = await user_refs(session, _audit_ids(invites))
    return [
        InvitePublic(
            **_invite_fields(invite, process, laboratories, deliveries, people)
        )
        for invite in invites
    ]


def _audit_ids(invites) -> list[UUID | None]:
    return [
        value
        for invite in invites
        for value in (invite.created_by, invite.accepted_by, invite.revoked_by)
    ]


def _delivery(notification) -> InviteDeliveryPublic | None:
    """Situação do envio mais recente do convite (Spec 036, FR-017)."""
    if notification is None:
        return None
    return InviteDeliveryPublic(
        status=notification.status,
        attempts=notification.attempts,
        last_attempt_at=notification.last_attempt_at,
        sent_at=notification.sent_at,
        error_code=notification.error_code,
    )


def _invite_fields(  # noqa: PLR0913, PLR0917
    invite, process, laboratories, deliveries, people
) -> dict:
    return {
        'id': invite.id,
        'process': ProcessRef(
            id=process.id, code=process.code, title=process.title
        ),
        'role_key': invite.role_key,
        'laboratory': laboratories.get(invite.laboratory_id),
        'email': invite.email,
        'channel': invite.channel,
        'status': invite.status,
        'expired': is_expired(invite),
        'expires_at': invite.expires_at,
        'created_by': invite.created_by,
        'created_at': invite.created_at,
        'accepted_at': invite.accepted_at,
        'accepted_by': invite.accepted_by,
        'revoked_at': invite.revoked_at,
        'revoked_by': invite.revoked_by,
        'delivery': _delivery(deliveries.get(invite.id)),
        **audit_user_refs(
            people,
            created_by=invite.created_by,
            accepted_by=invite.accepted_by,
            revoked_by=invite.revoked_by,
        ),
    }


def _require_email_channel(settings: Settings) -> None:
    """FR-019: convite por e-mail exige canal e modelo de link."""
    if not (
        email_channel_available(settings) and settings.INVITE_URL_TEMPLATE
    ):
        raise ConflictError(
            'O envio de convites por e-mail não está configurado.',
            code='channel_unavailable',
        )


async def _queue_invite_email(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    settings: Settings,
    invite: RoleAssignmentInvite,
    process: ProcessInstance,
    token: str,
    actor_id: UUID,
) -> None:
    """Registra o envio do link (Spec 036, FR-012/FR-013). Não comita.

    O link com o token bruto só existe cifrado no envio (FR-009); o
    convite continua guardando apenas o hash.
    """
    laboratory = (
        await session.get(Laboratory, invite.laboratory_id)
        if invite.laboratory_id
        else None
    )
    await enqueue_notification(
        session,
        settings,
        kind=INVITE_EMAIL,
        channel=EMAIL_CHANNEL,
        recipient=invite.email,
        payload={
            'invite_url': settings.INVITE_URL_TEMPLATE.replace(
                '{token}', token
            ),
            'process_code': process.code,
            'process_title': process.title,
            'role_key': invite.role_key,
            'laboratory_name': laboratory.name if laboratory else None,
            'expires_at': invite.expires_at.isoformat(),
        },
        actor_id=actor_id,
        subject=(INVITE_SUBJECT, invite.id),
        process_instance_id=invite.process_instance_id,
        expires_at=invite.expires_at,
    )


async def create_invite(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    *,
    email: str,
    role_key: str,
    laboratory_id: UUID | None,
    channel: str,
    actor_id: UUID,
    expiration_hours: int,
    settings: Settings,
) -> tuple[RoleAssignmentInvite, str]:
    """Cria um convite (FR-002 a FR-007). Não comita.

    Retorna o convite e o token bruto — quem chama devolve o token só nesta
    resposta (e na de reenvio); ele nunca é lido de volta do banco. Com o
    canal `email`, registra também o envio do link (Spec 036).

    Se o e-mail é de uma conta ativa com posse do e-mail comprovada
    (`contact_verification`), a conta é designada pelo caminho da
    designação direta e o convite nasce `accepted`, com o e-mail da
    designação no lugar do link (Spec 052, research R6). Os erros da
    designação saem antes de qualquer linha do convite.
    """
    if channel == EMAIL_CHANNEL:
        _require_email_channel(settings)
    if role_key in LABORATORY_ROLE_KEYS:
        laboratory = await session.get(Laboratory, laboratory_id)
        if laboratory is None:
            raise NotFoundError('Laboratório não encontrado.')
        if laboratory.deleted_at is not None:
            raise ConflictError('Laboratório inativo.', code='inactive_entity')

    account = await session.scalar(
        select(User).where(
            func.lower(User.email) == email.lower(), User.deleted_at.is_(None)
        )
    )
    if account is not None and not (
        contact_verification.email_ownership_verified(account)
    ):
        account = None
    assignment = None
    if account is not None:
        assignment = await create_assignment(
            session,
            process,
            user_id=account.id,
            role_key=role_key,
            laboratory_id=laboratory_id,
            actor_id=actor_id,
            source='invite',
        )

    token = generate_invite_token()
    invite = RoleAssignmentInvite(
        process_instance_id=process.id,
        role_key=role_key,
        email=email,
        token_hash=hash_invite_token(token),
        expires_at=compute_expires_at(expiration_hours),
        laboratory_id=laboratory_id,
        channel=channel,
        status=PENDING if account is None else ACCEPTED,
    )
    if account is not None:
        invite.accepted_at = datetime.utcnow()
        invite.accepted_by = account.id
    invite.set_creation_audit(actor_id)
    session.add(invite)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ConflictError(
            'Já existe um convite pendente para este processo, '
            'papel e e-mail.',
            code='duplicate',
        ) from None

    session.add(
        AuditEvent(
            process_instance_id=process.id,
            user_id=actor_id,
            event_type='INVITE_CREATED',
            context_data={
                'invite_id': str(invite.id),
                'role_key': role_key,
                'email': email,
                'channel': channel,
            },
        )
    )
    if assignment is not None:
        session.add(
            AuditEvent(
                process_instance_id=process.id,
                user_id=actor_id,
                event_type='INVITE_ACCEPTED',
                context_data={
                    'invite_id': str(invite.id),
                    'role_key': role_key,
                    'assignment_id': str(assignment.id),
                    'existing_account': True,
                },
            )
        )
        await queue_assignment_email(
            session, settings, assignment, process, actor_id
        )
    elif channel == EMAIL_CHANNEL:
        await _queue_invite_email(
            session, settings, invite, process, token, actor_id
        )
    return invite, token


async def _role_assignment_activity_is_completed(
    session: AsyncSession, invite: RoleAssignmentInvite
) -> bool:
    """FR-012/FR-013: reenvio e revogação só valem antes do encerramento.

    Um convite pode continuar `pending` mesmo depois que a etapa já fechou
    por outra via — ex. alguém foi designado diretamente antes de este
    convite existir (papel sem titularidade única, FR-019, aceita convite
    "tardio" mesmo já preenchido). `status == 'pending'` sozinho não basta.
    """
    process = await session.get(ProcessInstance, invite.process_instance_id)
    if process is None:
        return False
    act = await _find_role_assignment_activity(
        session, process, invite.role_key
    )
    return act is not None and act.status == 'COMPLETED'


async def resend_invite(
    session: AsyncSession,
    invite: RoleAssignmentInvite,
    *,
    actor_id: UUID,
    expiration_hours: int,
    settings: Settings,
) -> tuple[RoleAssignmentInvite, str]:
    """Renova token/prazo na mesma linha (FR-012, research.md R2).

    Com o canal `email`, cancela o envio anterior ainda pendente e registra
    um novo com o novo link (Spec 036, FR-013).
    """
    if invite.channel == EMAIL_CHANNEL:
        _require_email_channel(settings)
    if invite.status != PENDING:
        raise ConflictError(
            'Convite não está mais pendente.', code='invite_not_pending'
        )
    if await _role_assignment_activity_is_completed(session, invite):
        raise ConflictError(
            'A etapa de atribuição de cargo deste convite já se encerrou.',
            code='conflict',
        )

    previous_expires_at = invite.expires_at
    token = generate_invite_token()
    invite.token_hash = hash_invite_token(token)
    invite.expires_at = compute_expires_at(expiration_hours)
    invite.set_update_audit(actor_id)

    session.add(
        AuditEvent(
            process_instance_id=invite.process_instance_id,
            user_id=actor_id,
            event_type='INVITE_RESENT',
            context_data={
                'invite_id': str(invite.id),
                'previous_expires_at': previous_expires_at.isoformat(),
                'new_expires_at': invite.expires_at.isoformat(),
            },
        )
    )
    if invite.channel == EMAIL_CHANNEL:
        await cancel_pending_notifications(
            session,
            subject=(INVITE_SUBJECT, invite.id),
            reason='cancelled_resent',
            actor_id=actor_id,
        )
        process = await session.get(
            ProcessInstance, invite.process_instance_id
        )
        await _queue_invite_email(
            session, settings, invite, process, token, actor_id
        )
    return invite, token


async def revoke_invite(
    session: AsyncSession, invite: RoleAssignmentInvite, *, actor_id: UUID
) -> RoleAssignmentInvite:
    """Marca o convite como revogado (FR-013)."""
    if invite.status != PENDING:
        raise ConflictError(
            'Convite não está mais pendente.', code='invite_not_pending'
        )
    if await _role_assignment_activity_is_completed(session, invite):
        raise ConflictError(
            'A etapa de atribuição de cargo deste convite já se encerrou.',
            code='conflict',
        )

    invite.status = REVOKED
    invite.revoked_at = datetime.utcnow()
    invite.revoked_by = actor_id
    invite.set_update_audit(actor_id)

    session.add(
        AuditEvent(
            process_instance_id=invite.process_instance_id,
            user_id=actor_id,
            event_type='INVITE_REVOKED',
            context_data={
                'invite_id': str(invite.id),
                'role_key': invite.role_key,
            },
        )
    )
    await cancel_pending_notifications(
        session,
        subject=(INVITE_SUBJECT, invite.id),
        reason='cancelled_revoked',
        actor_id=actor_id,
    )
    return invite


async def get_invite_by_token(
    session: AsyncSession, token: str
) -> RoleAssignmentInvite | None:
    return await session.scalar(
        select(RoleAssignmentInvite).where(
            RoleAssignmentInvite.token_hash == hash_invite_token(token),
            RoleAssignmentInvite.deleted_at.is_(None),
        )
    )


async def accept_invite(
    session: AsyncSession, invite: RoleAssignmentInvite, current_user: User
) -> tuple[RoleAssignmentInvite, UUID]:
    """Aceita o convite (FR-008/FR-009/FR-010/FR-011). Não comita.

    Retorna o convite atualizado e o id da `Assignment` criada. Levanta
    ``ConflictError`` para estado inválido — a checagem de e-mail (FR-010)
    é responsabilidade do chamador (router), que já sabe traduzir isso para
    403 em vez de 409.
    """
    if invite.status != PENDING:
        raise ConflictError(
            'Convite não está mais pendente.', code='invite_not_pending'
        )
    if is_expired(invite):
        raise ConflictError('Convite expirado.', code='invite_expired')

    process = await session.get(ProcessInstance, invite.process_instance_id)
    if process is None:
        raise NotFoundError('Convite não encontrado.')

    try:
        assignment = await create_assignment(
            session,
            process,
            user_id=current_user.id,
            role_key=invite.role_key,
            laboratory_id=invite.laboratory_id,
            actor_id=current_user.id,
            source='invite',
        )
    except NotFoundError as error:
        # Quem aceita não vê qual registro do convite deixou de existir.
        raise NotFoundError('Convite não encontrado.') from error

    invite.status = ACCEPTED
    invite.accepted_at = datetime.utcnow()
    invite.accepted_by = current_user.id
    invite.set_update_audit(current_user.id)

    session.add(
        AuditEvent(
            process_instance_id=invite.process_instance_id,
            user_id=current_user.id,
            event_type='INVITE_ACCEPTED',
            context_data={
                'invite_id': str(invite.id),
                'role_key': invite.role_key,
                'assignment_id': str(assignment.id),
            },
        )
    )
    await cancel_pending_notifications(
        session,
        subject=(INVITE_SUBJECT, invite.id),
        reason='cancelled_accepted',
        actor_id=current_user.id,
    )
    # `create_assignment` já chama `_maybe_close_role_assignment_activity`,
    # mas naquele momento este convite ainda estava `pending` (FR-017) — se
    # ele era o último pendente do papel, é preciso reavaliar agora que
    # acabou de virar `accepted`.
    await _maybe_close_role_assignment_activity(
        session, process, invite.role_key, current_user.id
    )
    return invite, assignment.id
