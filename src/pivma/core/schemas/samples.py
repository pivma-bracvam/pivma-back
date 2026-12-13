"""Schemas de amostras: definição, recebimento e destinação."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from pivma.core.schemas.common import (
    LaboratoryRef,
    ListPage,
    NoFilters,
    Reason,
    UserRef,
    obsolete,
)

# ---------------------------------------------------------------------------
# Spec 031 — Definição e Preparação das Amostras (estudo cego)
# ---------------------------------------------------------------------------

SampleText255 = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]
SampleText64 = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
]
SampleLongText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]
# O formato e o dígito verificador do CAS são validados no serviço, que
# responde com `code='invalid_cas'`; aqui só se limita o tamanho.
SampleCasNumber = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=32),
]
SampleActivityStatus = Literal['BLOCKED', 'IN_PROGRESS', 'COMPLETED']

# Spec 040: regime de conservação, pictogramas GHS e dados do frasco.
TemperatureRegime = Literal[
    'ambient', 'refrigerated', 'frozen', 'deep_frozen', 'custom'
]
GhsPictogram = Literal[
    'GHS01',
    'GHS02',
    'GHS03',
    'GHS04',
    'GHS05',
    'GHS06',
    'GHS07',
    'GHS08',
    'GHS09',
]
SampleText16 = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=16),
]


class _SubstanceVialFields(BaseModel):
    """Campos da Spec 040 comuns à criação e à alteração.

    A coerência entre regime e faixa térmica depende do que já está gravado
    e é validada no serviço (`invalid_temperature_range`).
    """

    storage_temperature_regime: TemperatureRegime | None = None
    storage_temperature_min: float | None = None
    storage_temperature_max: float | None = None
    vial_nominal_quantity: float | None = Field(default=None, gt=0)
    vial_unit: SampleText16 | None = None
    packaging_type: SampleText255 | None = None
    expiration_date: date | None = None
    reserve_vials_count: int | None = Field(default=None, ge=0)
    ghs_hazard_pictograms: list[GhsPictogram] | None = None

    @field_validator('ghs_hazard_pictograms')
    @classmethod
    def _unique_pictograms(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError('Pictograma GHS repetido.')
        return value


class SampleSubstanceCreate(_SubstanceVialFields):
    model_config = ConfigDict(extra='forbid')

    chemical_name: SampleText255
    cas_number: SampleCasNumber
    lot: SampleText64
    safe_handling_instructions: SampleLongText
    reference_classification: SampleLongText = Field(
        description=(
            'Classificação de referência (gabarito) da substância no '
            'ensaio; só o Grupo de Seleção lê'
        )
    )
    purity: SampleText64 | None = None
    solubility: SampleLongText | None = None


class SampleSubstanceUpdate(_SubstanceVialFields):
    model_config = ConfigDict(extra='forbid')

    chemical_name: SampleText255 | None = None
    cas_number: SampleCasNumber | None = None
    lot: SampleText64 | None = None
    safe_handling_instructions: SampleLongText | None = None
    reference_classification: SampleLongText | None = None
    purity: SampleText64 | None = None
    solubility: SampleLongText | None = None


class SampleBlindCode(BaseModel):
    code: str
    laboratory_id: UUID = obsolete('laboratory.id')
    laboratory_name: str = obsolete('laboratory.name')
    laboratory: LaboratoryRef = Field(description='Laboratório do código')


class SampleSds(BaseModel):
    filename: str
    size: int | None = None
    uploaded_at: datetime


class VialSpecification(BaseModel):
    """Dados do frasco que o laboratório pode ver (Spec 040, FR-010)."""

    ghs_hazard_pictograms: list[str] = Field(default_factory=list)
    storage_temperature_regime: str | None = None
    storage_temperature_min: float | None = None
    storage_temperature_max: float | None = None
    vial_nominal_quantity: float | None = None
    vial_unit: str | None = None
    packaging_type: str | None = None
    expiration_date: date | None = None


class SampleSubstance(VialSpecification):
    id: UUID
    chemical_name: str
    cas_number: str
    lot: str
    purity: str | None = None
    solubility: str | None = None
    safe_handling_instructions: str
    reference_classification: str | None = None
    reserve_vials_count: int = 0
    sds: SampleSds | None = None
    blind_codes: list[SampleBlindCode]


class SampleSubstanceList(BaseModel):
    activity_status: SampleActivityStatus
    substances: list[SampleSubstance]


class SampleCompletionResponse(BaseModel):
    activity_status: SampleActivityStatus
    substance_count: int
    laboratory_count: int
    code_count: int


class SampleLabel(VialSpecification):
    code: str
    study_code: str
    laboratory: LaboratoryRef = Field(description='Laboratório destinatário')
    lot: str
    qr_url: str = Field(
        description=(
            'URL do frasco gravada no QR; a imagem vem de '
            'GET /processes/{id}/samples/vials/{code}/qr.svg'
        )
    )


class BlindVial(VialSpecification):
    """Visão cega do frasco: nunca nome químico, CAS, SDS nem gabarito."""

    model_config = ConfigDict(extra='forbid')

    code: str
    lot: str
    safe_handling_instructions: str


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class SampleLabelListResponse(ListPage[SampleLabel, NoFilters]):
    """Etiquetas dos frascos, só para o Grupo de Seleção de Amostras."""


# ==========================================
# RECEBIMENTO DE AMOSTRAS (Spec 040)
# ==========================================

PackageState = Literal['intact', 'damaged', 'violated']
ReceiptDeviation = Literal[
    'temperature_out_of_range', 'package_damaged', 'package_violated'
]
VialStatus = Literal[
    'pending',
    'received',
    'awaiting_decision',
    'accepted_with_caveat',
    'replaced',
    'disqualified',
]
NonconformityDecision = Literal['accept_with_caveat', 'resend', 'disqualify']


class SampleReceiptCreate(BaseModel):
    """Registro do frasco pelo laboratório (FR-020)."""

    model_config = ConfigDict(extra='forbid')

    opened_at: datetime = Field(
        description='Data e hora de abertura da caixa; não pode ser futura'
    )
    temperature_celsius: float = Field(description='Temperatura medida, °C')
    package_state: PackageState = Field(description='Estado da embalagem')
    notes: SampleLongText | None = Field(
        default=None, description='Observação'
    )

    @field_validator('opened_at')
    @classmethod
    def _not_in_future(cls, value: datetime) -> datetime:
        aware = value if value.tzinfo else value.replace(tzinfo=UTC)
        if aware > datetime.now(UTC):
            raise ValueError('A data e hora de abertura não pode ser futura.')
        return aware


class ReceiptPhoto(BaseModel):
    id: UUID
    filename: str
    size: int | None = None
    uploaded_at: datetime


class SampleReceiptPublic(BaseModel):
    id: UUID
    opened_at: datetime
    temperature_celsius: float
    package_state: PackageState
    notes: str | None = None
    conforming: bool
    deviations: list[ReceiptDeviation]
    registered_at: datetime


class ReceiptVial(VialSpecification):
    """Frasco do laboratório: nunca justificativa nem código substituto.

    Traz o que o analista precisa na bancada: manuseio seguro, faixa de
    conservação e pictogramas GHS, sem identidade química.
    """

    model_config = ConfigDict(extra='forbid')

    code: str
    laboratory: LaboratoryRef
    status: VialStatus
    lot: str
    safe_handling_instructions: str
    receipt: SampleReceiptPublic | None = None
    photos: list[ReceiptPhoto] = Field(default_factory=list)
    lab_guidance: str | None = Field(
        default=None,
        description='Orientação do Grupo de Seleção, depois da decisão',
    )


class ReceiptVialFilters(BaseModel):
    search: str | None = Field(description='Trecho do código do frasco')


class ReceiptVialListResponse(ListPage[ReceiptVial, ReceiptVialFilters]):
    """Frascos dos laboratórios do usuário no recebimento."""


class SampleReceiptCheck(BaseModel):
    """Pré-verificação do registro; nada é gravado (Jornada 2)."""

    conforming: bool
    deviations: list[ReceiptDeviation]
    message: str = Field(description='Aviso para exibir antes de confirmar')


class SampleReceiptResult(BaseModel):
    vial: ReceiptVial
    conforming: bool
    deviations: list[ReceiptDeviation]
    laboratory_receipt_status: Literal[
        'in_progress', 'awaiting_decision', 'completed'
    ] = Field(description='Situação do recebimento do laboratório')
    message: str


class NonconformitySubstance(BaseModel):
    id: UUID
    chemical_name: str
    cas_number: str
    reserve_vials_count: int


class ExpectedTemperature(BaseModel):
    regime: str | None = None
    min: float | None = None
    max: float | None = None


class NonconformityPublic(BaseModel):
    """Inconformidade vista pelo Grupo de Seleção de Amostras."""

    id: UUID
    status: Literal['OPEN', 'RESOLVED']
    alert: str = Field(
        description='Texto do alerta de recebimento, para a tarefa do Grupo'
    )
    laboratory: LaboratoryRef
    code: str
    substance: NonconformitySubstance
    expected_temperature: ExpectedTemperature
    receipt: SampleReceiptPublic
    photos: list[ReceiptPhoto]
    deviations: list[ReceiptDeviation]
    opened_at: datetime
    decision: NonconformityDecision | None = None
    justification: str | None = None
    lab_guidance: str | None = Field(
        default=None, description='Orientação visível ao laboratório'
    )
    decided_by: UserRef | None = None
    decided_at: datetime | None = None
    replacement_code: str | None = Field(
        default=None, description='Código novo, quando a decisão é reenviar'
    )


class NonconformityFilters(BaseModel):
    status: Literal['open', 'resolved'] | None = Field(
        description='Situação das inconformidades'
    )


class NonconformityListResponse(
    ListPage[NonconformityPublic, NonconformityFilters]
):
    """Inconformidades do recebimento, só para o Grupo de Seleção."""


class NonconformityDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    decision: NonconformityDecision
    justification: Reason = Field(description='Justificativa da decisão')
    lab_guidance: str | None = Field(
        default=None,
        description=(
            'Orientação ao laboratório, que ele vê; em branco conta como '
            'ausente'
        ),
    )

    @field_validator('lab_guidance')
    @classmethod
    def _blank_is_none(cls, value: str | None) -> str | None:
        return (value or '').strip() or None


class SampleLookupResponse(BaseModel):
    """Sugestões do PubChem para um CAS; nada é gravado (FR-014)."""

    cas_number: str
    source: Literal['pubchem'] = 'pubchem'
    pubchem_cid: int
    source_url: str
    chemical_name: str | None = None
    iupac_name: str | None = None
    ghs_hazard_pictograms: list[str]


# ==========================================
# FECHAMENTO DA BANCADA (Spec 055)
# ==========================================


DisposalMethod = Literal[
    'certified_disposal', 'autoclaving', 'incineration', 'return'
]
DisposalQuantity = Annotated[
    Decimal, Field(ge=0, max_digits=18, decimal_places=6)
]


class DisposalVial(BaseModel):
    code: str
    nominal_quantity: Decimal | None = Field(
        description='Quantidade nominal do frasco'
    )
    unit: str | None = Field(description='Unidade da quantidade nominal')
    replaced: bool = Field(
        description='Frasco antigo de um reenvio, substituído por outro código'
    )


class DisposalTerm(BaseModel):
    version: int
    text: str


class DisposalAttachment(BaseModel):
    id: UUID
    filename: str
    size: int
    uploaded_at: datetime


class DisposalInventory(BaseModel):
    """Frascos recebidos pelo laboratório na execução vigente."""

    laboratory: LaboratoryRef
    run_number: int
    vials: list[DisposalVial]
    mtr: DisposalAttachment | None = Field(
        description='Manifesto de Transporte de Resíduos anexado'
    )
    term: DisposalTerm = Field(description='Termo vigente a aceitar')


class SampleDisposalItemIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    received_quantity: DisposalQuantity
    consumed_quantity: DisposalQuantity
    disposed_quantity: DisposalQuantity
    unit: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=16),
    ]
    method: DisposalMethod
    tracking_code: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=64
            ),
        ]
        | None
    ) = Field(default=None, description='Obrigatório na devolução')
    model_config = ConfigDict(extra='forbid')

    @model_validator(mode='after')
    def _return_needs_tracking_code(self):
        if self.method == 'return' and self.tracking_code is None:
            raise ValueError('A devolução exige o código de rastreio.')
        return self


class SampleDisposalSubmit(BaseModel):
    term_accepted: Literal[True] = Field(
        description='Aceite do termo de responsabilidade'
    )
    term_version: int = Field(
        description='Versão do termo que o laboratório leu e aceitou'
    )
    items: list[SampleDisposalItemIn]
    model_config = ConfigDict(extra='forbid')


class SampleDisposalItemPublic(BaseModel):
    code: str
    received_quantity: Decimal
    consumed_quantity: Decimal
    disposed_quantity: Decimal
    unit: str
    method: DisposalMethod
    tracking_code: str | None


class SampleDisposalSummary(BaseModel):
    id: UUID
    laboratory: LaboratoryRef
    run_number: int
    item_count: int
    submitted_at: datetime


class SampleDisposalListResponse(ListPage[SampleDisposalSummary, NoFilters]):
    """Último registro de destinação de cada laboratório alcançado."""


class SampleDisposalPublic(BaseModel):
    id: UUID
    laboratory: LaboratoryRef
    run_number: int
    items: list[SampleDisposalItemPublic]
    mtr: DisposalAttachment | None
    term: DisposalTerm
    accepted_by: UserRef
    accepted_at: datetime
