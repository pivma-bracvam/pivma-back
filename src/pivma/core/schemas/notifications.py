"""Schemas de alertas e preferências de notificação."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
)

from pivma.core.schemas.common import ListPage

# ---------------------------------------------------------------------------
# Spec 047 — Alerts
# ---------------------------------------------------------------------------


class AlertTarget(BaseModel):
    type: Literal['process', 'task', 'sample_receipt'] = Field(
        description='Tipo do objeto de destino'
    )
    process_id: UUID = Field(description='Processo de origem')
    id: UUID | None = Field(
        description='Tarefa ou frasco de destino; nulo quando o destino é o '
        'processo'
    )


class AlertItem(BaseModel):
    id: UUID
    kind: str = Field(description='Tipo do alert')
    target: AlertTarget
    params: dict[str, Any] = Field(
        description='Parâmetros do texto, com chaves fixas por tipo'
    )
    read_at: datetime | None = Field(description='Nulo enquanto não lido')
    created_at: datetime


class AlertFilters(BaseModel):
    unread: bool | None = Field(
        description='true: só não lidos; false: só lidos; nulo: todos'
    )


class AlertListResponse(ListPage[AlertItem, AlertFilters]):
    """Caixa de alerts do usuário (Spec 047)."""

    unread_count: int = Field(
        description='Não lidos do usuário, sem considerar filtro nem página'
    )


class AlertReadAllResponse(BaseModel):
    updated: int = Field(description='Alerts que passaram a lidos')


# ---------------------------------------------------------------------------
# Spec 058 — Preferências de notificação
# ---------------------------------------------------------------------------


class NotificationCategory(BaseModel):
    key: Literal['tasks', 'progress', 'assignments', 'bench'] = Field(
        description='Categoria dos avisos'
    )
    enabled: bool = Field(description='A pessoa recebe os avisos dela')
    mandatory: bool = Field(description='Não pode ser desligada')


class NotificationPreferencesPublic(BaseModel):
    categories: list[NotificationCategory] = Field(
        description='As quatro categorias, sempre na mesma ordem'
    )


class NotificationPreferencesUpdate(BaseModel):
    """Só o que muda; campo ausente ou nulo mantém a escolha."""

    tasks: StrictBool | None = None
    progress: StrictBool | None = None
    bench: StrictBool | None = None
    model_config = ConfigDict(extra='forbid')
