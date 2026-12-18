"""Schemas comuns a mais de um grupo: referências, erros e listagens."""

from datetime import datetime
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    TypeAdapter,
    model_serializer,
)


class Message(BaseModel):
    message: str


# ==========================================
# REFERÊNCIAS (Specs 032 e 033)
# ==========================================
# Entidades relacionadas em respostas: objetos pequenos de formato fixo, em
# um nível só. Campos de auditoria continuam como identificadores.


class ProcessRef(BaseModel):
    id: UUID = Field(description='Identificador do processo')
    code: str = Field(description='Código do processo')
    title: str = Field(description='Título do processo')


class PhaseRef(BaseModel):
    key: str = Field(description='Chave da fase no template')
    order: int = Field(description='Ordem da fase no processo')


class UserRef(BaseModel):
    """Pessoa referenciada. Nunca traz e-mail."""

    id: UUID = Field(description='Identificador do usuário')
    username: str = Field(description='Nome de usuário')
    full_name: str | None = Field(description='Nome completo')


class ProfileRef(BaseModel):
    id: UUID = Field(description='Identificador do perfil')
    name: str = Field(description='Nome do perfil')
    active: bool = Field(description='Perfil ativo')
    model_config = ConfigDict(extra='forbid')


class InstitutionRef(BaseModel):
    id: UUID = Field(description='Identificador da instituição')
    name: str = Field(description='Nome da instituição')
    active: bool = Field(description='Instituição ativa')
    model_config = ConfigDict(extra='forbid')


class LaboratoryRef(BaseModel):
    id: UUID = Field(description='Identificador do laboratório')
    name: str = Field(description='Nome do laboratório')
    active: bool = Field(description='Laboratório ativo')
    institution: InstitutionRef = Field(
        description='Instituição do laboratório'
    )
    model_config = ConfigDict(extra='forbid')


class TemplateRef(BaseModel):
    key: str = Field(description='Chave do template de processo')
    name: str = Field(description='Nome do template de processo')
    version: int = Field(description='Versão do template usada no processo')


# Spec 053: campos substituídos por referências continuam na resposta, com o
# mesmo valor, marcados como obsoletos até a Spec 054.
def obsolete(replacement: str, **kwargs):
    return Field(
        deprecated=True,
        description=f'Obsoleto: use `{replacement}`. Sai na Spec 054',
        **kwargs,
    )


def obsolete_audit(name: str, **kwargs):
    return Field(
        deprecated=True,
        description=(
            f'Obsoleto: na Spec 054 sai da listagem e, nas respostas de um '
            f'objeto só, vira `UserRef`; até lá, use `{name}_user`'
        ),
        **kwargs,
    )


def audit_ref(action: str):
    return Field(description=f'Quem {action}; nulo se ninguém {action}')


# ==========================================
# ERROS (Spec 034)
# ==========================================


class FieldError(BaseModel):
    location: Literal['body', 'query', 'path', 'header', 'cookie'] = Field(
        description='Onde está o campo: corpo, consulta, caminho, cabeçalho'
    )
    field: str = Field(
        description='Caminho do campo separado por ponto; vazio para o corpo'
    )
    code: str = Field(description='Tipo do problema (ex.: missing)')
    message: str = Field(description='Mensagem em português')


class ErrorDetail(BaseModel):
    """Erro no formato único. Códigos específicos podem trazer contexto."""

    code: str = Field(description='Código estável do erro, em inglês')
    message: str = Field(description='Mensagem em português')
    fields: list[FieldError] | None = Field(
        None, description='Campos com problema (só em erros de validação)'
    )
    model_config = ConfigDict(extra='allow')


class ErrorResponse(BaseModel):
    detail: ErrorDetail = Field(description='Erro da requisição')


# ==========================================
# LISTAGENS (Spec 032)
# ==========================================

ItemT = TypeVar('ItemT')
FiltersT = TypeVar('FiltersT')
FacetsT = TypeVar('FacetsT')
SummaryT = TypeVar('SummaryT')

# Blocos do envelope que só aparecem quando pedidos em `include`.
_OPTIONAL_ENVELOPE_BLOCKS = ('facets', 'summary')


class Pagination(BaseModel):
    page: int = Field(description='Página atual, começando em 1')
    per_page: int = Field(description='Itens por página')
    total_items: int = Field(description='Total de itens com os filtros')
    total_pages: int = Field(description='Total de páginas; 0 sem itens')
    has_next: bool = Field(description='Existe página seguinte')
    has_prev: bool = Field(description='Existe página anterior')


class SortApplied(BaseModel):
    by: str = Field(description='Campo de ordenação aplicado')
    order: Literal['asc', 'desc'] = Field(description='Direção aplicada')


