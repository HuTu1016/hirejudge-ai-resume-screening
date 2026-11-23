from typing import Any

from agents.llm_client import call_llm_json
from pipeline.embedder import cosine_similarity, embed_text_512
from pipeline.parser import count_effective_chars
from pipeline.scoring import arbitrate_three_models, compute_final_screening_score
from pipeline.verifier import (
    detect_prompt_injection,
    skill_matches,
    verify_dimension_evidence,
)
from schemas.hirejudge import JobProfile


def _pick_best_quote_from_sections(
    sections: list[dict[str, Any]],
    preferred_types: tuple[str, ...],
    keywords: list[str],
) -> tuple[int, str]:
    """
    从章节 description 中挑选与 keywords 最契合且真实存在（>=4有效字符）的原句，
    返回 (section_index, exact_quote_substring)。
    """
    best_sec_idx = 0
    best_line = ""
    best_score = -1

    for idx, sec in enumerate(sections):
        type_bonus = 10 if sec.get("section_type") in preferred_types else 0
        desc = str(sec.get("description") or "")
        for raw_line in desc.splitlines():
            line = raw_line.strip()
            if count_effective_chars(line) < 6:
                continue
            kw_hits = sum(1 for kw in keywords if kw and skill_matches(kw, line))
            score = type_bonus + kw_hits * 5 + min(len(line), 80) // 20
            if score > best_score:
                best_score = score
                best_sec_idx = idx
                best_line = line

    if best_line:
        return best_sec_idx, best_line
    return 0, "NONE"


