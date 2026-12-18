"""Modelos de alertas e preferências de notificação."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    column,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from pivma.infra.db.base import AuditMixin, status_check, table_registry

# ---------------------------------------------------------------------------
# Spec 058 — Preferências de notificação
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class NotificationPreference(AuditMixin):
    """Escolha de uma pessoa para uma categoria de aviso.

    A linha ativa é a escolha; sem linha, a categoria está ligada. As
    excluídas são o histórico.
    """

    __tablename__ = 'notification_preferences'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    category: Mapped[str] = mapped_column(String(16))
    enabled: Mapped[bool] = mapped_column(Boolean)

    __table_args__ = (
        CheckConstraint(
            "category IN ('tasks', 'progress', 'bench')",
            name='ck_notification_preferences_category',
        ),
        Index(
            'uq_notification_preferences_active',
            'user_id',
            'category',
            unique=True,
            postgresql_where=column('deleted_at').is_(None),
        ),
    )


# ---------------------------------------------------------------------------
# Spec 036 — Base de notificações
# ---------------------------------------------------------------------------


@table_registry.mapped_as_dataclass
class Notification(AuditMixin):
    """Um envio de mensagem: registro do pedido e item da fila.

    Gravado na mesma transação da operação de negócio que o pede (FR-002) e
    processado por `pivma.infra.notifications.worker`. O conteúdo fica cifrado
    em `payload_encrypted` e é apagado quando o envio chega a um estado final
    (`sent`, `failed`, `cancelled`), FR-009.
    """

    __tablename__ = 'notifications'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    kind: Mapped[str] = mapped_column(String(64))
    channel: Mapped[str] = mapped_column(String(16))
    recipient: Mapped[str] = mapped_column(String(320))
    next_attempt_at: Mapped[datetime] = mapped_column()
    payload_encrypted: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None
    )
    # Ordem dos pedidos do mesmo objeto, calculada na aplicação: em uma
    # transação longa `created_at` (now() do banco) seria igual para todos.
    requested_at: Mapped[datetime] = mapped_column(
        default_factory=datetime.utcnow
    )
    subject_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    subject_id: Mapped[UUID | None] = mapped_column(
        nullable=True, default=None
    )
    process_instance_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('process_instances.id'), nullable=True, default=None
    )
    status: Mapped[str] = mapped_column(String(16), default='PENDING')
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    sent_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    error_code: Mapped[str | None] = mapped_column(
        String(32), nullable=True, default=None
    )
    error_detail: Mapped[str | None] = mapped_column(
        String(500), nullable=True, default=None
    )

    __table_args__ = (
        status_check(
            'notifications', 'PENDING', 'SENT', 'FAILED', 'CANCELLED'
        ),
        Index(
            'ix_notifications_pending_due',
            'next_attempt_at',
            postgresql_where=(
                (column('status') == 'PENDING')
                & column('deleted_at').is_(None)
            ),
        ),
        Index('ix_notifications_subject', 'subject_type', 'subject_id'),
    )


@table_registry.mapped_as_dataclass
class Alert(AuditMixin):
    """Aviso de um acontecimento para um usuário, dentro da plataforma.

    Separado da fila de e-mail (`Notification`): guarda o dono, o destino
    para o front montar a rota e se o dono já leu (Spec 047). Gravado na
    mesma transação da operação de negócio (FR-003).
    """

    __tablename__ = 'alerts'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    kind: Mapped[str] = mapped_column(String(64))
    target_type: Mapped[str] = mapped_column(String(32))
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    target_id: Mapped[UUID | None] = mapped_column(nullable=True, default=None)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default_factory=dict)
    read_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )

    __table_args__ = (
        CheckConstraint(
            "(target_type = 'process') = (target_id IS NULL)",
            name='ck_alerts_target_id_by_type',
        ),
        Index(
            'ix_alerts_user_created',
            'user_id',
            column('created_at').desc(),
        ),
        Index(
            'ix_alerts_user_unread',
            'user_id',
            postgresql_where=column('read_at').is_(None),
        ),
    )