class ListPage(BaseModel, Generic[ItemT, FiltersT]):
    """Resposta padrão de listagem (Spec 032, FR-001 a FR-008).

    Base das listagens sem contagens nem resumo (Spec 033).
    """

    data: list[ItemT] = Field(description='Itens da página')
    pagination: Pagination = Field(description='Paginação por página')
    filters_applied: FiltersT = Field(
        description='Filtros aplicados, incluindo os padrões'
    )
    sort: SortApplied = Field(description='Ordenação aplicada')


class NoFilters(BaseModel):
    """Listagem sem filtros."""


class ListEnvelope(
    ListPage[ItemT, FiltersT], Generic[ItemT, FiltersT, FacetsT, SummaryT]
):
    """Listagem com contagens e resumo sob demanda (Spec 032)."""

    facets: FacetsT | None = Field(
        None,
        description='Contagens por valor de filtro (só com include=facets)',
    )
    summary: SummaryT | None = Field(
        None, description='Agregados da listagem (só com include=summary)'
    )

    @model_serializer(mode='wrap')
    def _omit_unrequested_blocks(self, handler: SerializerFunctionWrapHandler):
        # Só no nível do envelope: `exclude_none` apagaria também os campos
        # nulos dos itens (ex.: `due_date`) (research R4). Sem anotação de
        # retorno de propósito: com ela, o OpenAPI troca o schema do envelope
        # por um objeto genérico.
        data = handler(self)
        for key in _OPTIONAL_ENVELOPE_BLOCKS:
            if data.get(key) is None:
                data.pop(key, None)
        return data


# ==========================================
# COMPARTILHADOS ENTRE GRUPOS
# ==========================================

email_adapter = TypeAdapter(EmailStr)


def plain_email(value):
    """Valida o e-mail e o devolve como digitado, sem espaços nas pontas.

    Recusa a forma com nome (`Maria <maria@x.org>`): o `EmailStr` a aceita e
    a reduz ao endereço, mas a string gravada inteira não bate com o e-mail
    da conta no convite nem no login.
    """
    if not isinstance(value, str):
        return value
    trimmed = value.strip()
    if '<' in trimmed:
        raise ValueError('Informe só o endereço de e-mail, sem nome.')
    email_adapter.validate_python(trimmed)
    return trimmed


class CatalogAuditRefs(BaseModel):
    """Auditoria com nome, só nas respostas de um objeto (Spec 053)."""

    created_by_user: UserRef | None = audit_ref('criou')
    updated_by_user: UserRef | None = audit_ref('alterou')
    deleted_by_user: UserRef | None = audit_ref('excluiu')


# Spec 030: o processo expõe só o ciclo de vida; a posição no fluxo vem das
# fases e atividades.
ProcessLifecycle = Literal['OPEN', 'CLOSED', 'CANCELLED', 'ARCHIVED']

# Resultado da deliberação final (Spec 057).
Verdict = Literal['validated', 'validated_with_restrictions', 'not_validated']


# Parecer do triador sobre um campo (Spec 004; conjunto fechado na Spec 059).
FieldReviewStatus = Literal[
    'CONFORME', 'NAO_CONFORME', 'OBSERVACAO', 'NAO_APLICAVEL'
]


class FieldReviewSummary(BaseModel):
    status: FieldReviewStatus
    comments: str | None = None
    reviewed_at: datetime
    model_config = ConfigDict(from_attributes=True)


ParticipantRole = Literal[
    'group_manager',
    'study_manager',
    'statistician',
    'adhoc_evaluator',
    'peer_reviewer',
    'lead_laboratory',
    'participating_laboratory',
    'proponent',
    # Issue #41 — papéis novos da Etapa 2 (Spec 028: matriz de atribuição de
    # cargo). `sponsor` e `sample_selection_group` são exigidos pela esteira
    # completa da Etapa 2; `regulatory_observer` (ANVISA/MAPA) é reservado
    # embora esta feature não o utilize; `collaborator` é o papel amplo de
    # "Colaboradores e Observadores", distinto de `regulatory_observer`.
    'sponsor',
    'sample_selection_group',
    'regulatory_observer',
    'collaborator',
]

ConsolidatedResult = Literal['positive', 'negative']

Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class CollectionTemplateRef(BaseModel):
    id: UUID = Field(description='Identificador do template de coleta')
    name: str = Field(description='Nome do template de coleta')
    model_config = ConfigDict(extra='forbid')


ResultCell = str | int | None


class ResultsColumnPublic(BaseModel):
    key: str
    label: str
    column_type: Literal['text', 'integer', 'decimal', 'date', 'select']
    required: bool
    options: list[str] | None
    position: int
