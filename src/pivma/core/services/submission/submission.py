"""Submissão da proposta: o handler do tipo `submission` (Spec 059)."""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.workflow.handlers import FormHandler
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    FormInstance,
    FormValue,
)


class SubmissionHandler(FormHandler):
    """Abre a execução da submissão com os valores da anterior.

    A primeira execução nasce vazia. A seguinte, aberta pela diligência da
    triagem ou pelo retorno da IA, copia os valores da última para o
    proponente ajustar.
    """

    async def on_open(
        self,
        session: AsyncSession,
        act: ActivityInstance,
        run: ActivityRun,
        a_data: dict[str, Any],
        actor_id: UUID | None,
    ) -> None:
        form_inst = await self.create_form(session, run, a_data, actor_id)
        if form_inst is None:
            return
        previous = await session.scalar(
            select(FormInstance)
            .join(ActivityRun, ActivityRun.id == FormInstance.activity_run_id)
            .where(
                ActivityRun.activity_instance_id == act.id,
                ActivityRun.run_number < run.run_number,
                ActivityRun.deleted_at.is_(None),
                FormInstance.deleted_at.is_(None),
            )
            .order_by(ActivityRun.run_number.desc())
            .limit(1)
        )
        if previous is None:
            return
        await session.flush()
        for value in await session.scalars(
            select(FormValue).where(
                FormValue.form_instance_id == previous.id,
                FormValue.deleted_at.is_(None),
            )
        ):
            copy = FormValue(
                form_instance_id=form_inst.id,
                form_field_id=value.form_field_id,
                text_value=value.text_value,
                numeric_value=value.numeric_value,
                boolean_value=value.boolean_value,
                date_value=value.date_value,
                json_value=value.json_value,
                file_attachment_id=value.file_attachment_id,
            )
            copy.set_creation_audit(actor_id)
            session.add(copy)
