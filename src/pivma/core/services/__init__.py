"""Serviços por grupo e o registro que eles entregam ao workflow.

`ACTIVITY_HANDLERS` mapeia cada `activity_type` para o seu handler, e
`NOTIFIER` cria o alerta de tarefa aberta. O workflow não importa
`core/services`: `register_workflow` entrega os dois na inicialização do
app e nos testes (Spec 059, research R2 e Clarifications).
"""

from uuid import UUID

from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.services.notifications import alerts
from pivma.core.services.submission.submission import SubmissionHandler
from pivma.core.workflow import handlers
from pivma.core.workflow.handlers import FormHandler
from pivma.infra.db.models import Task


class AlertNotifier:
    async def task_opened(  # noqa: PLR6301
        self,
        session: AsyncSession,
        task: Task,
        actor_id: UUID | None,
        *,
        recipients_filter: ColumnElement[bool] | None = None,
    ) -> None:
        await alerts.alert_task_opened(
            session, task, actor_id, wants=recipients_filter
        )


# Os tipos sem comportamento próprio na abertura usam o handler de
# formulário: criam o `FormInstance` quando a atividade declara
# `form_template_key`. A revisão do retorno (Spec 030, R9) e a resolução de
# problemas no recebimento (Spec 040) só abrem por evento.
ACTIVITY_HANDLERS: dict[str, handlers.ActivityHandler] = {
    'form': FormHandler(),
    'submission': SubmissionHandler(),
    'triage': FormHandler(),
    'return_review': FormHandler(
        initial_blocked_reason='Sem retorno pendente.'
    ),
    'role_assignment': FormHandler(),
    'structure_approval': FormHandler(),
    'sample_definition': FormHandler(),
    'sample_receipt': FormHandler(),
    'sample_receipt_resolution': FormHandler(
        initial_blocked_reason='Sem problema de recebimento pendente.'
    ),
    'sample_disposal': FormHandler(),
    'results_upload': FormHandler(),
    'adhoc_evaluation': FormHandler(),
    'technical_consolidation': FormHandler(),
    'final_deliberation': FormHandler(),
}
NOTIFIER = AlertNotifier()


def register_workflow() -> None:
    handlers.register(ACTIVITY_HANDLERS, NOTIFIER)
