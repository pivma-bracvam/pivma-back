"""Schemas de pré-avaliação, retorno e triagem."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from pivma.core.schemas.common import (
    ConsolidatedResult,
    FieldReviewStatus,
    FieldReviewSummary,
    ListPage,
    NoFilters,
    ProcessLifecycle,
)


class SubmissionVersionSummary(BaseModel):
    run_number: int
    submitted_at: datetime
    returned_at: datetime
    title: str
    return_justification: str


class SubmissionVersionResponse(SubmissionVersionSummary):
    values: dict[str, Any]
    attachments: list[dict[str, Any]]
    reviews: dict[str, FieldReviewSummary]


class FieldReviewItem(BaseModel):
    field_key: str
    status: FieldReviewStatus
    comments: str | None = None


class SaveFieldReviewsRequest(BaseModel):
    reviews: list[FieldReviewItem]


class TriageDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    outcome: str
    justification: str = Field(min_length=3)


class TriageDecisionResponse(BaseModel):
    process_id: UUID
    process_status: ProcessLifecycle
    decision_id: UUID
    outcome: str
    return_review_run: int | None = None


# ---------------------------------------------------------------------------
# Spec 013 — Avaliação Configurável por IA
# ---------------------------------------------------------------------------


class PreEvaluationSummary(BaseModel):
    total: int = 0
    compliant: int = 0
    non_compliant: int = 0
    partial: int = 0
    indeterminate: int = 0


class PreEvaluationItemPublic(BaseModel):
    item_id: UUID
    criterion_id: UUID | None = None
    criterion_statement: str
    check_type: str
    severity: str
    conclusion: str
    is_alert: bool
    evidence_excerpt: str | None = None
    evidence_location: str | None = None
    justification: str | None = None
    recommendation: str | None = None
    inference_confidence: float | None = None
    evidence_completeness: str | None = None
    references: list[dict[str, Any]] = Field(default_factory=list)


class PreEvaluationVersionUsed(BaseModel):
    definition_name: str
    version_number: int
    references: list[dict[str, Any]] = Field(default_factory=list)


class EvaluatedContentField(BaseModel):
    field_key: str
    label: str
    value: Any = None


class PreEvaluationResponse(BaseModel):
    run_id: UUID
    correlation_id: UUID
    status: str
    consolidated_result: ConsolidatedResult | None = None
    provider: str | None = None
    models_used: dict[str, Any] = Field(default_factory=dict)
    real_cost: float = 0.0
    started_at: datetime
    finished_at: datetime | None = None
    error_summary: str | None = None
    summary: PreEvaluationSummary
    attention_points: list[PreEvaluationItemPublic] = Field(
        default_factory=list
    )
    evaluations: list[PreEvaluationVersionUsed] = Field(default_factory=list)
    evaluated_content: list[EvaluatedContentField] = Field(
        default_factory=list
    )
    direct_review_request: dict[str, Any] | None = None


# Revisão do retorno (Spec 030, US4)
ReturnReviewChoice = Literal['REVISE', 'CONTEST_AI', 'WITHDRAW']
ReturnReviewSource = Literal['AI_PRE_EVALUATION', 'TRIAGE']


class ReturnReviewTriageDecision(BaseModel):
    outcome: str
    justification: str
    decided_at: datetime


class ReturnReviewResponse(BaseModel):
    run_number: int
    source: ReturnReviewSource
    opened_at: datetime
    due_date: datetime | None = None
    available_choices: list[ReturnReviewChoice]
    ai_pre_evaluation: PreEvaluationResponse | None = None
    triage_decision: ReturnReviewTriageDecision | None = None


class ReturnReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    choice: ReturnReviewChoice
    justification: str | None = None


class ReturnReviewDecisionResponse(BaseModel):
    choice: ReturnReviewChoice
    process_status: ProcessLifecycle
    submission_run: int | None = None


class ReviewerFeedbackItem(BaseModel):
    item_id: UUID
    verdict: Literal['agree', 'disagree', 'inconclusive']
    reason: str | None = None


class ReviewerFeedbackRequest(BaseModel):
    items: list[ReviewerFeedbackItem] = Field(default_factory=list)


class ReviewerFeedbackResponse(BaseModel):
    recorded: int


# ==========================================
# RESPOSTAS DE LISTAGEM (Spec 033)
# ==========================================


class SubmissionVersionListResponse(
    ListPage[SubmissionVersionSummary, NoFilters]
):
    """Versões devolvidas da submissão."""
