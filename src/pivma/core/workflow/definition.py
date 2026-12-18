"""Leitura e validação da definição declarativa dos templates.

O workflow lê a versão de template gravada na instância, nunca "a mais
recente" (Spec 004 FR-001/FR-002; Spec 024 FR-004).
"""

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from pivma.core.access.access_matrix import (
    ACTIVITY_CARGOS,
    current_access_matrix,
)
from pivma.core.access.authorization import PARTICIPATING_LABORATORY_ROLE_KEY
from pivma.core.errors import ValidationError
from pivma.infra.db.models import ProcessInstance, ProcessTemplateVersion

DEFAULT_ACTIVITY_TYPE = 'form'
# Atividade com uma execução por laboratório congelado (Spec 036).
PER_LABORATORY = 'per_laboratory'
EXECUTION_SCOPES = frozenset({'process', PER_LABORATORY})
SAMPLE_DEFINITION_ACTIVITY_TYPE = 'sample_definition'


def activities_by_key(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        a['key']: a
        for phase in payload.get('phases', [])
        for a in phase.get('activities', [])
    }


async def template_payload(
    session: AsyncSession, process: ProcessInstance
) -> dict[str, Any]:
    template_version = await session.get(
        ProcessTemplateVersion, process.template_version_id
    )
    return template_version.definition_payload if template_version else {}


async def template_activity_data(
    session: AsyncSession, process_id: UUID, activity_key: str
) -> dict[str, Any]:
    """Definição declarativa de uma atividade, pela versão do processo."""
    process = await session.get(ProcessInstance, process_id)
    if process is None:
        return {}
    payload = await template_payload(session, process)
    return activities_by_key(payload).get(activity_key, {})


def compute_activity_due_date(
    *, run_started_at: datetime | None, sla_hours: int | None
) -> datetime | None:
    """Deriva o prazo (`Task.due_date`) de uma atividade a partir do SLA.

    Soma `sla_hours` a `run_started_at` sem normalizar para timezone-aware
    (Spec 024, FR-003): `run_started_at` chega aqui naive (mesmo padrão
    `datetime.utcnow()` de toda coluna de data deste projeto, sem
    `DateTime(timezone=True)`), e `Task.due_date` é uma coluna naive —
    misturar aware/naive nesta soma quebraria a persistência ou a
    comparação posterior. Sem `sla_hours` declarado, sem prazo — nunca um
    valor inferido (FR-002).
    """
    if sla_hours is None or run_started_at is None:
        return None
    return run_started_at + timedelta(hours=sla_hours)


def resolve_activity_cargo(a_data: dict[str, Any]) -> str:
    """Cargo declarado por uma atividade do template (Spec 018, FR-016).

    Falha alto e cedo (na instanciação/ativação)
    quando um template declara um `assigned_role` fora do vocabulário
    compartilhado com `Assignment.role_key` — em vez de aceitar string livre
    e deixar a inconsistência para ser descoberta depois.
    """
    cargo = a_data.get('assigned_role', 'proponent')
    if cargo not in ACTIVITY_CARGOS:
        raise ValidationError(
            f'Cargo de atividade inválido: {cargo!r}. Valores aceitos: '
            f'{sorted(ACTIVITY_CARGOS)}.'
        )
    return cargo


def check_handlers(
    templates: Iterable[dict[str, Any]], handlers: Mapping[str, object]
) -> None:
    """Recusa template com `activity_type` sem handler (FR-007)."""
    for data in templates:
        template_key = data.get('process_template', {}).get('key')
        for key, a_data in activities_by_key(data).items():
            activity_type = a_data.get('activity_type', DEFAULT_ACTIVITY_TYPE)
            if activity_type not in handlers:
                raise ValidationError(
                    f'Template {template_key!r}, atividade {key!r}: '
                    f'activity_type {activity_type!r} sem handler '
                    'registrado.'
                )


def validate_execution_scopes(data: dict[str, Any]) -> None:
    """Recusa declaração de execução por laboratório que travaria (R2).

    Modo desconhecido; atividade por laboratório sem caminho de
    dependências até a definição das amostras, ou que o laboratório
    participante não edita; custódia fora de atividade por laboratório
    (FR-003).
    """
    template_key = data.get('process_template', {}).get('key')
    activities = activities_by_key(data)

    def fail(key: str, message: str) -> None:
        raise ValidationError(
            f'Template {template_key!r}, atividade {key!r}: {message}'
        )

    def reaches_sample_definition(key: str | None, seen: set[str]) -> bool:
        a_data = activities.get(key)
        if a_data is None or key in seen:
            return False
        if a_data.get('activity_type') == SAMPLE_DEFINITION_ACTIVITY_TYPE:
            return True
        seen.add(key)
        return any(
            reaches_sample_definition(dep.get('required_activity_key'), seen)
            for dep in a_data.get('dependencies') or []
        )

    for key, a_data in activities.items():
        scope = a_data.get('execution_scope', 'process')
        if scope not in EXECUTION_SCOPES:
            fail(key, f'modo de execução desconhecido {scope!r}.')
        if scope != PER_LABORATORY:
            if a_data.get('custody'):
                fail(key, 'custódia só vale em atividade por laboratório.')
            continue
        if not any(
            reaches_sample_definition(dep.get('required_activity_key'), set())
            for dep in a_data.get('dependencies') or []
        ):
            fail(
                key,
                'atividade por laboratório precisa depender da definição '
                'das amostras.',
            )
        editors = current_access_matrix().roles(key, 'edit')
        if PARTICIPATING_LABORATORY_ROLE_KEY not in editors:
            fail(
                key,
                'atividade por laboratório precisa ser editável por '
                f'{PARTICIPATING_LABORATORY_ROLE_KEY!r}.',
            )
