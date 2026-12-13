"""Submissão da proposta: o handler do tipo `submission` (Spec 059)."""

from types import MappingProxyType
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.authorization import require_activity_access
from pivma.core.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
    form_field_errors,
)
from pivma.core.services.processes.forms import (
    clear_form_value,
    draft_validation_error,
    draft_value_errors,
    form_value_to_python,
    get_current_form_instance,
    set_value_on_field,
)
from pivma.core.workflow.handlers import FormHandler, SubmittedForm
from pivma.core.workflow.states import STATUS_OPEN
from pivma.infra.db.models import (
    ActivityInstance,
    ActivityRun,
    Artifact,
    AuditEvent,
    EvaluationAssignment,
    EvaluationRun,
    FormField,
    FormInstance,
    FormTemplate,
    FormValue,
    ProcessInstance,
    ProcessTemplateVersion,
)

# Título de tarefa da triagem preservado do antigo caminho bespoke
# (`_unblock_triage_activity`, removido na Issue #22) — o motor genérico
# usaria `act.name` ("Triagem e Decisão BraCVAM") por padrão; este texto é
# passado explicitamente a `_advance_dependent_activities` para não mudar o
# que já é exibido a quem faz a triagem hoje.
TRIAGE_TASK_TITLE = 'Realizar Triagem da Proposta'


class SubmissionHandler(FormHandler):
    """Submissão da proposta: abertura, envio e espera pela IA.

    A primeira execução nasce vazia. A seguinte, aberta pela diligência da
    triagem ou pelo retorno da IA, copia os valores da última para o
    proponente ajustar. O envio gera o Dossiê de Submissão e, com avaliação
    por IA associada ao formulário, segura a triagem até a pré-avaliação.
    """

    advance_task_titles = MappingProxyType({
        'triage_evaluation': TRIAGE_TASK_TITLE
    })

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

    async def on_submit(  # noqa: PLR6301
        self,
        session: AsyncSession,
        submitted: SubmittedForm,
        actor_id: UUID,
    ) -> tuple[Artifact | None, EvaluationRun | None]:
        doc_name = (
            f'Dossiê de Submissão - {submitted.act.name} '
            f'(Run #{submitted.run.run_number})'
        )
        artifact = Artifact(
            process_instance_id=submitted.process.id,
            activity_run_id=submitted.run.id,
            key='proposal_dossier',
            name=doc_name,
            status='SUBMITTED',
            metadata_payload={
                'form_key': submitted.template.key,
                'values': await serialize_submission_values(
                    session, submitted.instance.id, submitted.fields
                ),
                'attachments': submitted.attachments,
                'title': submitted.process.title,
            },
        )
        artifact.set_creation_audit(actor_id)
        session.add(artifact)

        assignment_stmt = select(EvaluationAssignment.id).where(
            EvaluationAssignment.form_template_id == submitted.template.id,
            EvaluationAssignment.enabled.is_(True),
            EvaluationAssignment.deleted_at.is_(None),
        )
        has_assignments = (
            await session.execute(assignment_stmt)
        ).first() is not None

        session.add(
            AuditEvent(
                process_instance_id=submitted.process.id,
                activity_run_id=submitted.run.id,
                user_id=actor_id,
                event_type='SUBMISSION_SUBMITTED',
                context_data={'run_number': submitted.run.run_number},
            )
        )

        pending_run: EvaluationRun | None = None
        if has_assignments:
            pending_run = EvaluationRun(
                process_instance_id=submitted.process.id,
                activity_run_id=submitted.run.id,
                form_instance_id=submitted.instance.id,
            )
            pending_run.set_creation_audit(actor_id)
            session.add(pending_run)

            # A submissão fica travada (formulário enviado) aguardando a
            # pré-avaliação assíncrona; o roteamento definitivo ocorre em
            # `submission.pre_evaluation._execute`.
            submitted.process.set_update_audit(actor_id)

            triage_stmt = select(ActivityInstance).where(
                ActivityInstance.process_instance_id == submitted.process.id,
                ActivityInstance.key == 'triage_evaluation',
                ActivityInstance.deleted_at.is_(None),
            )
            triage_act = (
                await session.execute(triage_stmt)
            ).scalar_one_or_none()
            if triage_act:
                triage_act.blocked_reason = (
                    'Aguardando pré-avaliação automática por IA.'
                )
                triage_act.set_update_audit(actor_id)

            session.add(
                AuditEvent(
                    process_instance_id=submitted.process.id,
                    activity_run_id=submitted.run.id,
                    user_id=actor_id,
                    event_type='AI_PRE_EVALUATION_STARTED',
                    context_data={'run_number': submitted.run.run_number},
                )
            )
        return artifact, pending_run

    async def should_advance(  # noqa: PLR6301
        self, session: AsyncSession, run: ActivityRun
    ) -> bool:
        """Sem avaliação por IA associada, a triagem abre com o relatório
        de pré-avaliação vazio (Spec 013 FR-027)."""
        pending = await session.scalar(
            select(EvaluationRun.id).where(
                EvaluationRun.activity_run_id == run.id
            )
        )
        return pending is None


