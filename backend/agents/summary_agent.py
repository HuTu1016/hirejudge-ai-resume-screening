from typing import Any

from schemas.hirejudge import JobProfile


def generate_explainable_summary(
    job: JobProfile,
    resume_meta: dict[str, Any],
    matching_result: dict[str, Any],
    risk_redline_hits: list[str],
) -> dict[str, Any]:
    """
    SummaryAgent：将四维证据核验明细、命中技能与风控信号合成为：
    1. 单句高密度 ai_summary；
    2. 带 [E1]..[En] 证据锚点的 recommend_reasons；
    3. 包含红线词、硬门槛未达标、缺失技能及越狱告警的 risk_points。
    """
    matched_skills: list[str] = matching_result.get("matched_skills", [])
    missing_skills: list[str] = matching_result.get("missing_skills", [])
    dim_scores: dict[str, float] = matching_result.get("dimension_scores", {})
    breakdown: list[dict[str, Any]] = matching_result.get("dimension_breakdown", [])
    exp_years = float(resume_meta.get("experience_years", 0.0))
    school = resume_meta.get("school_plaintext", "未注明院校")
    degree = resume_meta.get("degree", "本科")

    top_matched = " / ".join(matched_skills[:4]) if matched_skills else "通用开发基础"
    exp_phrase = f"{exp_years:.1f} 年相关研发经验" if exp_years > 0 else "具备相关项目实践经历"
    ai_summary = f"{school}{degree}背景，{exp_phrase}，核心命中 {top_matched}（综合评分 {matching_result['ai_score']} 分）。"

    dim_labels = {
        "skill": "专业技能匹配度",
        "project": "项目经历相关性",
        "experience": "工作资历与职责深度",
        "education": "教育背景与专业契合度",
    }

    recommend_reasons: list[dict[str, Any]] = []
    for idx, item in enumerate(breakdown, start=1):
        dim_key = item["dimension"]
        label = dim_labels.get(dim_key, dim_key)
        score_val = item["verified_score"]
        ev_idx = int(item.get("evidence_index", 1))
        cleared = bool(item.get("cleared_by_verification", False))

        if dim_key == "skill":
            text = f"{label} ({score_val}分)：命中岗位核心技术栈 {top_matched}，与脱敏原文证据 [E{ev_idx}] 高度吻合。"
        elif dim_key == "project":
            text = f"{label} ({score_val}分)：具备与「{job.title}」直接相关的工程架构与业务落地沉淀 [E{ev_idx}]。"
        elif dim_key == "experience":
            text = f"{label} ({score_val}分)：累计去重工龄约 {exp_years:.1f} 年，历任职责演进清晰 [E{ev_idx}]。"
        else:
            text = f"{label} ({score_val}分)：{resume_meta.get('education_plaintext', school)}，满足岗位学术与专业基线 [E{ev_idx}]。"

        recommend_reasons.append(
            {
                "index": idx,
                "text": text,
                "evidence_index": ev_idx,
                "cleared_by_verification": cleared,
            }
        )

    risk_points: list[str] = []
    for rl in risk_redline_hits:
        risk_points.append(f"触发风控红线词预警：简历原文包含「{rl}」，请 HR 在复核与背调阶段重点核实。")
    for db_msg in matching_result.get("failed_dealbreakers", []):
        risk_points.append(f"一票否决硬门槛未达标：{db_msg}（总分已按规则封顶 ≤50 分）。")
    if matching_result.get("has_prompt_injection"):
        risk_points.append("检测到疑似提示词注入/越狱指令，系统已自动剥离危险载荷并将推荐档位强制锁定为「建议复核」。")
    if missing_skills:
        miss_str = "、".join(missing_skills[:4])
        risk_points.append(f"部分岗位要求技能在简历中未见显式证据支撑：{miss_str}，建议面试时追问实操深度。")
    if not risk_points:
        risk_points.append("未命中任何风控红线或硬门槛淘汰项；建议面试时结合核心项目指标 [E1] 开展深度技术追问。")

    return {
        "ai_summary": ai_summary,
        "recommend_reasons": recommend_reasons,
        "risk_points": risk_points,
        "dimension_scores": dim_scores,
    }
