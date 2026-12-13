"""Schemas de resultados e execuções por laboratório."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from pivma.core.schemas.common import (
    CollectionTemplateRef,
    LaboratoryRef,
    ListPage,
    NoFilters,
    PhaseRef,
    Reason,
    ResultCell,
    ResultsColumnPublic,
    UserRef,
)

# ==========================================
# EXECUÇÃO POR LABORATÓRIO (Spec 036)
# ==========================================


class LaboratoryWaiverCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')

    laboratory_id: UUID = Field(
        description='Laboratório congelado a dispensar'
    )
    reason: Reason = Field(description='Motivo da dispensa')


class LaboratoryWaiverPublic(BaseModel):
    id: UUID
    process_id: UUID
    phase: PhaseRef
    laboratory: LaboratoryRef
    reason: str
    waived_by: UserRef
    created_at: datetime
    waived_activity_keys: list[str] = Field(
        description=(
            'Atividades cujas execuções do laboratório foram dispensadas '
            'nesta chamada, na ordem da fase'
        )
    )


class LaboratoryRunReopenRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    reason: Reason = Field(description='Motivo da reabertura')


class LaboratoryRunReopened(BaseModel):
    activity_key: str
    laboratory: LaboratoryRef
    previous_run_number: int = Field(description='Execução substituída')
    run_number: int = Field(description='Execução nova do laboratório')
    activity_status: str = Field(description='Status da atividade agora')
    reblocked_activity_keys: list[str] = Field(
        description='Atividades que voltaram a ficar bloqueadas, em cadeia'
    )


# ==========================================
# FECHAMENTO DA BANCADA (Spec 055)
# ==========================================


ResultsErrorCode = Literal[
    'header_mismatch',
    'invalid_value',
    'required_missing',
    'unknown_code',
    'duplicate_row',
    'missing_code',
    'below_min_experiments',
    'below_min_replicates',
]
ResultsFileFormat = Literal['csv', 'xlsx']


class ResultsTemplatePublic(BaseModel):
    collection_template: CollectionTemplateRef
    min_experiments: int
    min_replicates: int
    reserved_columns: list[str] = Field(
        description='Colunas fixas no início do cabeçalho, nesta ordem'
    )
    columns: list[ResultsColumnPublic] = Field(
        description='Colunas do template, por posição'
    )


class ResultsErrorItem(BaseModel):
    line: int | None = Field(
        description='Linha do arquivo (cabeçalho = 1); nula no erro de código'
    )
    column: str | None = Field(description='Chave da coluna, quando houver')
    code: ResultsErrorCode
    message: str = Field(description='Mensagem sem o valor da célula')


class ResultsDraftPublic(BaseModel):
    """Registro de resultados da execução vigente do laboratório."""

    id: UUID
    status: Literal['DRAFT', 'SUBMITTED']
    run_number: int
    laboratory: LaboratoryRef
    filename: str
    file_format: ResultsFileFormat
    row_count: int = Field(description='Linhas de dados lidas')
    error_count: int = Field(description='Total de erros')
    errors: list[ResultsErrorItem] = Field(
        description='Até 500 erros, por linha'
    )
    file_id: UUID = Field(
        description='Arquivo desta prévia; a confirmação o exige'
    )
    uploaded_at: datetime


class ResultsDraftSubmit(BaseModel):
    file_id: UUID = Field(
        description='Arquivo da prévia que o laboratório revisou'
    )
    model_config = ConfigDict(extra='forbid')


class ResultRow(BaseModel):
    line: int = Field(description='Linha do arquivo (cabeçalho = 1)')
    values: dict[str, ResultCell] = Field(
        description=(
            'Valores por chave de coluna: decimal como texto canônico, data '
            'AAAA-MM-DD, inteiro como número, vazio como nulo'
        )
    )


class ResultRowListResponse(ListPage[ResultRow, NoFilters]):
    """Linhas de um registro de resultados, por linha do arquivo."""


class ResultSubmissionSummary(BaseModel):
    id: UUID
    laboratory: LaboratoryRef
    run_number: int
    row_count: int
    submitted_at: datetime


class ResultSubmissionListResponse(
    ListPage[ResultSubmissionSummary, NoFilters]
):
    """Último envio confirmado de cada laboratório alcançado."""


class ResultSubmissionPublic(ResultSubmissionSummary):
    file_format: ResultsFileFormat
    filename: str
    submitted_by: UserRef
