from typing import Any

from agents.interview_agent import generate_p0_interview_questions
from agents.llm_client import call_llm_json, is_llm_configured
from schemas.hirejudge import JobProfile


_SUMMARY_SYSTEM_PROMPT = """你是智筛(HireJudge)的人才评估摘要专家（覆盖研发、产品、设计、运营、市场销售、财务审计、法务、人力资源、行政、供应链、医疗、教育等所有企业岗位）。
请基于已核验的四维评分明细、原文依据编号 [依据1]..[依据n] 与风控信号，使用契合【目标岗位行业与职能】的正式专业中文，输出简洁、客观、可直接供 HR 与用人部门复核的 JSON：
{
  "ai_summary": "一句高信息密度总结（<=65字，包含教育/资历背景、贴合该岗位的核心能力或业绩亮点及综合判断）",
  "dimension_comments": {
    "skill": "结合该岗位命中的核心能力/专业资质与原文依据的一句话点评（末尾保留对应来源编号如 [依据1]）",
    "project": "结合代表项目、业务业绩或实操成果的一句话点评（末尾保留对应来源编号）",
    "experience": "结合工作年限、行业背景与职责演进的一句话点评（末尾保留对应来源编号）",
    "education": "结合院校专业与岗位学历基线的一句话点评（末尾保留对应来源编号）"
  },
  "interview_probes": ["针对简历薄弱点或核心业绩/项目指标的1条贴合该职能的实操面试追问建议"]
}
严格要求：
1. 必须随目标岗位自动切换专业视角（如技术岗问架构代码、销售岗问转化与大客户打单、财务岗问合并准则与税务内控、产品岗问指标增长与取舍、HR/法务问实务合规），严禁对非技术岗生硬套用“技术栈/研发”词汇；
2. 仅基于给定事实，严禁捏造未出现的公司、学历或数字；仅输出合法 JSON；
3. 所有输出文本（ai_summary、dimension_comments、interview_probes）严禁使用任何表情符号（Emoji）、图标符号或颜文字，不使用 [E1]、CAND-001、Gap 等晦涩缩写，保持正式、清晰的书面表达。"""


async def generate_explainable_summary(
    job: JobProfile,
    resume_meta: dict[str, Any],
    matching_result: dict[str, Any],
    risk_redline_hits: list[str],
    sanitized_text: str = "",
) -> dict[str, Any]:
    """
    SummaryAgent（全行业通用）：将四维证据核验明细、命中能力与风控信号合成为：
    1. 单句高密度 ai_summary（有真实 API Key 时由大模型按岗位职能深度提炼，无 Key 时确定性生成）；
    2. 带 [E1]..[En] 证据锚点的 recommend_reasons（严格保留已核验的 evidence_index）；
    3. 包含红线词、硬门槛、LLM 风险洞察、缺失能力及贴合该岗位的面试追问建议的 risk_points。
    """
    matched_skills: list[str] = matching_result.get("matched_skills", [])
    missing_skills: list[str] = matching_result.get("missing_skills", [])
    dim_scores: dict[str, float] = matching_result.get("dimension_scores", {})
    breakdown: list[dict[str, Any]] = matching_result.get("dimension_breakdown", [])
    exp_years = float(resume_meta.get("experience_years", 0.0))
    school = resume_meta.get("school_plaintext", "未注明院校")
    degree = resume_meta.get("degree", "未注明学历")

    top_matched = " / ".join(matched_skills[:4]) if matched_skills else "岗位通用基础能力"
    exp_phrase = f"{exp_years:.1f} 年相关岗位经验" if exp_years > 0 else "具备相关岗位实践经历"
    ai_summary = f"{school}{degree}背景，{exp_phrase}，核心命中 {top_matched}（综合评分 {matching_result['ai_score']} 分）。"

    llm_dim_comments: dict[str, str] = {}
    llm_probes: list[str] = []

    if is_llm_configured():
        evidence_lines = [
            f"- {item['dimension']}: {item['verified_score']}分 | 原文依据[依据{item.get('evidence_index', 1)}]: "
            f"{item.get('evidence_quote', 'NONE')[:120]} | 初评: {item.get('reasoning', '')[:80]}"
            for item in breakdown
        ]
        user_prompt = (
            f"目标岗位：{job.title}（核心能力要求：{', '.join(job.capabilities)}）\n"
            f"候选人教育：{resume_meta.get('education_plaintext', school)} | 合并工龄：{exp_years:.1f} 年\n"
            f"最终综合分：{matching_result['ai_score']} 分（档位：{matching_result['tier']}）\n"
            f"命中能力：{', '.join(matched_skills) or '无'} | 缺失能力：{', '.join(missing_skills) or '无'}\n"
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
        "skill": "专业能力与资质匹配",
        "project": "项目与业务业绩表现",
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
            anchor = f"[依据{ev_idx}]"
            legacy_anchor = f"[E{ev_idx}]"
            clean_comment = llm_comment.replace(legacy_anchor, anchor)
            suffix = "" if anchor in clean_comment else f" {anchor}"
            text = f"{label} ({score_val}分)：{clean_comment}{suffix}"
        elif dim_key == "skill":
            text = f"{label} ({score_val}分)：命中岗位核心要求 {top_matched}，与简历原文依据 [依据{ev_idx}] 高度吻合。"
        elif dim_key == "project":
            text = f"{label} ({score_val}分)：具备与「{job.title}」直接相关的项目推进与业绩沉淀 [依据{ev_idx}]。"
        elif dim_key == "experience":
            text = f"{label} ({score_val}分)：累计去重工龄约 {exp_years:.1f} 年，历任职责演进清晰 [依据{ev_idx}]。"
        else:
            text = f"{label} ({score_val}分)：{resume_meta.get('education_plaintext', school)}，满足岗位教育与专业基线 [依据{ev_idx}]。"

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
        risk_points.append(f"部分岗位要求能力在简历中未见显式证据支撑：{miss_str}，建议面试时追问实操深度。")
    for probe in llm_probes:
        risk_points.append(f"面试追问建议：{probe}")
    if not risk_points:
        risk_points.append("未命中风控红线或硬门槛淘汰项；建议面试时结合核心业绩与项目原文 [依据1] 开展深度实务追问。")

    interview_questions = await generate_p0_interview_questions(
        job=job,
        sanitized_text=sanitized_text or "\n".join(str(s.get("description") or "") for s in resume_meta.get("sections", [])),
        sections=resume_meta.get("sections", []),
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        risk_points=risk_points,
        force_llm=False,  # 批处理主链路默认零额外延迟生成确定性锚定5题，支持抽屉内一键触发 LLM 深度刷新
    )

    return {
        "ai_summary": ai_summary,
        "recommend_reasons": recommend_reasons,
        "risk_points": risk_points,
        "dimension_scores": dim_scores,
        "interview_questions": interview_questions,
    }
