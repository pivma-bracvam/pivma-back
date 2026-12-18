"""Modelos de auditoria."""

from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    column,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
    relationship,
)

from pivma.infra.db.base import AuditMixin, table_registry, utc_now

if TYPE_CHECKING:
    from pivma.infra.db.models.processes import ProcessInstance


@table_registry.mapped_as_dataclass
class AuditEvent(AuditMixin):
    __tablename__ = 'audit_events'

    id: Mapped[UUID] = mapped_column(
        init=False,
        primary_key=True,
        insert_default=uuid4,
        default_factory=uuid4,
    )
    process_instance_id: Mapped[UUID] = mapped_column(
        ForeignKey('process_instances.id')
    )
    event_type: Mapped[str] = mapped_column(String(64))
    activity_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('activity_runs.id'), nullable=True, default=None
    )
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey('users.id'), nullable=True, default=None
    )
    context_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB, nullable=True, default=None
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default_factory=utc_now,
    )

    process_instance: Mapped[ProcessInstance] = relationship(
        back_populates='audit_events', init=False
    )

    __table_args__ = (
        Index(
            'ix_audit_events_process_time',
            'process_instance_id',
            column('occurred_at').desc(),
        ),
    )
