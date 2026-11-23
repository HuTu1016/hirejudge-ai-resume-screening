from typing import Literal
from pydantic import Field, model_validator
from schemas.common import CamelModel

RecommendationTier = Literal["强烈推荐", "建议复核", "不予推荐"]
StatusBadgeKind = Literal[
    "calibrated",
    "model_divergence",
    "rule_changed",
    "prompt_injection",
    "knockout_failed",
]
BatchMicroStage = Literal[
    "uploading",
    "ocr_parsing",
    "pii_masking",
    "scoring",
    "completed",
    "person_conflict",
    "prompt_injection_locked",
    "timeout_failed",
]


class DimensionWeights(CamelModel):
    skill: float = Field(ge=0, le=100)
    project: float = Field(ge=0, le=100)
    experience: float = Field(ge=0, le=100)
    education: float = Field(ge=0, le=100)


class JobWeightsInput(CamelModel):
    skill: int = Field(ge=0, le=100)
    project: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    education: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def validate_sum_and_zero_count(self) -> "JobWeightsInput":
        values = [self.skill, self.project, self.experience, self.education]
        if sum(values) != 100:
            raise ValueError(f"四维权重总和必须等于 100%，当前为 {sum(values)}%")
        if sum(1 for v in values if v == 0) > 1:
            raise ValueError("最多允许 1 个评估维度权重为 0%")
        return self


class JobProfile(CamelModel):
    id: str
    title: str
    capabilities: list[str] = Field(default_factory=list)
    weights: DimensionWeights
    hard_gates_summary: str = ""
    redline_keywords: list[str] = Field(default_factory=list)
    vector_degraded: bool = False


class CreateJobRequest(CamelModel):
    title: str = Field(min_length=2, max_length=160)
    department: str = ""
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)
    weights: JobWeightsInput = Field(
        default_factory=lambda: JobWeightsInput(skill=45, project=25, experience=15, education=15)
    )
    hard_gates_summary: str = ""
    redline_keywords: list[str] = Field(default_factory=list)


class ParseJdRequest(CamelModel):
    title: str = Field(default="", max_length=160)
    description: str = Field(min_length=4)


class ParseJdResponse(CamelModel):
    title: str
    capabilities: list[str] = Field(default_factory=list)
    weights: DimensionWeights
    hard_gates_summary: str = ""
    redline_keywords: list[str] = Field(default_factory=list)


class CandidateSummary(CamelModel):
    id: str
    masked_name: str
    school_plaintext: str
    ai_summary: str
    matched_skills: list[str] = Field(default_factory=list)
    ai_score: float
    override_score: float | None = None
    tier: RecommendationTier
    status_badge: StatusBadgeKind | None = None
    has_prompt_injection: bool = False
    knockout_failed: bool = False
    model_mode: Literal["1M", "3M"] = "1M"


class FunnelStats(CamelModel):
    total_count: int
    average_score: float | None = None
    recommended_count: int
    review_count: int
    rejected_count: int
    quarantined_count: int


class EvidenceQuote(CamelModel):
    id: str
    index: int
    text: str
    cross_page_fallback: bool | None = None


class RecommendReason(CamelModel):
    index: int
    text: str
    evidence_index: int
    cleared_by_verification: bool | None = None


class ResumeSection(CamelModel):
    period: str
    org: str
    description: str
    evidences: list[EvidenceQuote] = Field(default_factory=list)


class ModelDisagreement(CamelModel):
    model: str
    score: float


class CandidateDetail(CandidateSummary):
    education_plaintext: str
    dimension_scores: DimensionWeights
    recommend_reasons: list[RecommendReason] = Field(default_factory=list)
    risk_points: list[str] = Field(default_factory=list)
    sanitized_resume_sections: list[ResumeSection] = Field(default_factory=list)
    model_disagreements: list[ModelDisagreement] | None = None
    payload_sanitized_diff: str | None = None


class QuarantineDocument(CamelModel):
    id: str
    masked_filename: str
    reason_code: Literal["encrypted_pdf", "not_a_resume", "parse_error"]
    reason_text: str


class CandidateFeedResponse(CamelModel):
    job: JobProfile
    funnel: FunnelStats
    candidates: list[CandidateSummary] = Field(default_factory=list)
    quarantined: list[QuarantineDocument] = Field(default_factory=list)


class UnmaskedPiiPayload(CamelModel):
    candidate_id: str
    real_name: str
    phone: str
    email: str
    wechat: str | None = None
    qq: str | None = None
    homepage: str | None = None


class ScoreOverrideRequest(CamelModel):
    score: float = Field(ge=0, le=100)
    tier: RecommendationTier
    reason: str
    high_risk_acknowledged: bool = False
    expected_version: int | None = None

    @model_validator(mode="after")
    def validate_reason(self) -> "ScoreOverrideRequest":
        if len(self.reason.strip()) < 5:
            raise ValueError("人工校准理由不得少于 5 个有效字符")
        return self


class RecalculateWeightsRequest(CamelModel):
    weights: JobWeightsInput
    preserve_overrides: bool = True


class BatchQueueItem(CamelModel):
    item_id: str
    display_code: str
    original_filename: str | None = None
    stage: BatchMicroStage
    progress: int = Field(ge=0, le=100)
    conflict_target_candidate_id: str | None = None
    error_message: str | None = None


class BatchStatusResponse(CamelModel):
    batch_id: str
    items: list[BatchQueueItem] = Field(default_factory=list)


class ResolveConflictRequest(CamelModel):
    decision: Literal["overwrite_reassess", "keep_existing_skip"]


class SafetyPreviewRequest(CamelModel):
    sample_text: str = Field(min_length=1)
    redline_words: list[str] = Field(default_factory=list)
    custom_mask_words: list[str] = Field(default_factory=list)


class SafetyPreviewResult(CamelModel):
    annotated_text: str
    matched_redlines: list[str] = Field(default_factory=list)
    masked_tokens_count: int = 0


class SafetyRuleItem(CamelModel):
    id: str
    rule_track: Literal["privacy_mask", "risk_redline"]
    keyword: str
    enabled: bool = True
    note: str = ""
    created_at: str


class CreateSafetyRuleRequest(CamelModel):
    rule_track: Literal["privacy_mask", "risk_redline"]
    keyword: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=255)


class PiiAuditLogItem(CamelModel):
    id: int
    job_id: str
    candidate_code: str | None = None
    action: str
    role_mode: str
    view_epoch: int
    reason: str
    created_at: str


class ExportExcelRequest(CamelModel):
    candidate_ids: list[str] = Field(min_length=1)
    include_unmasked_pii: bool = False


class EvalGateMetric(CamelModel):
    label: str
    value: float
    threshold: str
    unit: str = "%"
    passed: bool


class EvalRunSnapshot(CamelModel):
    id: str
    prompt_version: str
    dataset_name: str
    providers: list[str] = Field(default_factory=list)
    gate_results: dict[str, EvalGateMetric] = Field(default_factory=dict)
    failed_samples: list[dict[str, str]] = Field(default_factory=list)
    overall_passed: bool
    created_at: str
