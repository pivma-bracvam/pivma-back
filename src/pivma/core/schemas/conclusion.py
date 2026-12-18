"""Schemas de avaliação ad hoc, consolidação e deliberação."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from pivma.core.schemas.common import (
    LaboratoryRef,
    ListPage,
    NoFilters,
    ResultCell,
    ResultsColumnPublic,
    TemplateRef,
    UserRef,
    Verdict,
)

# ---------------------------------------------------------------------------
# Spec 056 — Avaliação independente do Comitê ad hoc
# ---------------------------------------------------------------------------

AdhocClassification = Literal['favorable', 'unfavorable', 'needs_adjustments']
ADHOC_JUSTIFICATION_MAX = 20_000


class AdhocEvaluationStatePublic(BaseModel):
    status: Literal['blocked', 'open', 'closed'] = Field(
        description='Situação da atividade: bloqueada, aberta ou encerrada'
    )
    run_number: int | None = Field(description='Execução vigente')
    opened_at: datetime | None
    closed_at: datetime | None


class AdhocStructurePublic(BaseModel):
    columns: list[ResultsColumnPublic] = Field(
        description='Colunas do template de coleta, por posição'
    )
    laboratories: list[str] = Field(
        description='Rótulos cegos dos laboratórios, por número'
    )
    substances: list[str] = Field(
        description='Rótulos cegos das substâncias, por número'
    )


class AdhocDatasetRow(BaseModel):
    laboratory: str = Field(description='Rótulo cego do laboratório')
    substance: str = Field(description='Rótulo cego da substância')
    experiment: int
    replicate: int
    values: dict[str, ResultCell] = Field(
        description=(
            'Valores por chave de coluna: decimal como texto canônico, data '
            'AAAA-MM-DD, inteiro como número, vazio como nulo'
        )
    )


class AdhocDatasetPage(ListPage[AdhocDatasetRow, NoFilters]):
    """Linhas confirmadas por laboratório, substância, experimento e
    réplica."""


_ADHOC_METRIC_RANGE = (
    'Toda estatística vem nula quando passa de ~1,8 × 10³⁰⁸, o maior número '
    'JSON de ponto flutuante'
)


class AdhocMetricLaboratory(BaseModel):
    laboratory: str = Field(description='Rótulo cego do laboratório')
    n: int = Field(description='Medidas com valor')
    mean: float | None = Field(description=_ADHOC_METRIC_RANGE)
    sd: float | None = Field(description='Desvio amostral; nulo com n < 2')
    cv_percent: float | None = Field(
        description='CV em %; nulo sem desvio ou com média zero'
    )


class AdhocMetricInterlaboratory(BaseModel):
    laboratory_count: int
    mean: float | None = Field(
        description=f'Média das médias dos laboratórios. {_ADHOC_METRIC_RANGE}'
    )
    sd: float | None = Field(
        description='Desvio amostral das médias; nulo com um laboratório'
    )
    cv_percent: float | None


class AdhocMetricEntry(BaseModel):
    column: str = Field(description='Chave da coluna numérica')
    substance: str = Field(description='Rótulo cego da substância')
    laboratories: list[AdhocMetricLaboratory]
    interlaboratory: AdhocMetricInterlaboratory


class AdhocMetricsReport(BaseModel):
    entries: list[AdhocMetricEntry] = Field(
        description='Uma entrada por coluna numérica e substância'
    )


class AdhocOpinionUpdate(BaseModel):
    """Rascunho inteiro: campo omitido ou nulo fica vazio."""

    classification: AdhocClassification | None = None
    justification: str | None = Field(None, max_length=ADHOC_JUSTIFICATION_MAX)
    model_config = ConfigDict(extra='forbid')


class AdhocAttachmentPublic(BaseModel):
    filename: str
    size: int


class AdhocOpinionPublic(BaseModel):
    """Parecer do próprio parecerista na execução vigente."""

    id: UUID
    evaluator_number: int | None = Field(
        description='O n de "Parecerista #n"; nulo até o encerramento'
    )
    status: Literal['draft', 'submitted']
    classification: AdhocClassification | None
    justification: str | None
    attachment: AdhocAttachmentPublic | None
    submitted_at: datetime | None
    created_at: datetime
    updated_at: datetime | None
    created_by: UserRef | None
    updated_by: UserRef | None


class AdhocEvaluatorProgressItem(BaseModel):
    evaluator: UserRef
    status: Literal['not_started', 'draft', 'submitted']
    submitted_at: datetime | None
    active: bool = Field(description='Falso para quem enviou e saiu do comitê')


class AdhocEvaluatorProgressPage(
    ListPage[AdhocEvaluatorProgressItem, NoFilters]
):
    """Pareceristas efetivos e os que enviaram e saíram, sem conteúdo."""


class AdhocOpinionManagerItem(BaseModel):
    evaluator_number: int
    evaluator: UserRef
    classification: AdhocClassification
    justification: str
    attachment: AdhocAttachmentPublic | None
    submitted_at: datetime


class AdhocOpinionPeerItem(BaseModel):
    evaluator_number: int = Field(description='O n de "Parecerista #n"')
    is_mine: bool
    classification: AdhocClassification
    justification: str
    attachment: AdhocAttachmentPublic | None
    submitted_at: datetime


class AdhocOpinionManagerPage(ListPage[AdhocOpinionManagerItem, NoFilters]):
    """Pareceres enviados, com a identidade, para a gestão."""


class AdhocOpinionPeerPage(ListPage[AdhocOpinionPeerItem, NoFilters]):
    """Pareceres enviados, sem identidade, para o parecerista."""


# ---------------------------------------------------------------------------
# Spec 057 — Consolidação técnica e deliberação final
# ---------------------------------------------------------------------------

CONCLUSION_TEXT_MAX = 20_000
# O PostgreSQL não guarda o caractere nulo: recusado na entrada.
NO_NUL = r'^[^\x00]*$'
ConclusionText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=CONCLUSION_TEXT_MAX,
        pattern=NO_NUL,
    ),
]


class ConsolidationUpdate(BaseModel):
    """Rascunho inteiro: campo omitido ou nulo fica vazio."""

    divergences: str | None = Field(
        None, max_length=CONCLUSION_TEXT_MAX, pattern=NO_NUL
    )
    limitations: str | None = Field(
        None, max_length=CONCLUSION_TEXT_MAX, pattern=NO_NUL
    )
    complementary_requests: str | None = Field(
        None, max_length=CONCLUSION_TEXT_MAX, pattern=NO_NUL
    )
    model_config = ConfigDict(extra='forbid')


class ConsolidationPublic(BaseModel):
    status: Literal['draft', 'submitted']
    divergences: str | None
    limitations: str | None
    complementary_requests: str | None
    submitted_at: datetime | None
    created_at: datetime
    updated_at: datetime | None
    created_by: UserRef | None
    updated_by: UserRef | None


class ConsolidationQuorum(BaseModel):
    reached: bool = Field(description='A avaliação do Comitê ad hoc encerrou')
    submitted_count: int = Field(description='Pareceres enviados')
    evaluator_count: int = Field(
        description='Pareceristas efetivos e os que enviaram e saíram'
    )


class ConsolidationVotes(BaseModel):
    favorable: int
    unfavorable: int
    needs_adjustments: int


class ConsolidationBlindLaboratory(BaseModel):
    label: str = Field(description='Rótulo cego que os pareceristas leram')
    laboratory: LaboratoryRef


class ConsolidationPanel(AdhocEvaluationStatePublic):
    quorum: ConsolidationQuorum
    opinions: list[AdhocOpinionManagerItem] = Field(
        description='Pareceres enviados, por número; vazio sem quórum'
    )
    votes: ConsolidationVotes
    divergent: bool = Field(
        description='Há mais de uma classificação entre os pareceres'
    )
    blind_laboratories: list[ConsolidationBlindLaboratory] = Field(
        description='Laboratório real de cada rótulo; vazio sem quórum'
    )
    consolidation: ConsolidationPublic | None = Field(
        description='Nula para quem só lê, enquanto for rascunho'
    )


class ClarificationCreate(BaseModel):
    recipient_id: UUID
    message: ConclusionText
    model_config = ConfigDict(extra='forbid')


class ClarificationAnswer(BaseModel):
    answer: ConclusionText
    model_config = ConfigDict(extra='forbid')


class ClarificationPublic(BaseModel):
    id: UUID
    status: Literal['open', 'answered', 'closed'] = Field(
        description='`closed`: a consolidação fechou sem resposta'
    )
    recipient: UserRef
    requested_by: UserRef | None = Field(
        description='Nulo a quem não vê a consolidação'
    )
    message: str
    answer: str | None
    requested_at: datetime
    answered_at: datetime | None


class ClarificationPage(ListPage[ClarificationPublic, NoFilters]):
    """Pedidos de esclarecimento, do mais recente para o mais antigo."""


class FinalDeliberationPublic(BaseModel):
    verdict: Verdict
    justification: str
    recommendations: str
    is_public: bool = Field(description='Se aparece na consulta pública')
    decided_at: datetime
    decided_by: UserRef | None = Field(
        description='Nulo a quem não vê a atividade pela matriz de acesso'
    )


class FinalDeliberationState(AdhocEvaluationStatePublic):
    deliberation: FinalDeliberationPublic | None = Field(
        description='Nula antes do registro'
    )


class PublicationUpdate(BaseModel):
    is_public: bool
    model_config = ConfigDict(extra='forbid')


class PublicMethod(BaseModel):
    code: str = Field(description='Código do processo')
    title: str
    template: TemplateRef
    verdict: Verdict
    recommendations: str
    decided_at: datetime
    model_config = ConfigDict(extra='forbid')


class PublicMethodFilters(BaseModel):
    verdict: Verdict | None = Field(description='Resultado; nulo = todos')


class PublicMethodPage(ListPage[PublicMethod, PublicMethodFilters]):
    """Métodos publicados, do mais recente para o mais antigo."""
