"""
学习工坊 · AI 举一反三辅导引擎（Study Coach）：
- 所有大模型交互均自动注入用户在高瑞杰工作台配置的 ME.md 个人宪章、study 场景规则包与个人习惯记忆；
- 核心能力：
  1. 10 秒定制化学习路线生成（3~7 个有序知识关卡，精准绑定左屏原文锚点与页码）
  2. 费曼讲给 AI 听（评估大白话复述、标出黑话依赖与逻辑断层、回指原文补漏）
  3. 一题三变 · 举一反三工坊（换场景迁移 + 极限边界反例 + 跨文档联想桥）与作答点评
  4. 左屏划词浮窗即时响应（通俗类比 / 出一道举一反三题 / 生成复习闪卡）
  5. 汇总《我的内化笔记.md》与轻量 SM-2 间隔复习调度
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any, Literal
from uuid import UUID

from agents.llm_client import call_llm_json
from pipeline.personal_rules_engine import assemble_personal_prompt_context


def _extract_sections_context(
    toc_sections: list[dict[str, Any]],
    section_ids: list[str] | None = None,
    max_chars: int = 3800,
) -> str:
    chosen = toc_sections
    if section_ids:
        id_set = set(section_ids)
        filtered = [s for s in toc_sections if s.get("sectionId") in id_set]
        if filtered:
            chosen = filtered
    parts: list[str] = []
    total = 0
    for s in chosen:
        sid = s.get("sectionId", "")
        heading = s.get("heading", "")
        p_s = s.get("pageStart", 1)
        p_e = s.get("pageEnd", p_s)
        page_str = f"第{p_s}页" if p_s == p_e else f"第{p_s}-{p_e}页"
        body = str(s.get("content") or "")[:1200]
        block = f"[{sid} | {page_str} | {heading}]\n{body}"
        if total + len(block) > max_chars and parts:
            break
        parts.append(block)
        total += len(block)
    return "\n\n".join(parts)


async def generate_learning_roadmap(
    *,
    user_id: UUID,
    doc_title: str,
    toc_sections: list[dict[str, Any]],
    mastery_target: Literal["overview", "practical", "transfer"],
    pace_mode: Literal["single_session", "multi_day"],
    pace_days: int,
) -> list[dict[str, Any]]:
    """根据掌握深度与节奏定制 3~7 个循序渐进的学习关卡，并绑定左屏原文 sectionId 与页码提示。"""
    personal_ctx = await assemble_personal_prompt_context(user_id, scene="study")
    target_desc = {
        "overview": "快速抓框架（15 分钟掌握全景脉络与关键术语）",
        "practical": "实战能上手（理解核心机制并在实际工作/代码中落地应用）",
        "transfer": "底层融会贯通（深挖原理边界、反例与跨场景举一反三）",
    }.get(mastery_target, "实战能上手")

    days = 1 if pace_mode == "single_session" else max(1, min(14, int(pace_days or 3)))
    toc_outline = "\n".join(
        f"- {s.get('sectionId')} (第{s.get('pageStart', 1)}页): {s.get('heading')} — {str(s.get('content', ''))[:120].replace(chr(10), ' ')}"
        for s in toc_sections[:24]
    )

    sys_prompt = (
        "你是高瑞杰工作台的「学习路线定制架构师」。"
        "请把学习资料按认知递进规律拆解为 3~6 个有序学习关卡（不要超过 7 个），每一关必须绑定真实存在的 sourceSectionIds。"
        "严禁使用表情符号。输出严格 JSON：\n"
        '{"nodes": [{"orderIndex": 0, "dayIndex": 1, "title": "关卡标题", "keyConcept": "2句以内直击核心机制的导引", '
        '"learningObjective": "学完这关能解决什么问题", "sourceSectionIds": ["sec_1"], "sourcePageHint": "第 1-2 页"}]}'
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    user_prompt = (
        f"资料标题：《{doc_title}》\n"
        f"目标掌握度：{target_desc}\n"
        f"计划节奏：{days} 天完成（dayIndex 请合理分配在 1..{days}）\n\n"
        f"原文目录与摘要：\n{toc_outline}"
    )

    valid_sids = {str(s.get("sectionId")) for s in toc_sections if s.get("sectionId")}
    sec_by_id = {str(s.get("sectionId")): s for s in toc_sections if s.get("sectionId")}

    try:
        parsed = await call_llm_json(sys_prompt, user_prompt, timeout_seconds=28.0)
        raw_nodes = parsed.get("nodes") if isinstance(parsed, dict) else None
        if isinstance(raw_nodes, list) and raw_nodes:
            cleaned: list[dict[str, Any]] = []
            for idx, item in enumerate(raw_nodes[:7]):
                if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                    continue
                sids = [str(x) for x in (item.get("sourceSectionIds") or []) if str(x) in valid_sids]
                if not sids and toc_sections:
                    fallback_sec = toc_sections[min(idx, len(toc_sections) - 1)]
                    sids = [str(fallback_sec.get("sectionId"))]
                hint = str(item.get("sourcePageHint") or "").strip()
                if not hint and sids and sids[0] in sec_by_id:
                    s0 = sec_by_id[sids[0]]
                    ps, pe = s0.get("pageStart", 1), s0.get("pageEnd", 1)
                    hint = f"第 {ps} 页" if ps == pe else f"第 {ps}-{pe} 页"
                cleaned.append(
                    {
                        "orderIndex": len(cleaned),
                        "dayIndex": max(1, min(days, int(item.get("dayIndex") or ((idx * days) // max(1, len(raw_nodes)) + 1)))),
                        "title": str(item["title"]).strip()[:180],
                        "keyConcept": str(item.get("keyConcept") or "").strip()[:600],
                        "learningObjective": str(item.get("learningObjective") or "").strip()[:400],
                        "sourceSectionIds": sids,
                        "sourcePageHint": hint[:40] or "第 1 节",
                    }
                )
            if cleaned:
                return cleaned
    except Exception:
        pass

    # 确定性兜底拆解：按原文目录均匀聚合成 3~5 个关卡
    if not toc_sections:
        return [
            {
                "orderIndex": 0,
                "dayIndex": 1,
                "title": f"通读与核心原理：{doc_title[:40]}",
                "keyConcept": "梳理全文核心概念、关键因果与适用边界。",
                "learningObjective": "能用 3 句大白话讲清楚这份资料解决的核心问题。",
                "sourceSectionIds": [],
                "sourcePageHint": "全文",
            }
        ]

    target_cnt = min(5, max(3 if len(toc_sections) >= 3 else len(toc_sections), 1))
    bucket_size = max(1, (len(toc_sections) + target_cnt - 1) // target_cnt)
    fallback_nodes: list[dict[str, Any]] = []
    for i in range(0, len(toc_sections), bucket_size):
        grp = toc_sections[i : i + bucket_size]
        idx = len(fallback_nodes)
        sids = [str(s.get("sectionId")) for s in grp if s.get("sectionId")]
        ps = min(int(s.get("pageStart", 1)) for s in grp)
        pe = max(int(s.get("pageEnd", ps)) for s in grp)
        heading_lead = str(grp[0].get("heading") or f"第 {idx + 1} 关")
        excerpt = str(grp[0].get("content") or "").replace("\n", " ").strip()[:140]
        fallback_nodes.append(
            {
                "orderIndex": idx,
                "dayIndex": max(1, min(days, (idx * days) // max(1, target_cnt) + 1)),
                "title": heading_lead[:160],
                "keyConcept": excerpt or "把握本节的核心概念与底层逻辑。",
                "learningObjective": f"能够用自己的话复述「{heading_lead[:30]}」并迁移到一个新场景。",
                "sourceSectionIds": sids,
                "sourcePageHint": f"第 {ps} 页" if ps == pe else f"第 {ps}-{pe} 页",
            }
        )
    return fallback_nodes


async def evaluate_feynman_explanation(
    *,
    user_id: UUID,
    doc_title: str,
    node: dict[str, Any],
    toc_sections: list[dict[str, Any]],
    user_explanation: str,
) -> dict[str, Any]:
    """费曼学习法严格体检：诊断黑话依赖、逻辑断层并回指原文定位补漏。"""
    personal_ctx = await assemble_personal_prompt_context(user_id, scene="study")
    source_ctx = _extract_sections_context(toc_sections, node.get("sourceSectionIds"), max_chars=3000)
    fallback_anchor = (node.get("sourceSectionIds") or [""])[0]

    sys_prompt = (
        "你是遵循费曼学习法的硬核导师。你的任务不是敷衍夸奖，而是帮学习者检验是否真的用大白话打通了底层逻辑。"
        "严禁使用表情符号。输出严格 JSON：\n"
        '{"masteryScore": 0-100整数, "verdict": "已内化|基本理解|存在盲区", '
        '"strengths": ["讲透的地方"], "jargonFlags": ["偷用了未解释的术语或黑话"], '
        '"logicGaps": ["因果跳跃或遗漏的关键边界"], "analogyBoost": "一个接地气的生活类比", '
        '"anchorSectionId": "对应原文sectionId", "guidingQuestion": "1个逼出深层理解的追问", '
        '"suggestedCard": {"front": "提炼出的复习问句", "back": "核心规律精炼答复"}}'
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    user_prompt = (
        f"学习专题：《{doc_title}》\n"
        f"当前关卡：{node.get('title')}\n"
        f"核心要点：{node.get('keyConcept')}\n\n"
        f"原文依据：\n{source_ctx}\n\n"
        f"学习者的费曼大白话复述：\n{user_explanation.strip()}"
    )

    try:
        parsed = await call_llm_json(sys_prompt, user_prompt, timeout_seconds=25.0)
        if isinstance(parsed, dict) and "masteryScore" in parsed:
            score = max(0, min(100, int(parsed.get("masteryScore") or 65)))
            return {
                "masteryScore": score,
                "verdict": str(parsed.get("verdict") or ("已内化" if score >= 82 else "基本理解" if score >= 60 else "存在盲区")),
                "strengths": [str(x) for x in (parsed.get("strengths") or []) if str(x).strip()][:4],
                "jargonFlags": [str(x) for x in (parsed.get("jargonFlags") or []) if str(x).strip()][:4],
                "logicGaps": [str(x) for x in (parsed.get("logicGaps") or []) if str(x).strip()][:4],
                "analogyBoost": str(parsed.get("analogyBoost") or "").strip(),
                "anchorSectionId": str(parsed.get("anchorSectionId") or fallback_anchor),
                "guidingQuestion": str(parsed.get("guidingQuestion") or "").strip(),
                "suggestedCard": parsed.get("suggestedCard") if isinstance(parsed.get("suggestedCard"), dict) else None,
            }
    except Exception:
        pass

    # 离线兜底启发式评估
    length = len(user_explanation.strip())
    score = 78 if length >= 80 else 62 if length >= 35 else 45
    return {
        "masteryScore": score,
        "verdict": "基本理解" if score >= 60 else "存在盲区",
        "strengths": ["你已经开始用自己的语言组织概念，方向清晰。"],
        "jargonFlags": ["建议检查复述中是否直接照搬了原文术语，试着把它翻译成向非专业朋友解释的说法。"],
        "logicGaps": ["可以补充说明：这套机制在什么边界条件下会失效，以及为什么需要它。"],
        "analogyBoost": "把核心机制想象成交通信号灯或餐厅点餐流程，重点说明“输入是什么、卡点在哪、如何解决”。",
        "anchorSectionId": fallback_anchor,
        "guidingQuestion": f"如果必须去掉所有专业缩写，你怎么向一位刚入行的同学解释「{node.get('title', '本节核心')}」为什么重要？",
        "suggestedCard": {
            "front": f"请用大白话说明「{node.get('title', '本节')}」的核心机制及其适用边界。",
            "back": str(node.get("keyConcept") or "回到原文提炼核心因果与限制前提。"),
        },
    }


async def generate_transfer_drills(
    *,
    user_id: UUID,
    doc_title: str,
    node: dict[str, Any],
    toc_sections: list[dict[str, Any]],
    cross_doc_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """生成「一题三变 · 举一反三」三连击：换场景迁移 + 极限边界反例 + 跨文档联想桥。"""
    personal_ctx = await assemble_personal_prompt_context(user_id, scene="study")
    source_ctx = _extract_sections_context(toc_sections, node.get("sourceSectionIds"), max_chars=2800)
    cross_txt = (
        "\n".join(
            f"- 历史资料《{h['docTitle']}》（{h['heading']}，相似度 {h['similarity']}）：{h['excerpt']}"
            for h in cross_doc_hits
        )
        if cross_doc_hits
        else "暂无其他历史资料，请从常见软件工程/日常决策域做跨领域同构类比。"
    )

    sys_prompt = (
        "你是高瑞杰工作台的「举一反三迁移教练」。请围绕当前知识关卡设计 3 道递进式迁移思考题（先出题、给提示，并把参考拆解藏在 referenceAnswer 字段供用户提交后揭晓）。"
        "严禁使用表情符号。输出严格 JSON：\n"
        '{"drills": ['
        '{"kind": "scenario_transfer", "kindLabel": "第一反 · 换场景迁移", "question": "题干", "hint": "思考抓手", "referenceAnswer": "参考拆解要点"},'
        '{"kind": "boundary_counterexample", "kindLabel": "第二反 · 极限边界与反例", "question": "反转前提后的边界题", "hint": "思考抓手", "referenceAnswer": "参考拆解要点"},'
        '{"kind": "cross_doc_bridge", "kindLabel": "第三反 · 跨知识联想桥", "question": "结合历史资料或跨领域同构原理的迁移题", "hint": "思考抓手", "referenceAnswer": "参考拆解要点"}'
        "]}"
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    user_prompt = (
        f"专题：《{doc_title}》\n关卡：{node.get('title')}\n核心要点：{node.get('keyConcept')}\n\n"
        f"原文上下文：\n{source_ctx}\n\n"
        f"历史资料跨文档语义联想命中：\n{cross_txt}"
    )

    try:
        parsed = await call_llm_json(sys_prompt, user_prompt, timeout_seconds=28.0)
        raw_drills = parsed.get("drills") if isinstance(parsed, dict) else None
        if isinstance(raw_drills, list) and len(raw_drills) >= 2:
            out: list[dict[str, Any]] = []
            for idx, d in enumerate(raw_drills[:3]):
                if not isinstance(d, dict) or not str(d.get("question") or "").strip():
                    continue
                out.append(
                    {
                        "id": f"drill_{idx + 1}",
                        "kind": str(d.get("kind") or "scenario_transfer"),
                        "kindLabel": str(d.get("kindLabel") or f"第 {idx + 1} 反"),
                        "question": str(d["question"]).strip(),
                        "hint": str(d.get("hint") or "").strip(),
                        "referenceAnswer": str(d.get("referenceAnswer") or "").strip(),
                        "userAnswer": "",
                        "feedback": "",
                        "score": None,
                    }
                )
            if out:
                return out
    except Exception:
        pass

    bridge_ref = (
        f"你之前学过的《{cross_doc_hits[0]['docTitle']}》（{cross_doc_hits[0]['heading']}）"
        if cross_doc_hits
        else "你日常熟悉的其他技术或管理机制"
    )
    title = str(node.get("title") or "当前知识点")
    return [
        {
            "id": "drill_1",
            "kind": "scenario_transfer",
            "kindLabel": "第一反 · 换场景迁移",
            "question": f"如果要把「{title}」背后的核心思想迁移到一个完全不同的新业务场景（例如高并发任务调度或个人知识管理），你会怎么重新设计关键步骤？",
            "hint": "先剥离原文的专有术语，抓住“输入 → 瓶颈 → 解决策略”三个不变要素。",
            "referenceAnswer": f"迁移成功的关键在于保留「{title}」解决核心矛盾的机制，同时替换具体承载工具并重新核对约束前提。",
            "userAnswer": "",
            "feedback": "",
            "score": None,
        },
        {
            "id": "drill_2",
            "kind": "boundary_counterexample",
            "kindLabel": "第二反 · 极限边界与反例",
            "question": f"假设数据量暴增 100 倍，或者原文隐含的一个前置条件突然失效，「{title}」这套做法最先会在哪个环节崩掉？应该怎么兜底？",
            "hint": "思考它的隐含成本（延迟、内存、一致性或人工维护成本）。",
            "referenceAnswer": "任何方案都有适用窗口：极端规模或前提反转时，通常需要通过分层降级、异步解耦或硬阈值护栏兜底。",
            "userAnswer": "",
            "feedback": "",
            "score": None,
        },
        {
            "id": "drill_3",
            "kind": "cross_doc_bridge",
            "kindLabel": "第三反 · 跨知识联想桥",
            "question": f"对比「{title}」与{bridge_ref}，它们在底层设计思想上有什么本质相通之处，又在哪个权衡点上走向了不同路线？",
            "hint": "用一句话总结两者的共同模式，再说出一个核心差异。",
            "referenceAnswer": "把新知识挂钩到已有认知网络中，记住“相同底层矛盾 + 不同权衡取舍”，遗忘率会大幅下降。",
            "userAnswer": "",
            "feedback": "",
            "score": None,
        },
    ]


async def evaluate_drill_answer(
    *,
    user_id: UUID,
    doc_title: str,
    node_title: str,
    drill: dict[str, Any],
    user_answer: str,
) -> dict[str, Any]:
    """点评用户在「一题三变」迁移题中的作答并给出破局升维建议。"""
    personal_ctx = await assemble_personal_prompt_context(user_id, scene="study")
    sys_prompt = (
        "你是高瑞杰工作台的举一反三教练。请客观犀利地点评用户对迁移题的作答，指出亮点与被忽略的隐藏边界，给出进一步升维的 1 条启发。"
        "严禁使用表情符号。输出严格 JSON：{\"score\": 0-100整数, \"feedback\": \"结构化简明点评（150~280字）\"}"
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    user_prompt = (
        f"专题：《{doc_title}》 · 关卡：{node_title}\n"
        f"题型：{drill.get('kindLabel')}\n"
        f"题目：{drill.get('question')}\n"
        f"参考要点：{drill.get('referenceAnswer')}\n\n"
        f"用户作答：\n{user_answer.strip()}"
    )
    try:
        parsed = await call_llm_json(sys_prompt, user_prompt, timeout_seconds=22.0)
        if isinstance(parsed, dict) and str(parsed.get("feedback") or "").strip():
            return {
                "score": max(0, min(100, int(parsed.get("score") or 75))),
                "feedback": str(parsed["feedback"]).strip(),
            }
    except Exception:
        pass

    return {
        "score": 78 if len(user_answer.strip()) >= 40 else 64,
        "feedback": (
            f"你的思考已经切入核心方向。对照参考拆解要点：「{drill.get('referenceAnswer', '')}」，"
            "建议进一步补齐一个“极端反例下的兜底策略”，这样迁移到真实场景时会更稳。"
        ),
    }


async def quick_selection_assist(
    *,
    user_id: UUID,
    doc_title: str,
    selected_text: str,
    mode: Literal["analogy", "drill", "card"],
) -> dict[str, Any]:
    """左屏划词浮窗即时响应：生活类比讲透 / 出1道举一反三题 / 一键凝练闪卡。"""
    personal_ctx = await assemble_personal_prompt_context(user_id, scene="study")
    mode_prompts = {
        "analogy": (
            "用「一句话大白话 + 1 个超接地气的生活类比 + 1 个常见误区」把这段原文彻底讲透。",
            '{"title": "通俗类比拆解", "answerMd": "Markdown精炼讲解"}',
        ),
        "drill": (
            "基于这段原文出 1 道换场景的举一反三实战思考题，附思考抓手与隐藏参考答案。",
            '{"title": "举一反三实战题", "answerMd": "题干与思考抓手", "referenceAnswer": "参考拆解要点"}',
        ),
        "card": (
            "将这段原文提炼成 1 张高质量主动回忆闪卡（正面提问直击因果，背面答案精炼好记）。",
            '{"title": "已生成复习卡草稿", "frontPrompt": "正面提问", "backAnswer": "背面核心规律", "answerMd": "卡片预览说明"}',
        ),
    }
    task_desc, schema_hint = mode_prompts[mode]
    sys_prompt = (
        f"你是学习工坊划词速解教练。{task_desc} 严禁使用表情符号。输出严格 JSON：{schema_hint}"
    )
    if personal_ctx.prompt_block:
        sys_prompt += "\n\n" + personal_ctx.prompt_block

    user_prompt = f"资料：《{doc_title}》\n划选原文片段：\n{selected_text.strip()[:1200]}"
    try:
        parsed = await call_llm_json(sys_prompt, user_prompt, timeout_seconds=20.0)
        if isinstance(parsed, dict) and (parsed.get("answerMd") or parsed.get("frontPrompt")):
            return parsed
    except Exception:
        pass

    snippet = selected_text.strip()[:120]
    if mode == "card":
        return {
            "title": "复习卡草稿",
            "frontPrompt": f"针对「{snippet}…」，它背后的核心原理与前提条件是什么？",
            "backAnswer": selected_text.strip()[:300],
            "answerMd": f"已基于划选原文提炼为复习微卡，点击下方按钮可一键加入间隔复习队列。",
        }
    if mode == "drill":
        return {
            "title": "举一反三实战题",
            "answerMd": f"**迁移问题**：把「{snippet}…」里的核心做法搬到你的实际项目或日常流程中，哪个环节最容易水土不服？你会怎么改造？\n\n**思考抓手**：先写出它依赖的 1 个隐藏前提，再假设该前提不成立。",
            "referenceAnswer": "核心是区分“可复用的底层逻辑”和“特定上下文的实现细节”。",
        }
    return {
        "title": "通俗类比拆解",
        "answerMd": f"**一句话核心**：这段话围绕「{snippet}…」展开。\n\n**理解抓手**：先抓住它要解决的痛点（为什么不能直接硬做），再看它牺牲了什么换取了收益。",
    }


def synthesize_mastery_notes_md(
    *,
    doc_title: str,
    summary_brief: str,
    nodes: list[dict[str, Any]],
    cards: list[dict[str, Any]],
) -> str:
    """聚合学习过程中真正产出的大白话复述、盲区踩坑与举一反三案例，生成《内化笔记.md》。"""
    lines: list[str] = [
        f"# 《{doc_title}》个人内化笔记",
        "",
        f"> 生成时间：{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  ",
        f"> 资料概览：{summary_brief}",
        "",
        "## 一、知识路线与内化脉络",
        "",
    ]
    for n in nodes:
        status_cn = {"mastered": "已掌握", "in_progress": "理解中", "pending": "待学习"}.get(str(n.get("status")), "待学习")
        lines.append(f"### {int(n.get('orderIndex', 0)) + 1}. {n.get('title')}（{status_cn} · {n.get('sourcePageHint') or '原文'}）")
        if n.get("keyConcept"):
            lines.append(f"- **核心机制**：{n['keyConcept']}")
        if n.get("learningObjective"):
            lines.append(f"- **掌握目标**：{n['learningObjective']}")
        feynman = n.get("feynmanAttempts") or []
        if feynman:
            last = feynman[-1]
            lines.append(f"- **我的费曼复述**（得分 {last.get('masteryScore', '-')}）：{str(last.get('explanation', '')).strip()}")
            gaps = last.get("logicGaps") or []
            if gaps:
                lines.append(f"- **曾暴露的盲区**：{'；'.join(str(g) for g in gaps)}")
        drills = n.get("transferDrills") or []
        answered = [d for d in drills if str(d.get("userAnswer") or "").strip()]
        if answered:
            lines.append("- **举一反三实战思考**：")
            for d in answered:
                lines.append(f"  - *{d.get('kindLabel')}*：{d.get('question')}")
                lines.append(f"    - 我的解法：{str(d.get('userAnswer')).strip()}")
        lines.append("")

    if cards:
        lines.extend(["## 二、沉淀的高频复习规律", ""])
        for idx, c in enumerate(cards, start=1):
            lines.append(f"{idx}. **问**：{c.get('frontPrompt')}")
            lines.append(f"   - **规律**：{c.get('backAnswer')}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def compute_sm2_schedule(
    *,
    interval_days: int,
    ease_factor: float,
    review_count: int,
    rating: Literal["forgot", "fuzzy", "mastered"],
) -> tuple[int, float, int, datetime]:
    """轻量 SM-2 间隔复习调度（1 -> 3 -> 7 -> 15 -> 30+ 天）。"""
    ef = float(ease_factor or 2.5)
    cnt = int(review_count or 0) + 1
    cur = max(1, int(interval_days or 1))

    if rating == "forgot":
        next_interval = 1
        ef = max(1.30, round(ef - 0.25, 2))
    elif rating == "fuzzy":
        next_interval = max(1, min(14, round(cur * 1.2) if cur > 1 else 2))
        ef = max(1.30, round(ef - 0.08, 2))
    else:
        if cur <= 1:
            next_interval = 3
        elif cur <= 3:
            next_interval = 7
        elif cur <= 7:
            next_interval = 15
        else:
            next_interval = min(60, round(cur * ef))
        ef = min(3.20, round(ef + 0.10, 2))

    next_at = datetime.now(timezone.utc) + timedelta(days=next_interval)
    return next_interval, ef, cnt, next_at
