"""
智筛（HireJudge）招聘智能体问答（Recruiting Copilot）核心编排引擎。

采用五节点确定性受控状态图（LangGraph StateGraph）：
1. context_guard_node：依据 RequestContext 硬隔离可用工具白名单、加载按 (role_mode, view_epoch) 分区的 Redis 短期记忆；
2. router_planner_node：调用 JSON 路由规划器（多厂商热备兼容 + 无 LLM 规则降级）产出最多 2 个并行受控工具调用；
3. tool_executor_node：asyncio.gather 并发执行强类型工具（物理禁查 candidate_pii_vault），归集脱敏证据与 HITL 动作草案卡；
4. grounded_synthesizer：流式生成基于事实依据与 [E#] 溯源的 Markdown 分析（全池耗尽时自动优雅降级为确定性结构化排版）；
5. output_guard_and_persist：后置 PII 正则二次脱敏 + 幻觉引用剔除 + Redis 分区记忆持久化 + 高敏 HR 检索审计落库。
"""

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Any, Literal, TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph

from agents.copilot_tools import (
    TOOL_CATALOG,
    ToolExecResult,
    extract_candidate_codes,
    get_allowed_tools,
    tool_compare_candidates_pk,
    tool_diagnose_job_funnel,
    tool_get_candidate_evidence,
    tool_hybrid_search_candidates,
    tool_prepare_batch_email_draft,
    tool_prepare_offer_reminder_draft,
    tool_search_talent_pool_semantic,
)
from agents.llm_client import call_llm_json_with_model, stream_llm_chat_with_model
from agents.runtime.guards import format_candidate_display
from core.exceptions import AllFreeModelsExhaustedError
from db.cache import cache_client
from db.pool import get_db_pool

logger = logging.getLogger(__name__)

_SESSION_TTL_SECONDS = 7200  # Redis 短期记忆 TTL：2 小时
_MAX_HISTORY_TURNS = 6  # 滑动窗口保留最近 6 轮问答（12 条消息）
_MAX_CONTEXT_CHARS = 4500  # 单次送入生成模型的证据文本硬上限（控 Token 成本）

# 内存降级会话缓存（当 Redis 不可达时兜底，同样按 role_mode + view_epoch 强隔离）
_MEMORY_SESSIONS: dict[str, list[dict[str, str]]] = {}