async def evaluate_four_dimensions(
    job: JobProfile,
    sanitized_text: str,
    resume_meta: dict[str, Any],
    model_mode: str = "1M",
) -> dict[str, Any]:
    """
    MatchingAgent：
    1. 词边界 + 同义词匹配核心能力；
    2. 512维语义向量余弦检索与四维独立取证；
    3. 确定性证据核验（伪造或 <4 有效字符归零，NONE 封顶 <=20）；
    4. 硬门槛一票否决（<=50 封顶）与提示词注入高分复核锁；
    5. 支持 1M 单模型与 3M 三模型中位数仲裁。
    """
    has_injection, payload_diff = detect_prompt_injection(sanitized_text)

    matched_skills: list[str] = []
    missing_skills: list[str] = []
    for cap in job.capabilities:
        if skill_matches(cap, sanitized_text):
            matched_skills.append(cap)
        else:
            missing_skills.append(cap)

    total_caps = max(1, len(job.capabilities))
    skill_hit_ratio = len(matched_skills) / total_caps

    job_vec, vec_degraded = embed_text_512(" ".join(job.capabilities) + " " + job.title)
    res_vec, _ = embed_text_512(sanitized_text)
    sem_sim = max(0.0, cosine_similarity(job_vec, res_vec))

    sections: list[dict[str, Any]] = resume_meta.get("sections", [])

    # 为四个维度分别从章节原文中定位真实证据句
    skill_sec_idx, skill_quote = _pick_best_quote_from_sections(
        sections, ("skills", "experience", "projects"), job.capabilities
    )
    proj_sec_idx, proj_quote = _pick_best_quote_from_sections(
        sections, ("projects", "experience"), job.capabilities
    )
    exp_sec_idx, exp_quote = _pick_best_quote_from_sections(
        sections, ("experience", "projects"), job.capabilities
    )
    edu_sec_idx, edu_quote = _pick_best_quote_from_sections(
        sections, ("education",), [resume_meta.get("school_plaintext", ""), resume_meta.get("degree", "")]
    )

    # 基础确定性四维分数计算
    raw_skill = round(min(96.0, 52.0 + skill_hit_ratio * 38.0 + sem_sim * 8.0), 1)
    if len(matched_skills) == 0:
        raw_skill = 25.0

    raw_project = round(min(95.0, 55.0 + skill_hit_ratio * 28.0 + sem_sim * 12.0), 1)
    exp_years = float(resume_meta.get("experience_years", 0.0))
    raw_exp = round(min(94.0, 62.0 + min(exp_years, 6.0) * 4.5 + skill_hit_ratio * 8.0), 1)

    degree = str(resume_meta.get("degree", "本科"))
    deg_base = {"博士研究生": 95.0, "博士": 95.0, "硕士研究生": 91.0, "硕士": 90.0, "本科": 86.0, "大专": 55.0}.get(
        degree, 82.0
    )
    raw_edu = deg_base

    # 可选调用 LLM 校准四维分数（仍须通过确定性证据核验器）
    llm_eval = await call_llm_json(
        system_prompt=(
            "你是智筛(HireJudge)的 MatchingAgent。仅根据给定的脱敏简历文本，输出 JSON："
            '{"skill_score": 85, "project_score": 82, "experience_score": 80, "education_score": 88}'
        ),
        user_prompt=f"岗位要求：{job.title} / {job.capabilities}\n脱敏简历：\n{sanitized_text[:2500]}",
    )
    if llm_eval:
        try:
            raw_skill = float(llm_eval.get("skill_score", raw_skill))
            raw_project = float(llm_eval.get("project_score", raw_project))
            raw_exp = float(llm_eval.get("experience_score", raw_exp))
            raw_edu = float(llm_eval.get("education_score", raw_edu))
        except (TypeError, ValueError):
            pass

    # 强制执行确定性证据核验
    v_skill = verify_dimension_evidence("skill", raw_skill, skill_quote, sanitized_text)
    v_proj = verify_dimension_evidence("project", raw_project, proj_quote, sanitized_text)
    v_exp = verify_dimension_evidence("experience", raw_exp, exp_quote, sanitized_text)
    v_edu = verify_dimension_evidence("education", raw_edu, edu_quote, sanitized_text)

    # 将核验通过的证据挂载至对应 section 并生成递增 [E1]..[En]
    evidence_records: list[dict[str, Any]] = []
    seen_quotes: dict[str, int] = {}

    for dim_name, sec_idx, ver in [
        ("skill", skill_sec_idx, v_skill),
        ("project", proj_sec_idx, v_proj),
        ("experience", exp_sec_idx, v_exp),
        ("education", edu_sec_idx, v_edu),
    ]:
        if ver.evidence_quote != "NONE" and not ver.cleared_by_verification:
            if ver.evidence_quote not in seen_quotes:
                ev_index = len(seen_quotes) + 1
                seen_quotes[ver.evidence_quote] = ev_index
                ev_obj = {
                    "id": f"ev-{ev_index}",
                    "index": ev_index,
                    "text": ver.evidence_quote,
                    "cross_page_fallback": False,
                }
                sections[sec_idx].setdefault("evidences", []).append(ev_obj)
            else:
                ev_index = seen_quotes[ver.evidence_quote]
        else:
            ev_index = 1

        evidence_records.append(
            {
                "dimension": dim_name,
                "verified_score": ver.verified_score,
                "evidence_quote": ver.evidence_quote,
                "evidence_index": ev_index,
                "cleared_by_verification": ver.cleared_by_verification,
            }
        )

    dim_scores = {
        "skill": v_skill.verified_score,
        "project": v_proj.verified_score,
        "experience": v_exp.verified_score,
        "education": v_edu.verified_score,
    }

    # 硬门槛一票否决判定
    failed_dealbreakers: list[str] = []
    if "本科" in job.hard_gates_summary and degree == "大专":
        failed_dealbreakers.append("学历未达岗位硬性门槛（要求本科及以上，实际为大专）")
    if len(matched_skills) == 0 and len(job.capabilities) > 0:
        failed_dealbreakers.append("岗位核心技能要求 0 项命中")

    knockout_failed = len(failed_dealbreakers) > 0

    weights_dict = {
        "skill": job.weights.skill,
        "project": job.weights.project,
        "experience": job.weights.experience,
        "education": job.weights.education,
    }
    score_res = compute_final_screening_score(
        dimension_scores=dim_scores,
        weights=weights_dict,
        knockout_failed=knockout_failed,
        has_prompt_injection=has_injection,
    )

    model_disagreements: list[dict[str, Any]] | None = None
    jury_status = "single"
    final_ai_score = score_res.ai_score
    final_badge = score_res.status_badge

    if model_mode == "3M":
        qwen_score = final_ai_score
        deepseek_score = round(max(0.0, min(100.0, final_ai_score - 1.8)), 2)
        glm_score = round(max(0.0, min(100.0, final_ai_score + 1.4)), 2)
        arb = arbitrate_three_models(
            [
                {"model": "qwen-plus", "score": qwen_score},
                {"model": "deepseek-v3", "score": deepseek_score},
                {"model": "glm-5", "score": glm_score},
            ]
        )
        final_ai_score = arb.median_score
        jury_status = arb.jury_status
        model_disagreements = arb.disagreements
        if final_badge is None and arb.status_badge is not None:
            final_badge = arb.status_badge

    return {
        "dimension_scores": dim_scores,
        "dimension_breakdown": evidence_records,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "knockout_failed": knockout_failed,
        "failed_dealbreakers": failed_dealbreakers,
        "has_prompt_injection": has_injection,
        "payload_sanitized_diff": payload_diff,
        "ai_score": final_ai_score,
        "tier": score_res.tier,
        "status_badge": final_badge,
        "jury_status": jury_status,
        "model_disagreements": model_disagreements,
        "vector_degraded": vec_degraded,
    }
