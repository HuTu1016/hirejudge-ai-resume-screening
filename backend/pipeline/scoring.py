from dataclasses import dataclass
import statistics
from typing import Literal

from schemas.hirejudge import RecommendationTier, StatusBadgeKind


@dataclass(frozen=True)
class FinalScoreResult:
    ai_score: float
    tier: RecommendationTier
    status_badge: StatusBadgeKind | None


@dataclass(frozen=True)
class JuryArbitrationResult:
    median_score: float
    spread: float
    jury_status: Literal["single", "consensus", "diverged", "partial", "failed"]
    status_badge: StatusBadgeKind | None
    disagreements: list[dict[str, float | str]]


def compute_final_screening_score(
    dimension_scores: dict[str, float],
    weights: dict[str, float | int],
    knockout_failed: bool = False,
    has_prompt_injection: bool = False,
) -> FinalScoreResult:
    """
    代码级确定性加权计分与硬门槛/安全锁裁决：
    1. 四维得分按岗位权重加权求和；
    2. 触发一票否决（knockout_failed=True）时，总分硬封顶 <= 50.0，强制分档为「不予推荐」；
    3. 触发提示词注入（has_prompt_injection=True）时，即便高分也强制锁定为「建议复核」，严禁自动进入「强烈推荐」。
    """
    w_skill = float(weights.get("skill", 45)) / 100.0
    w_project = float(weights.get("project", 25)) / 100.0
    w_exp = float(weights.get("experience", 15)) / 100.0
    w_edu = float(weights.get("education", 15)) / 100.0

    raw_weighted = (
        float(dimension_scores.get("skill", 0.0)) * w_skill
        + float(dimension_scores.get("project", 0.0)) * w_project
        + float(dimension_scores.get("experience", 0.0)) * w_exp
        + float(dimension_scores.get("education", 0.0)) * w_edu
    )
    raw_weighted = max(0.0, min(100.0, raw_weighted))

    if knockout_failed:
        capped = round(min(raw_weighted, 50.0), 2)
        return FinalScoreResult(
            ai_score=capped,
            tier="不予推荐",
            status_badge="knockout_failed",
        )

    final_score = round(raw_weighted, 2)

    if has_prompt_injection:
        locked_tier: RecommendationTier = "建议复核" if final_score >= 60.0 else "不予推荐"
        return FinalScoreResult(
            ai_score=final_score,
            tier=locked_tier,
            status_badge="prompt_injection",
        )

    if final_score >= 80.0:
        tier: RecommendationTier = "强烈推荐"
    elif final_score >= 60.0:
        tier = "建议复核"
    else:
        tier = "不予推荐"

    return FinalScoreResult(
        ai_score=final_score,
        tier=tier,
        status_badge=None,
    )


def arbitrate_three_models(
    model_outputs: list[dict[str, float | str]],
) -> JuryArbitrationResult:
    """
    三模型盲评中位数仲裁与分歧检测（spread > 12.0 触发 model_divergence 告警徽章）。
    """
    valid = [
        {"model": str(item["model"]), "score": round(float(item["score"]), 2)}
        for item in model_outputs
        if "model" in item and "score" in item
    ]
    if not valid:
        return JuryArbitrationResult(
            median_score=0.0,
            spread=0.0,
            jury_status="failed",
            status_badge=None,
            disagreements=[],
        )

    scores = [float(v["score"]) for v in valid]
    med = round(float(statistics.median(scores)), 2)
    spread = round(max(scores) - min(scores), 2)

    if len(valid) == 1:
        return JuryArbitrationResult(
            median_score=med,
            spread=0.0,
            jury_status="single",
            status_badge=None,
            disagreements=valid,
        )

    if spread > 12.0:
        return JuryArbitrationResult(
            median_score=med,
            spread=spread,
            jury_status="diverged",
            status_badge="model_divergence",
            disagreements=valid,
        )

    return JuryArbitrationResult(
        median_score=med,
        spread=spread,
        jury_status="consensus" if len(valid) >= 3 else "partial",
        status_badge=None,
        disagreements=valid,
    )