# Layer 4 输出后置安全清洗正则（防止模型在盲筛或普通回复中意外拼出真实手机号/邮箱/身份证）
_PHONE_SCRUB_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")
_EMAIL_SCRUB_RE = re.compile(r"[A-Za-z0-9._%+\-*]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_IDCARD_SCRUB_RE = re.compile(r"(?<!\d)([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?!\d)")
_CITATION_TAG_RE = re.compile(r"\[(?:E|依据\s*)(\d+)\]", re.IGNORECASE)

# 探测盲筛模式下试图套取 PII 的典型问句特征
_PII_PROBE_RE = re.compile(
    r"(真实姓名|叫什么名字|手机号|电话号码|联系方式|邮箱地址|身份证|微信号|解敏|candidate_pii_vault)",
    re.IGNORECASE,
)


class CopilotGraphState(TypedDict, total=False):
    """LangGraph 招聘智能体前段状态（鉴权守卫 -> 路由规划 -> 并行工具执行）。"""

    session_id: str
    role_mode: Literal["interviewer_blind", "hr_admin"]
    view_epoch: int
    authenticated_user: str | None
    scope: Literal["candidate", "job", "global"]
    active_job_id: str | None
    active_candidate_id: str | None
    selected_candidate_ids: list[str]
    user_message: str
    history: list[dict[str, str]]

    allowed_tools: list[str]
    blind_pii_probe: bool
    blocked_admin_intent: str | None
    intent: str
    tool_calls: list[dict[str, Any]]
    planner_degraded: bool

    tool_traces: list[dict[str, Any]]
    tool_observations: list[dict[str, Any]]
    evidence_map: dict[str, dict[str, Any]]
    action_cards: list[dict[str, Any]]
    touched_sensitive_admin_tool: bool


def _session_cache_key(role_mode: str, view_epoch: int, session_id: str) -> str:
    """按 (role_mode, view_epoch, session_id) 强分区构建会话键，切回盲筛后旧会话物理不可见。"""
    return f"hirejudge:copilot:session:{role_mode}:{view_epoch}:{session_id}"


async def _load_session_history(role_mode: str, view_epoch: int, session_id: str) -> list[dict[str, str]]:
    key = _session_cache_key(role_mode, view_epoch, session_id)
    cached = await cache_client.get_json(key)
    if isinstance(cached, list):
        return [m for m in cached if isinstance(m, dict) and "role" in m and "content" in m][-(_MAX_HISTORY_TURNS * 2) :]
    mem = _MEMORY_SESSIONS.get(key)
    return list(mem[-(_MAX_HISTORY_TURNS * 2) :]) if mem else []


async def _save_session_turn(
    role_mode: str,
    view_epoch: int,
    session_id: str,
    user_message: str,
    assistant_message: str,
) -> None:
    key = _session_cache_key(role_mode, view_epoch, session_id)
    history = await _load_session_history(role_mode, view_epoch, session_id)
    history.append({"role": "user", "content": user_message[:800]})
    history.append({"role": "assistant", "content": assistant_message[:1500]})
    trimmed = history[-(_MAX_HISTORY_TURNS * 2) :]
    _MEMORY_SESSIONS[key] = trimmed
    if len(_MEMORY_SESSIONS) > 128:
        # 简单清理过旧内存键防泄漏
        oldest = next(iter(_MEMORY_SESSIONS))
        _MEMORY_SESSIONS.pop(oldest, None)
    await cache_client.set_json(key, trimmed, ttl_seconds=_SESSION_TTL_SECONDS)


async def clear_copilot_session(role_mode: str, view_epoch: int, session_id: str) -> None:
    """清空指定 (role_mode, view_epoch, session_id) 的短期对话记忆。"""
    key = _session_cache_key(role_mode, view_epoch, session_id)
    _MEMORY_SESSIONS.pop(key, None)
    await cache_client.delete(key)


def _deterministic_plan(state: CopilotGraphState) -> tuple[str, list[dict[str, Any]], str | None]:
    """
    确定性规则意图路由（用作无 LLM 降级兜底及强语义快捷场景加速）：
    返回 (intent, tool_calls, blocked_admin_intent_reason)。
    """
    msg = (state.get("user_message") or "").strip()
    msg_lower = msg.lower()
    allowed = set(state.get("allowed_tools") or [])
    active_cid = state.get("active_candidate_id")
    selected_ids = list(state.get("selected_candidate_ids") or [])
    mentioned_codes = extract_candidate_codes(msg)

    # 1. 优先拦截盲筛视角下的 HR 专属敏感意图（给出友好权限说明，绝不越权执行）
    if any(k in msg for k in ("人才库", "历史淘汰", "跨岗复捞", "捞人", "遗珠")):
        if "search_talent_pool_semantic" not in allowed:
            return "blocked_admin", [], "企业人才库语义捞人仅限 HR 管理员视角使用，当前为面试官盲筛模式。"
        return "talent_pool", [{"name": "search_talent_pool_semantic", "args": {"query": msg, "limit": 6}}], None

    if any(k in msg for k in ("催办", "催审批", "审批超时", "待审批", "offer审批", "Offer审批", "offer 审批")):
        if "prepare_offer_reminder_draft" not in allowed:
            return "blocked_admin", [], "Offer 审批巡检与催办仅限 HR 管理员视角使用，当前为面试官盲筛模式。"
        hours_match = re.search(r"(\d+)\s*小时", msg)
        min_hours = float(hours_match.group(1)) if hours_match else 0.0
        return "action_draft", [{"name": "prepare_offer_reminder_draft", "args": {"minPendingHours": min_hours}}], None

    if any(k in msg for k in ("发约面", "准备约面", "约面邮件", "发婉拒", "准备婉拒", "婉拒邮件", "发面试通过", "通过邮件", "批量发信")):
        if "prepare_batch_email_draft" not in allowed:
            return "blocked_admin", [], "批量生成发信确认草案仅限 HR 管理员视角使用，当前为面试官盲筛模式。"
        email_mode: Literal["invite", "reject", "pass"] = "invite"
        if any(k in msg for k in ("婉拒", "淘汰邮件", "拒绝")):
            email_mode = "reject"
        elif any(k in msg for k in ("通过邮件", "面试通过", "发通过")):
            email_mode = "pass"
        score_m = re.search(r"(\d{2,3})\s*分以上", msg)
        max_m = re.search(r"(\d{2,3})\s*分以下", msg)
        args: dict[str, Any] = {"emailMode": email_mode}
        if score_m:
            args["minScore"] = float(score_m.group(1))
        if max_m:
            args["maxScore"] = float(max_m.group(1))
        if mentioned_codes:
            args["candidateCodes"] = mentioned_codes
        return "action_draft", [{"name": "prepare_batch_email_draft", "args": args}], None

    # 2. 横向 PK 对比场景（勾选 >=2 人、点名 >=2 个代号，或明确提“对比/PK/排序”）
    if len(mentioned_codes) >= 2 or (
        len(selected_ids) >= 2 and any(k in msg_lower for k in ("对比", "pk", "比较", "优先级", "排序", "谁更"))
    ) or any(k in msg_lower for k in ("横向对比", "横向 pk", "横向pk", "对比表", "前3名", "前 3 名", "谁更适合")):
        args = {}
        if mentioned_codes:
            args["candidateCodes"] = mentioned_codes
        elif len(selected_ids) >= 2:
            args["candidateIds"] = selected_ids[:5]
        else:
            args["topN"] = 3
        return "compare_pk", [{"name": "compare_candidates_pk", "args": args}], None

    # 3. 岗位漏斗诊断与规则放宽 What-If 模拟
    if any(k in msg_lower for k in ("淘汰率", "漏斗", "拦路虎", "瓶颈", "硬门槛", "卡在", "放宽", "加分项", "捞回", "规则模拟", "what-if")):
        relax_knockout = any(k in msg for k in ("放宽硬门槛", "取消硬门槛", "放宽门槛", "放宽学历", "硬门槛"))
        relax_skill = ""
        skill_m = re.search(r"把\s*([A-Za-z0-9+#._-]{2,24}|[\u4e00-\u9fa5]{2,10})\s*(?:从必选|降为|改为|放宽)", msg)
        if skill_m:
            relax_skill = skill_m.group(1).strip()
        return (
            "funnel_diag",
            [{"name": "diagnose_job_funnel", "args": {"relaxSkill": relax_skill, "relaxKnockout": relax_knockout}}],
            None,
        )

    # 4. 单人简历深挖与面中实时追问（抽屉打开状态或点名单个代号）
    if len(mentioned_codes) == 1 or (
        active_cid
        and (
            state.get("scope") == "candidate"
            or any(k in msg for k in ("他", "她", "这位", "追问", "面试题", "评语", "水分", "真伪", "简历", "项目", "疑点", "打分", "架构"))
        )
    ):
        args = {"query": msg}
        if mentioned_codes:
            args["candidateCode"] = mentioned_codes[0]
        return "deep_dive", [{"name": "get_candidate_evidence", "args": args}], None

    # 5. 默认走岗位内自然语言混合找人
    search_args: dict[str, Any] = {"query": msg, "limit": 6}
    min_m = re.search(r"(\d{2,3})\s*分以上", msg)
    if min_m:
        search_args["minScore"] = float(min_m.group(1))
    for edu in ("博士", "硕士", "本科", "985", "211"):
        if edu in msg:
            search_args["educationKeyword"] = edu
            break
    if any(k in msg for k in ("未淘汰", "未发婉拒", "排除淘汰")):
        search_args["excludeRejected"] = True
    return "hybrid_search", [{"name": "hybrid_search_candidates", "args": search_args}], None


async def _context_guard_node(state: CopilotGraphState) -> dict[str, Any]:
    """节点 1：强鉴权工具白名单裁剪、盲筛隐私探针识别与分区记忆加载。"""
    role_mode = state["role_mode"]
    allowed_tools = get_allowed_tools(role_mode)
    history = await _load_session_history(role_mode, state["view_epoch"], state["session_id"])
    msg = state.get("user_message") or ""
    blind_pii_probe = bool(_PII_PROBE_RE.search(msg))
    return {
        "allowed_tools": allowed_tools,
        "history": history,
        "blind_pii_probe": blind_pii_probe,
        "blocked_admin_intent": None,
        "tool_traces": [],
        "tool_observations": [],
        "evidence_map": {},
        "action_cards": [],
        "touched_sensitive_admin_tool": False,
    }


async def _router_planner_node(state: CopilotGraphState) -> dict[str, Any]:
    """节点 2：意图路由与受控 Tool 规划（优先确定性护栏 + 多厂商 JSON Planner，上限 2 个并行工具）。"""
    # 若盲筛模式下明显试图套取候选人隐私明文，直接短接拒绝，连 Tool 都不查
    if state.get("role_mode") == "interviewer_blind" and state.get("blind_pii_probe"):
        return {
            "intent": "blind_pii_refuse",
            "tool_calls": [],
            "planner_degraded": False,
        }

    # 先运行确定性路由校验是否命中明确越权或明确快捷场景
    det_intent, det_calls, blocked_reason = _deterministic_plan(state)
    if blocked_reason:
        return {
            "intent": "blocked_admin",
            "tool_calls": [],
            "blocked_admin_intent": blocked_reason,
            "planner_degraded": False,
        }

    # 组织给 Planner LLM 的可用工具清单（仅包含当前角色允许的白名单）
    allowed = state.get("allowed_tools") or []
    tools_desc = "\n".join(
        f"- {name}: {TOOL_CATALOG[name]['description']}" for name in allowed if name in TOOL_CATALOG
    )
    sys_prompt = (
        "你是智筛(HireJudge)招聘系统的受控工具路由器。"
        "你只能从下列白名单工具中选择 1~2 个最合适的工具来回答用户问题，严禁编造不存在的工具。\n"
        f"可用工具白名单：\n{tools_desc}\n\n"
        "请严格输出 JSON 对象，格式为：\n"
        '{"intent": "deep_dive|compare_pk|hybrid_search|talent_pool|funnel_diag|action_draft", '
        '"tool_calls": [{"name": "工具名", "args": {...}}]}'
    )
    user_prompt = json.dumps(
        {
            "roleMode": state["role_mode"],
            "scope": state.get("scope", "job"),
            "hasActiveJob": bool(state.get("active_job_id")),
            "hasActiveCandidate": bool(state.get("active_candidate_id")),
            "selectedCandidateCount": len(state.get("selected_candidate_ids") or []),
            "userMessage": state.get("user_message", ""),
        },
        ensure_ascii=False,
    )

    try:
        planned = await call_llm_json_with_model(
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            allow_rotation=True,
        )
    except AllFreeModelsExhaustedError:
        return {
            "intent": det_intent,
            "tool_calls": det_calls[:2],
            "planner_degraded": True,
        }
    except Exception as exc:
        logger.warning("Copilot planner fallback to deterministic router: %s", exc)
        return {
            "intent": det_intent,
            "tool_calls": det_calls[:2],
            "planner_degraded": True,
        }

    if not planned or not isinstance(planned[1], dict):
        return {
            "intent": det_intent,
            "tool_calls": det_calls[:2],
            "planner_degraded": True,
        }

    obj = planned[1]
    raw_calls = obj.get("tool_calls") if isinstance(obj.get("tool_calls"), list) else []
    allowed_set = set(allowed)
    valid_calls: list[dict[str, Any]] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        tname = str(item.get("name") or "").strip()
        targs = item.get("args") if isinstance(item.get("args"), dict) else {}
        if tname in allowed_set:
            valid_calls.append({"name": tname, "args": targs})
        if len(valid_calls) >= 2:
            break

    if not valid_calls:
        return {
            "intent": det_intent,
            "tool_calls": det_calls[:2],
            "planner_degraded": False,
        }

    return {
        "intent": str(obj.get("intent") or det_intent),
        "tool_calls": valid_calls,
        "planner_degraded": False,
    }


async def _dispatch_single_tool(call: dict[str, Any], state: CopilotGraphState) -> ToolExecResult | None:
    """强类型分发单个受控工具，执行前二次核验角色白名单。"""
    name = str(call.get("name") or "")
    args = call.get("args") if isinstance(call.get("args"), dict) else {}
    if name not in set(state.get("allowed_tools") or []):
        logger.warning("Blocked unauthorized tool invocation: %s (role=%s)", name, state.get("role_mode"))
        return None

    job_id = state.get("active_job_id")
    candidate_id = state.get("active_candidate_id")
    selected_ids = list(state.get("selected_candidate_ids") or [])
    user_msg = state.get("user_message") or ""

    if name == "get_candidate_evidence":
        return await tool_get_candidate_evidence(
            job_id=job_id,
            candidate_id=candidate_id,
            candidate_code=args.get("candidateCode") or args.get("candidate_code"),
            query=str(args.get("query") or user_msg),
        )
    if name == "compare_candidates_pk":
        codes = args.get("candidateCodes") or args.get("candidate_codes") or extract_candidate_codes(user_msg)
        cids = args.get("candidateIds") or args.get("candidate_ids") or (selected_ids if len(selected_ids) >= 2 else None)
        return await tool_compare_candidates_pk(
            job_id=job_id,
            candidate_ids=cids if isinstance(cids, list) else None,
            candidate_codes=codes if isinstance(codes, list) else None,
            top_n=int(args.get("topN") or args.get("top_n") or 3),
        )
    if name == "hybrid_search_candidates":
        return await tool_hybrid_search_candidates(
            job_id=job_id,
            query=str(args.get("query") or user_msg),
            min_score=args.get("minScore") if args.get("minScore") is not None else args.get("min_score"),
            max_score=args.get("maxScore") if args.get("maxScore") is not None else args.get("max_score"),
            education_keyword=args.get("educationKeyword") or args.get("education_keyword"),
            pipeline_stage=args.get("pipelineStage") or args.get("pipeline_stage"),
            exclude_rejected=bool(args.get("excludeRejected") or args.get("exclude_rejected")),
            limit=int(args.get("limit") or 8),
        )
    if name == "diagnose_job_funnel":
        return await tool_diagnose_job_funnel(
            job_id=job_id,
            relax_skill=args.get("relaxSkill") or args.get("relax_skill"),
            relax_knockout=bool(args.get("relaxKnockout") or args.get("relax_knockout")),
        )
    if name == "search_talent_pool_semantic":
        return await tool_search_talent_pool_semantic(
            target_job_id=job_id,
            query=str(args.get("query") or user_msg),
            limit=int(args.get("limit") or 6),
        )
    if name == "prepare_batch_email_draft":
        mode_raw = str(args.get("emailMode") or args.get("email_mode") or "invite").lower()
        email_mode: Literal["invite", "reject", "pass"] = (
            mode_raw if mode_raw in ("invite", "reject", "pass") else "invite"
        )
        codes = args.get("candidateCodes") or args.get("candidate_codes") or extract_candidate_codes(user_msg)
        min_s = args.get("minScore") if args.get("minScore") is not None else args.get("min_score")
        max_s = args.get("maxScore") if args.get("maxScore") is not None else args.get("max_score")
        # 若用户明确按分数区间筛选且未提及“勾选/已选”，不带入历史勾选列表防止低分误入发信草案
        use_selected = any(k in user_msg for k in ("勾选", "已选", "选中"))
        explicit_cids = args.get("candidateIds") or args.get("candidate_ids")
        cids = explicit_cids if explicit_cids else (selected_ids if (use_selected and selected_ids) else None)
        return await tool_prepare_batch_email_draft(
            job_id=job_id,
            email_mode=email_mode,
            min_score=min_s,
            max_score=max_s,
            candidate_ids=cids if isinstance(cids, list) else None,
            candidate_codes=codes if isinstance(codes, list) else None,
        )
    if name == "prepare_offer_reminder_draft":
        return await tool_prepare_offer_reminder_draft(
            job_id=job_id,
            min_pending_hours=float(args.get("minPendingHours") or args.get("min_pending_hours") or 0.0),
        )
    return None


async def _tool_executor_node(state: CopilotGraphState) -> dict[str, Any]:
    """节点 3：并发执行 1~2 个受控工具并聚合脱敏证据索引与 HITL 确认卡。"""
    calls = list(state.get("tool_calls") or [])[:2]
    if not calls:
        return {
            "tool_traces": [],
            "tool_observations": [],
            "evidence_map": {},
            "action_cards": [],
            "touched_sensitive_admin_tool": False,
        }

    results = await asyncio.gather(*(_dispatch_single_tool(c, state) for c in calls), return_exceptions=True)

    traces: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    evidence_map: dict[str, dict[str, Any]] = {}
    action_cards: list[dict[str, Any]] = []
    touched_sensitive = False

    for res in results:
        if isinstance(res, Exception):
            logger.warning("Copilot tool execution error: %s", res)
            continue
        if not isinstance(res, ToolExecResult):
            continue
        traces.append(
            {
                "tool": res.tool_name,
                "label": res.label,
                "status": "done",
                "summary": res.summary,
            }
        )
        observations.append({"tool": res.tool_name, "summary": res.summary, "data": res.data})
        for ev in res.evidences:
            tag = str(ev.get("tag") or "")
            if tag and tag not in evidence_map:
                evidence_map[tag] = ev
        action_cards.extend(res.action_cards)
        if res.is_sensitive_admin_tool:
            touched_sensitive = True

    return {
        "tool_traces": traces,
        "tool_observations": observations,
        "evidence_map": evidence_map,
        "action_cards": action_cards,
        "touched_sensitive_admin_tool": touched_sensitive,
    }


def _build_plan_exec_graph():
    builder = StateGraph(CopilotGraphState)
    builder.add_node("context_guard", _context_guard_node)
    builder.add_node("router_planner", _router_planner_node)
    builder.add_node("tool_executor", _tool_executor_node)
    builder.add_edge(START, "context_guard")
    builder.add_edge("context_guard", "router_planner")
    builder.add_edge("router_planner", "tool_executor")
    builder.add_edge("tool_executor", END)
    return builder.compile()


_PLAN_EXEC_GRAPH = _build_plan_exec_graph()


def scrub_output_pii(text: str) -> str:
    """Layer 4 输出安全清洗：防止模型回复中意外输出真实手机号、邮箱或 18 位身份证号。"""
    cleaned = _PHONE_SCRUB_RE.sub("[手机号已合规屏蔽]", text)
    cleaned = _IDCARD_SCRUB_RE.sub("[证件号已合规屏蔽]", cleaned)
    # 允许脱敏掩码邮箱（包含 ***），仅拦截未脱敏完整邮箱
    def _mask_plain_email(match: re.Match[str]) -> str:
        raw = match.group(0)
        return raw if "***" in raw else "[邮箱已合规屏蔽]"

    return _EMAIL_SCRUB_RE.sub(_mask_plain_email, cleaned)


def filter_valid_citations(answer_text: str, evidence_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Citation Verifier：仅返回在正文引用过且真实存在于本次 evidence_map 中的证据；若模型未显式标号则保留前 4 条核心证据。"""
    cited_tags: list[str] = []
    for m in _CITATION_TAG_RE.findall(answer_text or ""):
        tag = f"E{m}"
        if tag in evidence_map and tag not in cited_tags:
            cited_tags.append(tag)
    if cited_tags:
        return [evidence_map[t] for t in cited_tags]
    return list(evidence_map.values())[:4]


def _render_deterministic_fallback(state: CopilotGraphState) -> str:
    """当所有免费大模型槽位耗尽或离线时，把工具观测数据渲染为工整可读的 Markdown 分析报告。"""
    if state.get("intent") == "blind_pii_refuse":
        return (
            "### 盲筛隐私保护拦截\n\n"
            "当前处于**面试官盲筛（只读）模式**，系统已物理隔离实名隐私档案，"
            "无法查询或输出候选人的真实姓名、手机号、邮箱或证件号。\n\n"
            "- 如需查看简历能力与项目真伪，请直接使用匿名编号（如「候选人 001」）提问；\n"
            "- 如需查看实名联系方式，请由授权 HR 管理员登录并经审计留痕后查看。"
        )
    if state.get("blocked_admin_intent"):
        return (
            f"### 权限边界提示\n\n{state['blocked_admin_intent']}\n\n"
            "请先在左上角或顶栏切换并登录 **HR 管理员模式**，即可在受控确认卡片机制下使用该能力。"
        )

    obs = state.get("tool_observations") or []
    if not obs:
        return "当前未检索到匹配的业务数据，请先选择岗位或打开候选人详情后再提问。"

    parts: list[str] = []
    for item in obs:
        tname = item.get("tool")
        data = item.get("data") or {}
        if tname == "get_candidate_evidence" and data.get("found"):
            dims = data.get("dimensionScores") or {}
            ev_tags = " ".join(
                f"[依据{k[1:] if k.upper().startswith('E') else k}]"
                for k in list((state.get("evidence_map") or {}).keys())[:4]
            )
            cand_label = format_candidate_display(data["candidateCode"])
            parts.append(
                f"### {cand_label} 深度核验分析（{data['effectiveScore']:.1f} 分 · {data['tier']}）\n\n"
                f"- **当前阶段**：{data['pipelineStage']} · **学历院校**：{data.get('school') or '未披露'}\n"
                f"- **四维得分**：专业能力 `{dims.get('skill', 0)}` / 项目业绩 `{dims.get('project', 0)}` / "
                f"工作经验 `{dims.get('experience', 0)}` / 教育背景 `{dims.get('education', 0)}`\n"
                f"- **核心摘要**：{data.get('aiSummary') or '无'} {ev_tags}\n"
            )
            risks = data.get("riskPoints") or []
            if risks:
                parts.append("**重点核查疑点与建议追问**：\n" + "\n".join(f"- {r}" for r in risks[:4]))
        elif tname == "compare_candidates_pk":
            cands = data.get("candidates") or []
            if not cands:
                parts.append("当前岗位暂无可供横向对比的候选人。")
            else:
                lines = [
                    f"### 「{data.get('jobTitle', '')}」多候选人横向对比矩阵\n",
                    "| 候选人 | 综合分 | 推荐档位 | 阶段 | 专业/项目/经验/学历 | 核心技能 | 关键风险 |",
                    "| :--- | :---: | :---: | :---: | :---: | :--- | :--- |",
                ]
                for c in cands:
                    d = c.get("dimensionScores") or {}
                    dim_txt = f"{d.get('skill', 0)}/{d.get('project', 0)}/{d.get('experience', 0)}/{d.get('education', 0)}"
                    skills_txt = "、".join((c.get("matchedSkills") or [])[:5]) or "-"
                    risk_txt = (c.get("topRisks") or ["无显著风险"])[0][:45]
                    c_label = format_candidate_display(c["candidateCode"])
                    lines.append(
                        f"| **{c_label}** | **{c['effectiveScore']:.1f}** | {c['tier']} | "
                        f"{c['pipelineStage']} | {dim_txt} | {skills_txt} | {risk_txt} |"
                    )
                lines.append(
                    f"\n**约面优先级建议**：建议优先安排 **{format_candidate_display(cands[0]['candidateCode'])}**（{cands[0]['effectiveScore']:.1f} 分）。"
                )
                parts.append("\n".join(lines))
        elif tname == "hybrid_search_candidates":
            matches = data.get("matches") or []
            if not matches:
                parts.append(f"在「{data.get('jobTitle', '')}」中未找到同时满足全部条件的候选人，建议适当放宽分数或学历条件。")
            else:
                lines = [f"### 混合语义检索命中结果（共 {len(matches)} 人）\n"]
                for idx, m in enumerate(matches, start=1):
                    lines.append(
                        f"{idx}. **{m['candidateCode']}**（综合 `{m['effectiveScore']}` 分 · 语义匹配 `{m['semanticMatchPct']}%` · {m['pipelineStage']}）\n"
                        f"   - 院校：{m['school']} · 命中技能：{'、'.join(m['matchedSkills'][:5]) or '无'}\n"
                        f"   - 摘要：{m['aiSummary']}"
                    )
                parts.append("\n".join(lines))
        elif tname == "search_talent_pool_semantic":
            talents = data.get("talents") or []
            if not talents:
                parts.append("企业人才库当前暂无待激活的历史淘汰候选人。")
            else:
                lines = [f"### 企业人才库跨岗语义捞人结果（命中 {len(talents)} 位待激活遗珠）\n"]
                for idx, t in enumerate(talents, start=1):
                    lines.append(
                        f"{idx}. **{t['candidateCode']}**（原岗位：{t['sourceJobTitle']} · 语义匹配 `{t['similarityPct']}%` · 原分 `{t['lastScore']}`）\n"
                        f"   - 能力标签：{'、'.join(t['matchedSkills'][:5]) or '无'} · 沉淀原因：{t['eliminationReason'] or '原岗位匹配度不足'}"
                    )
                lines.append("\n可点击下方确认卡片打开企业人才库，核对后人工执行「一键复捞」。")
                parts.append("\n".join(lines))
        elif tname == "diagnose_job_funnel":
            lines = [
                f"### 「{data.get('jobTitle', '')}」招聘漏斗瓶颈诊断\n",
                f"- **候选人总数**：{data.get('totalCandidates', 0)} 人 · **平均分**：{data.get('averageScore', 0)} · **淘汰率**：`{data.get('rejectRatePct', 0)}%` · **硬门槛拦截**：{data.get('knockoutCount', 0)} 人",
            ]
            top_db = data.get("topKnockoutReasons") or []
            if top_db:
                lines.append("- **硬门槛主要拦路虎**：" + "；".join(f"{x['reason']}（{x['count']} 人）" for x in top_db))
            top_miss = data.get("topMissingSkills") or []
            if top_miss:
                lines.append("- **高频缺失必选技能**：" + "、".join(f"{x['skill']}（缺 {x['missingCount']} 人）" for x in top_miss))
            sim = data.get("whatIfSimulation") or {}
            if sim.get("enabled"):
                rec = sim.get("recoveredCandidates") or []
                codes = "、".join(
                    f"{format_candidate_display(x['candidateCode'])}({x['currentScore']}→{x['simulatedScore']})"
                    for x in rec
                )
                lines.append(
                    f"\n**规则放宽模拟试算**：预计可从淘汰池捞回 **{sim.get('recoveredCount', 0)} 人**"
                    + (f"（{codes}）" if codes else "。")
                )
            parts.append("\n".join(lines))
        elif tname == "prepare_batch_email_draft":
            cands = data.get("candidates") or []
            skipped = data.get("skippedAlreadySent") or []
            if not cands:
                parts.append(
                    f"未筛出符合条件且尚未发信的候选人。"
                    + (f"（以下候选人已发过同类邮件并被幂等保护跳过：{'、'.join(skipped)}）" if skipped else "")
                )
            else:
                lines = [
                    f"### 批量发信人工确认草案（共 {len(cands)} 人）\n",
                    "依据 Human-in-the-Loop 原则，系统**不会自动对外发信**。已为您整理目标人选如下：",
                ]
                for c in cands:
                    lines.append(f"- **{c['candidateCode']}**（{c['effectiveScore']} 分 · {c['tier']} · {c['pipelineStage']}）")
                if skipped:
                    lines.append(f"\n> 已自动跳过重复发信对象：{'、'.join(skipped)}")
                lines.append("\n请点击下方**操作确认卡**拉起发信弹窗核对正文与会议信息后人工确认发送。")
                parts.append("\n".join(lines))
        elif tname == "prepare_offer_reminder_draft":
            offers = data.get("pendingOffers") or []
            if not offers:
                parts.append("当前没有满足条件的待审批 Offer，审批流运转顺畅。")
            else:
                lines = [f"### 待审批 Offer 催办巡检结果（共 {len(offers)} 份）\n"]
                for o in offers:
                    lines.append(
                        f"- **{o['offerNumber']}**（{o['candidateCode']} · {o['jobTitle']} · {o['jobLevel']} · 已等待 `{o['waitedHours']}h`）\n"
                        f"  当前卡在第 {o['currentStepOrder']} 级 **{o['approverRole']}（{o['approverName']} · {o['approverEmailMasked']}）**，已催办 {o['remindCount']} 次"
                    )
                lines.append("\n请点击下方确认卡片打开 Offer 审批中心，核对后点击「一键催审批」。")
                parts.append("\n".join(lines))

    return "\n\n".join(parts) or item.get("summary", "分析完成。")


def _build_synthesizer_messages(state: CopilotGraphState) -> list[dict[str, str]]:
    """构建严格受证据约束、控 Token 预算的流式生成 Prompt。"""
    role_desc = "HR 管理员" if state["role_mode"] == "hr_admin" else "面试官（盲筛只读）"
    obs_json = json.dumps(state.get("tool_observations") or [], ensure_ascii=False)
    if len(obs_json) > _MAX_CONTEXT_CHARS:
        obs_json = obs_json[:_MAX_CONTEXT_CHARS] + "...(已按预算截断)"

    ev_list = [
        f"[依据{tag[1:] if tag.upper().startswith('E') else tag}] "
        f"({format_candidate_display(ev.get('candidateCode'))}/{ev.get('section')}): {ev.get('quote')}"
        for tag, ev in list((state.get("evidence_map") or {}).items())[:8]
    ]
    ev_block = "\n".join(ev_list) if ev_list else "（本次查询无单段原文锚点）"

    sys_prompt = (
        f"你是智筛(HireJudge)的企业级招聘智能体副驾驶，当前服务对象角色为：{role_desc}。\n"
        "严格遵守以下 6 条输出规范：\n"
        "1. 只能基于下方提供的【受控工具观测数据】回答，严禁编造简历中不存在的项目、数据或候选人信息；\n"
        "2. 引用具体履历事实时，请在句末标注对应的中文原文依据编号（如 [依据1]、[依据2]），严禁虚构不存在的编号，不要使用 [E1]、[E2] 等英文缩写；\n"
        "3. 严禁输出任何候选人真实姓名、未脱敏手机号、邮箱或证件号，统一使用清晰直观的中文匿名编号（如「候选人 001」「候选人 002」），不要直接输出 CAND-001、P0、Gap、PK、PII、What-If 等晦涩缩写；\n"
        "4. 若本次已生成前端操作确认卡片（发信、复捞或催办），请明确告知用户：系统遵循人工确认原则不会自动执行，请点击下方确认卡片核对后再操作；\n"
        "5. 输出使用清晰正式的中文 Markdown：横向对比优先使用 Markdown 表格，追问建议写明考察重点与风险信号，避免冗长客套；\n"
        "6. 严禁在回复的任何位置（包括标题、列表、表格与正文）使用表情符号（Emoji）、图标符号或颜文字，统一保持正式、克制的企业级书面风格。"
    )

    messages: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    for turn in (state.get("history") or [])[-6:]:
        messages.append({"role": turn["role"], "content": turn["content"][:500]})

    grounded_user = (
        f"【用户问题】\n{state.get('user_message', '')}\n\n"
        f"【可用原文证据索引】\n{ev_block}\n\n"
        f"【受控工具观测数据】\n{obs_json}"
    )
    messages.append({"role": "user", "content": grounded_user})
    return messages


async def _record_copilot_audit(state: CopilotGraphState, answer_preview: str) -> None:
    """将 HR 管理员触发的高敏 Copilot 工具查询记入不可篡改审计表 pii_audit_logs。"""
    if state.get("role_mode") != "hr_admin" or not state.get("touched_sensitive_admin_tool"):
        return
    try:
        pool = await get_db_pool()
        jid = None
        if state.get("active_job_id"):
            try:
                jid = UUID(str(state["active_job_id"]))
            except ValueError:
                jid = None
        tools_used = [t.get("tool") for t in (state.get("tool_traces") or [])]
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO pii_audit_logs (job_id, candidate_code, action, role_mode, view_epoch, reason, details)
                VALUES ($1, NULL, 'copilot_query', $2, $3, $4, $5::jsonb)
                """,
                jid,
                state["role_mode"],
                int(state.get("view_epoch") or 1),
                f"HR 管理员通过招聘智能体执行受控检索/草案生成：{', '.join(str(t) for t in tools_used)}",
                json.dumps(
                    {
                        "sessionId": state.get("session_id"),
                        "operator": state.get("authenticated_user") or "hr_admin",
                        "tools": tools_used,
                        "actionCardCount": len(state.get("action_cards") or []),
                        "queryPreview": (state.get("user_message") or "")[:120],
                        "answerLength": len(answer_preview),
                    },
                    ensure_ascii=False,
                ),
            )
    except Exception as exc:
        logger.warning("Copilot audit log insert skipped: %s", exc)


def _sse_frame(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def run_copilot_stream(
    *,
    session_id: str | None,
    role_mode: Literal["interviewer_blind", "hr_admin"],
    view_epoch: int,
    authenticated_user: str | None,
    scope: Literal["candidate", "job", "global"],
    active_job_id: str | None,
    active_candidate_id: str | None,
    selected_candidate_ids: list[str],
    user_message: str,
) -> AsyncIterator[str]:
    """
    执行完整五节点招聘智能体编排并逐帧产出标准 SSE 文本流：
    事件序列：status -> tool_trace* -> status -> delta* -> citations -> action_card* -> done。
    """
    t0 = time.perf_counter()
    sid = (session_id or "").strip() or f"cp_{uuid4().hex[:12]}"

    yield _sse_frame("status", {"phase": "guard", "message": "正在校验视角权限与问题上下文..."})

    init_state: CopilotGraphState = {
        "session_id": sid,
        "role_mode": role_mode,
        "view_epoch": view_epoch,
        "authenticated_user": authenticated_user,
        "scope": scope,
        "active_job_id": active_job_id,
        "active_candidate_id": active_candidate_id,
        "selected_candidate_ids": selected_candidate_ids[:5],
        "user_message": user_message.strip(),
    }

    # 1~3. 顺序流式执行 LangGraph 前三节点（context_guard -> router_planner -> tool_executor）
    merged_state: CopilotGraphState = dict(init_state)
    async for update in _PLAN_EXEC_GRAPH.astream(init_state, stream_mode="updates"):
        for node_name, patch in update.items():
            if isinstance(patch, dict):
                merged_state.update(patch)
            if node_name == "context_guard":
                yield _sse_frame("status", {"phase": "planning", "message": "正在识别意图并规划受控数据工具..."})
            elif node_name == "router_planner":
                planned_calls = merged_state.get("tool_calls") or []
                if planned_calls:
                    labels = "、".join(
                        TOOL_CATALOG.get(str(c.get("name")), {}).get("label", str(c.get("name")))
                        for c in planned_calls
                    )
                    yield _sse_frame("status", {"phase": "executing", "message": f"正在并发执行：{labels}..."})
            elif node_name == "tool_executor":
                for trace in merged_state.get("tool_traces") or []:
                    yield _sse_frame("tool_trace", trace)

    # 4. 流式生成回答（若命中盲筛拒绝/越权拦截，或免费模型池耗尽/离线，自动走确定性回复）
    intent = merged_state.get("intent") or ""
    evidence_map = merged_state.get("evidence_map") or {}
    action_cards = merged_state.get("action_cards") or []
    full_chunks: list[str] = []
    model_slot: str | None = None
    degraded = False

    if intent in ("blind_pii_refuse", "blocked_admin"):
        fallback_text = _render_deterministic_fallback(merged_state)
        full_chunks.append(fallback_text)
        yield _sse_frame("delta", {"text": fallback_text})
    else:
        ev_count = len(evidence_map)
        yield _sse_frame(
            "status",
            {
                "phase": "synthesizing",
                "message": (
                    f"已提取 {ev_count} 条脱敏证据锚点，正在流式生成分析..."
                    if ev_count > 0
                    else "数据检索完成，正在流式生成结构化分析..."
                ),
            },
        )
        messages = _build_synthesizer_messages(merged_state)
        try:
            async for evt_type, val in stream_llm_chat_with_model(messages=messages, temperature=0.2, max_tokens=1600):
                if evt_type == "slot":
                    model_slot = val
                elif evt_type == "delta":
                    safe_piece = scrub_output_pii(val)
                    full_chunks.append(safe_piece)
                    yield _sse_frame("delta", {"text": safe_piece})
        except AllFreeModelsExhaustedError:
            degraded = True
        except Exception as exc:
            logger.warning("Copilot stream synthesis error, falling back to deterministic formatter: %s", exc)
            degraded = True

        if not full_chunks:
            degraded = True
            fallback_text = scrub_output_pii(_render_deterministic_fallback(merged_state))
            full_chunks.append(fallback_text)
            yield _sse_frame("delta", {"text": fallback_text})

    # 5. Layer 4 后置安全双检（二次整段脱敏校验 + Citation Verifier）+ 记忆持久化 + 审计
    full_answer = scrub_output_pii("".join(full_chunks))
    valid_citations = filter_valid_citations(full_answer, evidence_map)
    if valid_citations:
        yield _sse_frame("citations", {"items": valid_citations})

    for card in action_cards:
        yield _sse_frame("action_card", card)

    await _save_session_turn(role_mode, view_epoch, sid, user_message.strip(), full_answer)
    await _record_copilot_audit(merged_state, full_answer)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    yield _sse_frame(
        "done",
        {
            "sessionId": sid,
            "modelSlot": model_slot,
            "degraded": degraded,
            "latencyMs": elapsed_ms,
            "intent": intent,
        },
    )
