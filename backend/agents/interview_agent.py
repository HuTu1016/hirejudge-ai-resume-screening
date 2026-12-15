"""
AI 深度 P0 级面试题生成引擎（全行业全职能自适应）：
基于脱敏简历原文、岗位核心能力要求、已核验亮点与缺失能力 Gap，
生成 5 道结构化多维度 P0 级必问面试题（专业深度 / 项目拆解 / 边界风控 / 业绩量化 / 疑点追问），
每题均包含简历事实锚点、2 条递进追问与面试官评分参考。
"""

import re
from typing import Any

from agents.llm_client import call_llm_json, is_llm_configured
from schemas.hirejudge import JobProfile

_DIMENSION_SPECS: list[tuple[str, str]] = [
    ("core_skill", "专业技能与底层深度"),
    ("project_deep_dive", "核心项目真实性拆解"),
    ("architecture_boundary", "复杂场景与边界风控"),
    ("quantified_impact", "业务成果与量化归因"),
    ("gap_and_risk", "岗位差距与简历疑点"),
]

_INTERVIEW_SYSTEM_PROMPT = """你是智筛(HireJudge)的首席面试官出题专家，精通全行业所有企业职能（研发架构、产品运营、B2B/B2C销售、财务审计、企业法务、人力资源、供应链等）。
请严格基于提供的【目标岗位】、【候选人脱敏简历原文】、【命中与缺失能力】与【风控提示】，输出严格 5 道核心必问深度面试题，覆盖以下 5 个固定维度（每个维度恰好 1 题）：
1. core_skill（专业技能与底层深度）：针对简历明确提到的核心专业技能/工具/方法论，考察底层原理与高阶实务，拒绝表面概念题；
2. project_deep_dive（核心项目真实性拆解）：锚定简历中的具体项目/业务案例，剥离团队光环追问候选人本人的核心决策与难点攻克；
3. architecture_boundary（复杂场景与边界风控）：结合简历项目场景设定高并发/极端故障/业务合规/大单丢单等边界压测情境；
4. quantified_impact（业务成果与量化归因）：针对简历中的数据指标/业绩成果，核验口径真实性、复盘投入产出与可复用方法；
5. gap_and_risk（岗位差距与简历疑点）：直击岗位必需要求但简历证据不足的能力缺口，或时间线/红线/越狱等风控疑点。

必须严格输出合法 JSON：
{
  "questions": [
    {
      "dimension": "core_skill",
      "question": "紧扣简历具体项目或技能的高质量核心提问（禁止空泛套话）",
      "target_evidence": "引用简历中触发本问题的具体经历或技能事实（<=60字）",
      "follow_ups": ["递进追问1（防背模板）", "递进追问2（压测边界）"],
      "evaluation_rubric": "高分信号：...；风险红旗：..."
    }
  ]
}

铁律：
1. 必须随目标岗位自动切换专业话术（非技术岗绝不生硬套用代码/架构词汇）；
2. 严禁虚构简历中未出现的公司名、项目名或数字；
3. 输出恰好 5 道题，每题 2 条 follow_ups，全部使用中文；
4. 严禁在题目、追问、证据锚点或评分标准中使用任何表情符号（Emoji）、图标符号或颜文字，不使用 P0、Gap、CAND-001 等晦涩内部缩写，保持正式、严谨的专业书面语。"""


def _extract_project_snippet(sanitized_text: str, sections: list[dict[str, Any]]) -> str:
    """从脱敏简历章节或全文中提取最具代表性的一句项目/业绩事实作为出题锚点。"""
    for sec in sections:
        desc = str(sec.get("description") or "").strip()
        org = str(sec.get("org") or "").strip()
        for line in desc.splitlines():
            clean = re.sub(r"\s+", " ", line).strip(" -•·")
            if len(clean) >= 16:
                prefix = f"{org}：" if org and org not in clean else ""
                return f"{prefix}{clean}"[:68]
    for line in (sanitized_text or "").splitlines():
        clean = re.sub(r"\s+", " ", line).strip(" -•·")
        if len(clean) >= 16 and not clean.startswith("<"):
            return clean[:68]
    return "简历所述核心业务与项目履历"


def _extract_metric_snippet(sanitized_text: str) -> str:
    """提取简历中带数字/百分比/金额/延迟等量化成果的句子片段。"""
    for line in (sanitized_text or "").splitlines():
        clean = re.sub(r"\s+", " ", line).strip(" -•·")
        if len(clean) >= 10 and re.search(r"(\d+(?:\.\d+)?\s*(?:%|倍|万|亿|ms|秒|天|人|单|QPS|TPS))", clean, re.I):
            return clean[:68]
    return ""


