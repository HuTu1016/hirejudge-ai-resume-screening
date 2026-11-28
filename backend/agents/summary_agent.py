from typing import Any

from agents.llm_client import call_llm_json, is_llm_configured
from schemas.hirejudge import JobProfile


_SUMMARY_SYSTEM_PROMPT = """你是智筛(HireJudge)的 SummaryAgent（资深技术招聘官助手）。
请基于已经过代码级防伪核验的四维评分明细、原文引用锚点 [E1]..[En] 与风控信号，输出简洁、专业、可直接供 HR 复核的 JSON：
{
  "ai_summary": "一句高信息密度总结（<=65字，包含院校学历、核心技术亮点与综合判断）",
  "dimension_comments": {
    "skill": "结合具体命中技术与原文证据的一句话点评（末尾保留对应证据锚点如 [E1]）",
    "project": "结合项目落地与业务复杂度的一句话点评（末尾保留对应证据锚点）",
    "experience": "结合工作年限与职责演进的一句话点评（末尾保留对应证据锚点）",
    "education": "结合院校专业与岗位基线的一句话点评（末尾保留对应证据锚点）"
  },
  "interview_probes": ["针对简历薄弱点或项目指标的1条具体技术面试追问建议"]
}
严格要求：仅基于给定事实，严禁捏造未出现的公司、学历或数字；仅输出合法 JSON。"""


async def generate_explainable_summary(
    job: JobProfile,
    resume_meta: dict[str, Any],
    matching_result: dict[str, Any],
    risk_redline_hits: list[str],
) -> dict[str, Any]:
    """
    SummaryAgent：将四维证据核验明细、命中技能与风控信号合成为：
    1. 单句高密度 ai_summary（有真实 API Key 时由大模型深度提炼，无 Key 时确定性生成）；
    2. 带 [E1]..[En] 证据锚点的 recommend_reasons（严格保留已核验的 evidence_index）；
    3. 包含红线词、硬门槛、LLM 风险洞察、缺失技能及面试追问建议的 risk_points。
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

    llm_dim_comments: dict[str, str] = {}
    llm_probes: list[str] = []

    if is_llm_configured():
        evidence_lines = [
            f"- {item['dimension']}: {item['verified_score']}分 | 证据[E{item.get('evidence_index', 1)}]: "
            f"{item.get('evidence_quote', 'NONE')[:120]} | 初评: {item.get('reasoning', '')[:80]}"
            for item in breakdown
        ]
        user_prompt = (
            f"目标岗位：{job.title}（核心技能：{', '.join(job.capabilities)}）\n"
            f"候选人教育：{resume_meta.get('education_plaintext', school)} | 合并工龄：{exp_years:.1f} 年\n"
            f"最终综合分：{matching_result['ai_score']} 分（档位：{matching_result['tier']}）\n"
            f"命中技能：{', '.join(matched_skills) or '无'} | 缺失技能：{', '.join(missing_skills) or '无'}\n"
            f"已核验四维证据：\n" + "\n".join(evidence_lines)
        )
        llm_sum = await call_llm_json(
            system_prompt=_SUMMARY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )
        if isinstance(llm_sum, dict):
            cand_summary = str(llm_sum.get("ai_summary") or "").strip()
            if len(cand_summary) >= 12:
                ai_summary = cand_summary
            raw_comments = llm_sum.get("dimension_comments")
            if isinstance(raw_comments, dict):
                for k, v in raw_comments.items():
                    if isinstance(v, str) and v.strip():
                        llm_dim_comments[k.strip().lower()] = v.strip()
            raw_probes = llm_sum.get("interview_probes")
            if isinstance(raw_probes, list):
                llm_probes = [str(p).strip() for p in raw_probes if str(p).strip()][:2]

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
        llm_comment = llm_dim_comments.get(dim_key) or str(item.get("reasoning") or "").strip()

        if cleared:
            text = f"{label} ({score_val}分)：模型所引证据未通过原文子串核验，已由确定性防伪核验器强制归零拦截。"
        elif llm_comment:
            anchor = f"[E{ev_idx}]"
            suffix = "" if anchor in llm_comment else f" {anchor}"
            text = f"{label} ({score_val}分)：{llm_comment}{suffix}"
        elif dim_key == "skill":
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
    for rf in matching_result.get("llm_risk_flags", [])[:2]:
        if rf not in risk_points:
            risk_points.append(f"模型风险洞察：{rf}")
    if missing_skills:
        miss_str = "、".join(missing_skills[:4])
        risk_points.append(f"部分岗位要求技能在简历中未见显式证据支撑：{miss_str}，建议面试时追问实操深度。")
    for probe in llm_probes:
        risk_points.append(f"面试追问建议：{probe}")
    if not risk_points:
        risk_points.append("未命中任何风控红线或硬门槛淘汰项；建议面试时结合核心项目指标 [E1] 开展深度技术追问。")

    return {
        "ai_summary": ai_summary,
        "recommend_reasons": recommend_reasons,
        "risk_points": risk_points,
        "dimension_scores": dim_scores,
    }
