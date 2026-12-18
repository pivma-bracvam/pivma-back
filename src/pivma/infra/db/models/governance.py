"""Modelos de participantes, convites e homologação da estrutura."""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    column,
    func,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from pivma.infra.db.base import (
    AuditMixin,
    status_check,
    table_registry,
    utc_now,
)

if TYPE_CHECKING:
    from pivma.infra.db.models.processes import ProcessInstance


@table_registry.mapped_as_dataclass
class Assignment(AuditMixin):
    __tablename__ = 'assignments'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    role_key: Mapped[str] = mapped_column(String(64))
    assigned_by: Mapped[UUID] = mapped_column(ForeignKey('users.id'))
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default_factory=utc_now,
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=None
    )
    laboratory_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('laboratories.id'), nullable=True, default=None
    )

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='assignments', init=False
    )

    __table_args__ = (
        Index(
            'uq_assignments_active',
            'process_instance_id',
            'user_id',
            unique=True,
            postgresql_where=(
                column('revoked_at').is_(None) & column('deleted_at').is_(None)
            ),
        ),
    )


@table_registry.mapped_as_dataclass
class ConflictInterestDeclaration(AuditMixin):
    __tablename__ = 'conflict_interest_declarations'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    assignment_id: Mapped[UUID] = mapped_column(ForeignKey('assignments.id'))
    has_conflict: Mapped[bool] = mapped_column(Boolean)
    justification: Mapped[str] = mapped_column(Text)
    declared_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default_factory=utc_now,
    )

    __table_args__ = (
        Index(
            'ix_conflict_declarations_assignment_time',
            'assignment_id',
            column('declared_at').desc(),
            column('id').desc(),
        ),
    )


@table_registry.mapped_as_dataclass
class RoleAssignmentInvite(AuditMixin):
    """Convite de designação por link (Spec 028).

    Linha única e mutável por identidade (processo + papel + e-mail) — ao
    contrário de `Assignment`, um reenvio atualiza `token_hash`/`expires_at`
    na mesma linha em vez de criar um novo ciclo; a trilha de "quem reenviou
    quando" vive em `AuditEvent`, não em linhas adicionais (research.md R2).
    `status` aceita 'PENDING', 'ACCEPTED' e 'REVOKED' (CHECK da Spec 059).
    Expirado é estado derivado (`status == 'PENDING' and expires_at < now`),
    nunca gravado.
    """

    __tablename__ = 'role_assignment_invites'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    role_key: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(320))
    token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column()
    laboratory_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('laboratories.id'), nullable=True, default=None
    )
    channel: Mapped[str] = mapped_column(String(32), default='link')
    status: Mapped[str] = mapped_column(String(16), default='PENDING')
    accepted_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    accepted_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        nullable=True, default=None
    )
    revoked_by: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )

    __table_args__ = (
        status_check(
            'role_assignment_invites', 'PENDING', 'ACCEPTED', 'REVOKED'
        ),
        Index(
            'uq_role_assignment_invites_pending',
            'process_instance_id',
            'role_key',
            'email',
            unique=True,
            postgresql_where=(
                (column('status') == 'PENDING')
                & column('deleted_at').is_(None)
            ),
        ),
        Index(
            'uq_role_assignment_invites_token_hash',
            'token_hash',
            unique=True,
        ),
    )