def _submission_values_error(errors: list[dict[str, str]]) -> ValidationError:
    return ValidationError(
        'Há campos da submissão com valores inválidos.',
        code='invalid_submission_values',
        fields=form_field_errors(errors),
    )


def _validate_submission_update_values(
    fields: list[FormField],
    values_dict: dict[str, Any],
    *,
    require_complete: bool,
) -> None:
    """Valida valores de PUT/PATCH sem alterar a sessão."""
    type_errors = draft_value_errors(fields, values_dict)
    if type_errors:
        raise _submission_values_error(type_errors)

    non_file_fields = [f for f in fields if f.field_type != 'file_upload']
    errors: list[dict[str, str]] = []
    if require_complete:
        for field in non_file_fields:
            if field.field_key not in values_dict:
                errors.append(
                    draft_validation_error(
                        field.field_key,
                        'required_field',
                        (
                            f"O campo '{field.field_key}' deve ser informado "
                            'no PUT completo.'
                        ),
                    )
                )

    for field in non_file_fields:
        if not field.is_required or field.field_key not in values_dict:
            continue
        value = values_dict[field.field_key]
        missing = value is None or (
            isinstance(value, str) and not value.strip()
        )
        if missing:
            errors.append(
                draft_validation_error(
                    field.field_key,
                    'required_field',
                    f"O campo '{field.field_key}' é obrigatório.",
                )
            )

    if errors:
        raise _submission_values_error(errors)


async def _load_editable_submission(
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
) -> tuple[
    ProcessInstance,
    ActivityInstance,
    ActivityRun,
    FormInstance,
    FormTemplate,
    list[FormField],
]:
    """Carrega a submissão atual após autorização e guarda de estado."""
    process = await session.scalar(
        select(ProcessInstance).where(
            ProcessInstance.id == process_id,
            ProcessInstance.deleted_at.is_(None),
        )
    )
    if process is None:
        raise NotFoundError('Processo não encontrado.')

    submission_act = await session.scalar(
        select(ActivityInstance).where(
            ActivityInstance.process_instance_id == process_id,
            ActivityInstance.key == 'proposal_submission',
            ActivityInstance.deleted_at.is_(None),
        )
    )
    if submission_act is None:
        raise NotFoundError('Processo não encontrado.')
    await require_activity_access(session, user_id, submission_act, 'edit')
    if process.status != STATUS_OPEN:
        raise ConflictError(
            f'Processo em status {process.status!r} não permite edição.'
        )

    (
        act,
        run,
        form_instance,
        template,
        fields,
    ) = await get_current_form_instance(
        session, process_id, 'proposal_submission'
    )
    if form_instance.is_submitted:
        raise ConflictError('O formulário desta execução já foi submetido.')
    return process, act, run, form_instance, template, fields


