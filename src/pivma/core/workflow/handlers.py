"""Handlers por `activity_type` e a porta de alertas do workflow.

O workflow não importa `core/services`: cada serviço declara o handler do
seu tipo, `core/services/__init__.py` monta o mapa e o entrega com
`register` na inicialização (Spec 059, research R2 e Clarifications).
"""

from collections.abc import Mapping
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.workflow.definition import DEFAULT_ACTIVITY_TYPE
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    FormInstance,
    FormTemplate,
    Task,
)


class ActivityHandler(Protocol):
    # Motivo do bloqueio inicial de uma atividade que só abre por evento,
    # nunca pelo grafo de dependências; `None` nas demais.
    initial_blocked_reason: str | None

    async def on_open(
        self,
        session: AsyncSession,
        act: ActivityInstance,
        run: ActivityRun,
        a_data: dict[str, Any],
        actor_id: UUID | None,
    ) -> None:
        """Cria o que a execução precisa ao abrir: formulário, artefatos."""


class WorkflowNotifier(Protocol):
    async def task_opened(
        self,
        session: AsyncSession,
        task: Task,
        actor_id: UUID | None,
        *,
        recipients_filter: Any = None,
    ) -> None:
        """Avisa quem pode agir na tarefa recém-aberta.

        `recipients_filter` vem de quem abriu a atividade e restringe os
        destinatários; o workflow não o lê.
        """


class FormHandler:
    """Abre a execução com o formulário declarado em `form_template_key`."""

    def __init__(self, initial_blocked_reason: str | None = None) -> None:
        self.initial_blocked_reason = initial_blocked_reason

    async def on_open(
        self,
        session: AsyncSession,
        act: ActivityInstance,  # noqa: ARG002
        run: ActivityRun,
        a_data: dict[str, Any],
        actor_id: UUID | None,
    ) -> None:
        await self.create_form(session, run, a_data, actor_id)

    @staticmethod
    async def create_form(
        session: AsyncSession,
        run: ActivityRun,
        a_data: dict[str, Any],
        actor_id: UUID | None,
    ) -> FormInstance | None:
        """Formulário vazio da execução, se a atividade declara um."""
        f_key = a_data.get('form_template_key')
        if not f_key:
            return None
        f_template = await session.scalar(
            select(FormTemplate).where(
                FormTemplate.key == f_key, FormTemplate.deleted_at.is_(None)
            )
        )
        if f_template is None:
            return None
        form_inst = FormInstance(
            form_template_id=f_template.id,
            activity_run_id=run.id,
            is_submitted=False,
        )
        form_inst.set_creation_audit(actor_id)
        session.add(form_inst)
        return form_inst


_handlers: dict[str, ActivityHandler] = {}
_notifier: list[WorkflowNotifier] = []


def register(
    handlers: Mapping[str, ActivityHandler], notifier: WorkflowNotifier
) -> None:
    """Entrega ao workflow os handlers e a porta de alertas."""
    _handlers.clear()
    _handlers.update(handlers)
    _notifier[:] = [notifier]


def registered_handlers() -> Mapping[str, ActivityHandler]:
    return dict(_handlers)


def handler_for(activity_type: str | None) -> ActivityHandler:
    activity_type = activity_type or DEFAULT_ACTIVITY_TYPE
    if not _handlers:
        raise RuntimeError(
            'Handlers do workflow não registrados: chame '
            'pivma.core.services.register_workflow() na inicialização.'
        )
    try:
        return _handlers[activity_type]
    except KeyError:
        raise RuntimeError(
            f'activity_type {activity_type!r} sem handler registrado.'
        ) from None


def notifier() -> WorkflowNotifier:
    if not _notifier:
        raise RuntimeError(
            'Porta de alertas do workflow não registrada: chame '
            'pivma.core.services.register_workflow() na inicialização.'
        )
    return _notifier[0]


def opened_by_event(activity_type: str | None) -> bool:
    """A atividade só abre por evento (retorno, resolução de recebimento)."""
    return handler_for(activity_type).initial_blocked_reason is not None