def _build_deterministic_p0_questions(
    *,
    job: JobProfile,
    sanitized_text: str,
    sections: list[dict[str, Any]],
    matched_skills: list[str],
    missing_skills: list[str],
    risk_points: list[str],
) -> list[dict[str, Any]]:
    """当未配置云端 LLM 或调用降级时，基于简历真实技能与项目片段确定性生成 5 道多维度 P0 题。"""
    primary_skill = matched_skills[0] if matched_skills else (job.capabilities[0] if job.capabilities else job.title)
    secondary_skill = matched_skills[1] if len(matched_skills) > 1 else (
        job.capabilities[1] if len(job.capabilities) > 1 else "核心业务协同"
    )
    proj_snippet = _extract_project_snippet(sanitized_text, sections)
    metric_snippet = _extract_metric_snippet(sanitized_text)
    gap_target = "、".join(missing_skills[:2]) if missing_skills else (
        job.hard_gates_summary[:36] if job.hard_gates_summary else f"「{job.title}」高阶复杂场景落地"
    )
    risk_hint = risk_points[0][:56] if risk_points else f"岗位要求中未在简历显式展开的「{gap_target}」实操深度"

    return [
        {
            "id": "P0-1",
            "priority": "P0",
            "dimension": "core_skill",
            "dimension_label": "专业技能与底层深度",
            "question": f"你在简历中重点体现了「{primary_skill}」能力，请结合「{job.title}」的真实工作场景，深入拆解你在该领域踩过最深的一次坑、根因是什么以及最终如何体系化根治？",
            "target_evidence": f"简历命中岗位核心能力：{primary_skill}" + (f" / {secondary_skill}" if secondary_skill else ""),
            "follow_ups": [
                f"如果方案需要在成本或交付周期压缩一半的情况下重做，你在「{primary_skill}」上会做哪些关键取舍？",
                "当时是否对比过至少两种备选方案？最终放弃备选方案的量化依据是什么？",
            ],
            "evaluation_rubric": "高分信号：能清晰讲出底层机理、量化取舍与可沉淀标准；风险红旗：仅停留在名词堆砌或把团队通用做法说成个人经验。",
        },
        {
            "id": "P0-2",
            "priority": "P0",
            "dimension": "project_deep_dive",
            "dimension_label": "核心项目真实性拆解",
            "question": f"聚焦你简历中提到的经历「{proj_snippet}」：该项目总共有多少人参与？你在其中独立拍板的关键决策是什么，如果把你从项目中抽离，哪个环节会直接受阻？",
            "target_evidence": proj_snippet,
            "follow_ups": [
                "项目推进过程中与上下游团队发生的最大分歧是什么？你通过什么数据或机制促成对齐？",
                "请具体还原上线/交付前 48 小时内发生的真实细节与应急调整动作。",
            ],
            "evaluation_rubric": "高分信号：角色边界清晰、细节连贯且能自洽还原困难瞬间；风险红旗：频繁使用“我们做了”回避个人职责或细节前后矛盾。",
        },
        {
            "id": "P0-3",
            "priority": "P0",
            "dimension": "architecture_boundary",
            "dimension_label": "复杂场景与边界风控",
            "question": f"结合「{job.title}」的高压业务场景：如果「{proj_snippet[:32]}」面临规模暴增 5 倍、关键依赖突发失效或合规红线突发变更，你会如何设计前置预防、降级止损与事后复盘机制？",
            "target_evidence": f"目标岗位「{job.title}」核心稳定性与风控要求",
            "follow_ups": [
                "你如何界定哪些风险必须事前强拦截，哪些风险可以允许事后补偿？",
                "在资源有限的前提下，第一步 24 小时内你优先保哪项核心指标？",
            ],
            "evaluation_rubric": "高分信号：具备系统化容错思维、优先级清晰且有落地监测指标；风险红旗：只谈理想流程、缺乏极端异常止损意识。",
        },
        {
            "id": "P0-4",
            "priority": "P0",
            "dimension": "quantified_impact",
            "dimension_label": "业务成果与量化归因",
            "question": (
                f"简历中提到「{metric_snippet}」，请拆解该成果的基线数据、统计口径与归因比例：其中有多少直接来自你的策略/改造，有多少来自外部流量或周期红利？"
                if metric_snippet
                else f"回顾你过往最具代表性的产出，请你用可核验的量化指标说明它为公司带来了多少效率提升、成本下降或业绩增长，以及指标统计口径是如何定义的？"
            ),
            "target_evidence": metric_snippet or "简历成果量化归因核验（当前简历量化数据较少，需面试深挖口径）",
            "follow_ups": [
                "该成果在 3~6 个月后是否依然保持正向趋势，有没有出现过指标回落？",
                "如果入职我司担任本岗位，你预计前 90 天可以通过哪 2 个抓手复制类似结果？",
            ],
            "evaluation_rubric": "高分信号：数据口径严谨、能诚实区分个人贡献与环境因素；风险红旗：数据经不起追问、把团队总盘子说成个人业绩。",
        },
        {
            "id": "P0-5",
            "priority": "P0",
            "dimension": "gap_and_risk",
            "dimension_label": "岗位差距与简历疑点",
            "question": f"对照本岗位要求，我们在简历中注意到「{gap_target}」或相关环节的直接实操证据偏少。请谈谈你过往最接近的相关经验，以及若接手该职责你计划如何在入职前 30 天快速补齐？",
            "target_evidence": risk_hint,
            "follow_ups": [
                "针对这一薄弱环节，你过往有没有独立从 0 到 1 学习新领域并拿到结果的先例？",
                "在团队配合中，你希望面试官/主管在前 1 个月为你提供哪类关键信息或支持？",
            ],
            "evaluation_rubric": "高分信号：客观坦诚自身边界、学习迁移路径具体可执行；风险红旗：强行吹嘘未做过的领域或回避明显简历疑点。",
        },
    ]