async def serialize_submission_values(
    session: AsyncSession,
    form_instance_id: UUID,
    fields: list[FormField],
) -> dict[str, Any]:
    field_map = {
        field.id: field
        for field in fields
        if field.field_type != 'file_upload'
    }
    values = await session.scalars(
        select(FormValue).where(
            FormValue.form_instance_id == form_instance_id,
            FormValue.deleted_at.is_(None),
        )
    )
    return {
        field_map[value.form_field_id].field_key: form_value_to_python(
            value, field_map[value.form_field_id].field_type
        )
        for value in values
        if value.form_field_id in field_map
    }


async def _submission_response(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process: ProcessInstance,
    run: ActivityRun,
    form_instance: FormInstance,
    template: FormTemplate,
    fields: list[FormField],
) -> dict[str, Any]:
    process_template = await session.get(
        ProcessTemplateVersion, process.template_version_id
    )
    return {
        'id': process.id,
        'title': process.title,
        'status': process.status,
        'template_key': template.key,
        'version_number': process_template.version_number
        if process_template is not None
        else 1,
        'run_number': run.run_number,
        'form_instance_id': form_instance.id,
        'is_submitted': form_instance.is_submitted,
        'values': await serialize_submission_values(
            session, form_instance.id, fields
        ),
    }


async def update_process_submission(  # noqa: PLR0913, PLR0917
    session: AsyncSession,
    process_id: UUID,
    user_id: UUID,
    *,
    mode: str,
    title: str | None,
    values_dict: dict[str, Any] | None,
) -> dict[str, Any]:
    """Atualiza título e valores do rascunho em uma única transação."""
    (
        process,
        _act,
        run,
        form_instance,
        template,
        fields,
    ) = await _load_editable_submission(session, process_id, user_id)
    values_dict = values_dict or {}
    _validate_submission_update_values(
        fields,
        values_dict,
        require_complete=mode == 'PUT',
    )

    field_map = {field.field_key: field for field in fields}
    active_values = {
        value.form_field_id: value
        for value in await session.scalars(
            select(FormValue).where(
                FormValue.form_instance_id == form_instance.id,
                FormValue.deleted_at.is_(None),
            )
        )
    }
    keys_to_update = (
        [
            field.field_key
            for field in fields
            if field.field_type != 'file_upload'
        ]
        if mode == 'PUT'
        else list(values_dict)
    )
    for field_key in keys_to_update:
        field = field_map[field_key]
        form_value = active_values.get(field.id)
        if form_value is None:
            form_value = FormValue(
                form_instance_id=form_instance.id,
                form_field_id=field.id,
            )
            form_value.set_creation_audit(user_id)
            session.add(form_value)
        else:
            form_value.set_update_audit(user_id)
        clear_form_value(form_value)
        set_value_on_field(
            form_value, field.field_type, values_dict[field_key]
        )

    changed_attributes = list(keys_to_update)
    if title is not None:
        process.title = title
        process.set_update_audit(user_id)
        changed_attributes.insert(0, 'title')

    session.add(
        AuditEvent(
            process_instance_id=process_id,
            activity_run_id=run.id,
            user_id=user_id,
            event_type='SUBMISSION_UPDATED',
            context_data={
                'mode': mode,
                'operation': mode,
                'attributes': sorted(set(changed_attributes)),
                'fields': sorted(set(keys_to_update)),
            },
        )
    )
    await session.flush()
    return await _submission_response(
        session, process, run, form_instance, template, fields
    )


async def latest_submission_run_number(
    session: AsyncSession, process_id: UUID
) -> int:
    return (
        await session.scalar(
            select(func.max(ActivityRun.run_number))
            .join(
                ActivityInstance,
                ActivityInstance.id == ActivityRun.activity_instance_id,
            )
            .where(
                ActivityInstance.process_instance_id == process_id,
                ActivityInstance.key == 'proposal_submission',
                ActivityRun.deleted_at.is_(None),
            )
        )
        or 0
    )