async def generate_p0_interview_questions(
    *,
    job: JobProfile,
    sanitized_text: str,
    sections: list[dict[str, Any]],
    matched_skills: list[str],
    missing_skills: list[str],
    risk_points: list[str],
    force_llm: bool = True,
) -> list[dict[str, Any]]:
    """
    为指定候选人生成 5 道多维度 P0 级针对性面试提问：
    - 配置有效云端 LLM 时调用大模型深度定制，自动对齐 5 个固定维度并校验输出完整性；
    - 未配置 LLM 或单次调用失败时，自动无缝回退到基于简历真实技能与项目片段的确定性 5 题引擎。
    """
    fallback_questions = _build_deterministic_p0_questions(
        job=job,
        sanitized_text=sanitized_text,
        sections=sections,
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        risk_points=risk_points,
    )
    if not force_llm or not is_llm_configured():
        return fallback_questions

    user_prompt = (
        f"【目标岗位】：{job.title}\n"
        f"【岗位核心能力】：{', '.join(job.capabilities) or '通用综合能力'}\n"
        f"【岗位硬门槛】：{job.hard_gates_summary or '无'}\n"
        f"【已命中能力】：{', '.join(matched_skills) or '无'}\n"
        f"【缺失能力缺口】：{', '.join(missing_skills) or '无'}\n"
        f"【已有风险提示】：{'；'.join(risk_points[:3]) or '无'}\n"
        f"【候选人脱敏简历原文（节选）】：\n{(sanitized_text or '')[:2600]}"
    )

    llm_data = await call_llm_json(
        system_prompt=_INTERVIEW_SYSTEM_PROMPT,
        user_prompt=user_prompt,
    )
    if not isinstance(llm_data, dict) or not isinstance(llm_data.get("questions"), list):
        return fallback_questions

    label_map = dict(_DIMENSION_SPECS)
    fallback_by_dim = {item["dimension"]: item for item in fallback_questions}
    parsed_by_dim: dict[str, dict[str, Any]] = {}

    for raw in llm_data["questions"]:
        if not isinstance(raw, dict):
            continue
        dim = str(raw.get("dimension") or "").strip().lower()
        q_text = str(raw.get("question") or "").strip()
        if dim not in label_map or len(q_text) < 10 or dim in parsed_by_dim:
            continue
        raw_fups = raw.get("follow_ups")
        follow_ups = (
            [str(x).strip() for x in raw_fups if str(x).strip()][:2]
            if isinstance(raw_fups, list)
            else []
        )
        if len(follow_ups) < 2:
            follow_ups = (follow_ups + fallback_by_dim[dim]["follow_ups"])[:2]

        target_ev = str(raw.get("target_evidence") or "").strip() or fallback_by_dim[dim]["target_evidence"]
        rubric = str(raw.get("evaluation_rubric") or "").strip() or fallback_by_dim[dim]["evaluation_rubric"]
        parsed_by_dim[dim] = {
            "dimension": dim,
            "dimension_label": label_map[dim],
            "question": q_text,
            "target_evidence": target_ev[:120],
            "follow_ups": follow_ups,
            "evaluation_rubric": rubric[:220],
        }

    # 按 5 个标准维度固定顺序拼装，缺失维度自动以确定性锚定题补齐，确保恒定返回 5 道 P0 题
    ordered: list[dict[str, Any]] = []
    for idx, (dim_key, _dim_label) in enumerate(_DIMENSION_SPECS, start=1):
        chosen = parsed_by_dim.get(dim_key) or fallback_by_dim[dim_key]
        ordered.append(
            {
                "id": f"P0-{idx}",
                "priority": "P0",
                "dimension": dim_key,
                "dimension_label": label_map[dim_key],
                "question": chosen["question"],
                "target_evidence": chosen["target_evidence"],
                "follow_ups": chosen["follow_ups"],
                "evaluation_rubric": chosen["evaluation_rubric"],
            }
        )
    return ordered
