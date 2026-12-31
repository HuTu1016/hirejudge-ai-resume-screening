"""
OmniSupervisor 总控智能体与 LangGraph 检查点编排引擎：
1. 唯一对话与任务入口：不局限于简历，先做意图识别——通用闲聊直接作答，企业制度/联网调研路由至 ResearchAgent，
   Excel/文档分析路由至 DataAgent，岗位/简历/匹配/报告/外联按需动态组合 5 个招聘子智能体；
2. 唯一写操作闸门入口（submit_action）：子智能体只产出 ActionProposal，必须由总控经 submit_action 过权限闸门；
3. 双节点状态图（supervisor_turn <-> approval_gate）：
   - 当写操作需要人工确认时，在独立的 approval_gate 节点调用 LangGraph interrupt() 持久化冻结至 Postgres Checkpointer；
   - 经 POST /api/v1/agent/runs/{thread_id}/resume 重验身份（jti + view_epoch + hr_admin）后通过 Command(resume=...) 无缝恢复后续推理！
"""

import asyncio
from collections.abc import AsyncIterator
import contextvars
from datetime import datetime, timedelta, timezone
import json
import logging
import re
import time
from typing import Any, Literal, TypedDict
from uuid import UUID, uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from agents.action_executor import (
    ACTION_CATALOG,
    build_action_preview,
    execute_approved_action,
    looks_like_raw_cli_dump,
    resolve_action_display_label,
    sanitize_user_visible_run_error,
)
from agents.artifact_kit import (
    INTERACTIVE_OFFICE_ARTIFACT_PROMPT,
    detect_truncated_html_in_markdown,
    heal_broken_markdown_artifacts,
)
from agents.llm_client import call_llm_with_tools, generate_thread_title_llm
from agents.thread_meta import load_thread_titles, sanitize_thread_title, save_thread_title
from agents.runtime.checkpoint import get_agent_checkpointer
from agents.runtime.context import EventEmitter, ExecutionMode, RoleMode, RunContext, TokenBudget
from agents.runtime.guards import (
    TaintState,
    filter_valid_citations,
    scrub_output_pii,
    validate_memory_bias_free,
)
from agents.runtime.loop import execute_registered_tool, record_stage_step, run_agent_loop
from agents.runtime.policy import (
    create_pending_action_record,
    decide_action_policy,
    get_execution_mode_for_jti,
    write_agent_audit_log,
)
from agents.runtime.registry import (
    ADMIN_ONLY,
    ALL_ROLES,
    Risk,
    ToolResult,
    get_allowed_domain_tools,
    openai_tool_schema,
    register_tool,
)
from agents.runtime.undo import execute_undo_action
from agents.specialists import SPECIALISTS
from agents.tools.dingtalk_tools import (
    get_dingtalk_user_status,
    is_dingtalk_cli_readonly_verified,
    logout_dingtalk_user,
    normalize_dingtalk_argv,
    run_dingtalk_cli_subprocess,
    start_dingtalk_user_login,
    validate_dingtalk_cli_args,
)
from agents.tools.lark_tools import (
    complete_lark_user_login,
    get_lark_init_status,
    get_lark_user_status,
    is_lark_cli_readonly,
    logout_lark_user,
    normalize_lark_argv,
    run_lark_cli_subprocess,
    start_lark_init_new,
    start_lark_user_login,
    validate_lark_cli_args,
)
from agents.tools.wecom_tools import (
    get_wecom_user_status,
    is_wecom_cli_readonly,
    logout_wecom_user,
    normalize_wecom_argv,
    run_wecom_cli_subprocess,
    start_wecom_user_login,
    validate_wecom_cli_args,
)
from core.config import get_settings
from core.exceptions import AllFreeModelsExhaustedError
from core.security import RequestContext
from core.workbenches import WORKBENCH_CATALOG, WorkbenchId, normalize_workbench_id
from db.cache import cache_client
from db.pool import get_db_pool
from pipeline.personal_rules_engine import assemble_personal_prompt_context

logger = logging.getLogger(__name__)

_HABIT_SUGGESTION_RE = re.compile(r"<!--\s*HABIT_SUGGESTION:\s*(.+?)\s*-->", re.DOTALL)

_PII_PROBE_RE = re.compile(
    r"(真实姓名|叫什么名字|手机号|电话号码|联系方式|邮箱地址|身份证|微信号|解敏|candidate_pii_vault)",
    re.IGNORECASE,
)

_HIRING_INTENT_HANDOFF_RE = re.compile(
    r"(筛选简历|简历筛选|初筛候选人|对比候选人|候选人\s*\d+|CAND-\d+|招聘漏斗|在招岗位|新建招聘岗位|调整岗位权重|发送面试邀请|约面邮件|发\s*offer|定薪审批|催\s*offer|人才库复捞|跨岗捞人|批量婉拒|面评录入|面试出题)",
    re.IGNORECASE,
)

# 通过 ContextVar 在当前协程树向 LangGraph 节点传递实时 SSE 发射器与不可序列化的内存凭据（严禁将 bearer_token 落盘进 Postgres checkpoint！）
_ACTIVE_RUNTIME_BINDING: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "_ACTIVE_RUNTIME_BINDING",
    default=None,
)


class _ApprovalInterruptSignal(Exception):
    """内部信号：通知 supervisor_turn_node 立即将控制权移交给 approval_gate_node 执行 interrupt()。"""

    def __init__(self, pending_payload: dict[str, Any]) -> None:
        super().__init__("Approval interrupt requested")
        self.pending_payload = pending_payload


# =============================================================================
# OmniSupervisor 专属 8 个元工具（domain='supervisor'）
# =============================================================================


class PlanItemInput(BaseModel):
    id: str = Field(..., description="步骤短编号，如 s1, s2")
    title: str = Field(..., description="步骤标题（简短直观，建议 6~20 字）")
    status: Literal["pending", "in_progress", "done", "failed", "skipped"] = Field(default="pending")


class PlanTasksArgs(BaseModel):
    items: list[PlanItemInput] = Field(..., min_length=1, max_length=8, description="多步骤执行计划列表")


async def _advance_plan_after_step(ctx: RunContext, emit: EventEmitter | None) -> None:
    """在子智能体完成一次阶段性委派后，若计划清单仍有进行中/待办项则平滑推进一项并推送实时勾选进度。"""
    if not ctx.plan_items:
        return
    in_prog_idx = next((i for i, it in enumerate(ctx.plan_items) if it.get("status") == "in_progress"), None)
    pending_indices = [i for i, it in enumerate(ctx.plan_items) if it.get("status") == "pending"]
    if in_prog_idx is not None and pending_indices:
        updated = [dict(it) for it in ctx.plan_items]
        updated[in_prog_idx]["status"] = "done"
        next_idx = next((i for i in pending_indices if i > in_prog_idx), pending_indices[0])
        updated[next_idx]["status"] = "in_progress"
        ctx.plan_items = updated
        if emit is not None:
            await emit("plan", {"items": ctx.plan_items})


@register_tool(
    name="plan_tasks",
    description="为多步骤分析、对比评估、文档生成或跨领域任务创建/更新执行计划清单（前端实时展示勾选卡片）",
    args_model=PlanTasksArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_plan_tasks(args: PlanTasksArgs, ctx: RunContext) -> ToolResult:
    had_plan = bool(ctx.plan_items)
    items = [it.model_dump() for it in args.items]
    # 首次建表时若模型全部标为 pending，自动将第 1 步置为 in_progress 以便前端立即呈现执行进度
    if not had_plan and items and all(it.get("status") == "pending" for it in items):
        items[0]["status"] = "in_progress"
    ctx.plan_items = items
    binding = _ACTIVE_RUNTIME_BINDING.get()
    emit: EventEmitter | None = binding.get("emit") if binding else None
    if emit is not None:
        await emit("plan", {"items": ctx.plan_items})
    done_cnt = sum(1 for it in ctx.plan_items if it.get("status") == "done")
    summary = (
        f"已更新执行计划进度（完成 {done_cnt}/{len(ctx.plan_items)} 步）"
        if had_plan
        else f"已制定 {len(ctx.plan_items)} 步执行计划"
    )
    return ToolResult(
        ok=True,
        summary=summary,
        data={"items": ctx.plan_items},
    )


SpecialistName = Literal["job", "resume", "matching", "summary", "outreach", "personal", "data", "research"]


class DelegateArgs(BaseModel):
    agent: SpecialistName = Field(
        ...,
        description="目标子智能体：job(岗位规则)/resume(文档时间线取证)/matching(搜证评分找人)/summary(PK面试题周报)/outreach(邮件Offer)/personal(个人待办目标与学习资料)/data(表格文档分析)/research(企业制度与联网调研)",
    )
    task: str = Field(..., min_length=4, description="委派给子智能体的明确任务描述与上下文参数")
    acceptance_criteria: str = Field(default="返回结构化事实结论", description="期望返回的数据或提案标准")


async def _run_single_delegation(agent_key: SpecialistName, task: str, criteria: str, ctx: RunContext) -> ToolResult:
    wb_spec = WORKBENCH_CATALOG.get(ctx.workspace_id, WORKBENCH_CATALOG["hiring"])
    if agent_key not in wb_spec.allowed_agent_domains:
        return ToolResult(
            ok=False,
            summary=f"当前位于「{wb_spec.name}」，不开放招聘专属子智能体「{agent_key}」。",
            hint="请友好提示用户切换到「智筛 · 简历筛选工作台」处理简历筛选、候选人对比、面试与 Offer 等招聘任务。",
        )
    settings = get_settings()
    if ctx.total_delegations >= settings.agent_max_delegations:
        return ToolResult(
            ok=False,
            summary=f"已达单次运行总委派上限（{settings.agent_max_delegations} 次），请基于已有结论汇总回答。",
        )
    pair_cnt = ctx.delegation_counts.get(agent_key, 0)
    if pair_cnt >= 2:
        return ToolResult(
            ok=False,
            summary=f"子智能体 '{agent_key}' 在本轮已被调用 2 次（防循环踢皮球上限 R12），禁止再次重复委派。",
            hint="请直接根据前两次返回的数据向用户输出结论。",
        )
    if agent_key == "outreach" and ctx.role_mode != "hr_admin":
        return ToolResult(
            ok=False,
            summary="权限边界提示：邮件触达与 Offer 流程仅限 HR 管理员视角调用。",
            hint="请告知用户先切换登录 HR 管理员模式。",
        )

    spec = SPECIALISTS[agent_key]
    ctx.total_delegations += 1
    ctx.delegation_counts[agent_key] = pair_cnt + 1

    binding = _ACTIVE_RUNTIME_BINDING.get()
    emit: EventEmitter | None = binding.get("emit") if binding else None

    clean_task = re.sub(
        r"[（(]?\s*(?:jobId|candidateId|fileId|threadId)\s*[=：:]\s*[0-9a-f-]{8,36}\s*[）)]?[，,、;；]?",
        "",
        task,
        flags=re.IGNORECASE,
    )
    task_short = " ".join(clean_task.split()).strip("，,、;； ")
    if len(task_short) > 68:
        task_short = task_short[:65] + "…"
    await record_stage_step(
        ctx,
        emit,
        stage="orchestration",
        agent="OmniSupervisor",
        name="delegate",
        summary=f"调度「{spec.label}」处理：{task_short or spec.label}",
        detail=f"验收标准：{criteria[:120]}" if criteria else None,
    )

    full_sub_task = f"【子任务】{task}\n【验收要求】{criteria}"
    outcome = await run_agent_loop(spec, full_sub_task, ctx, emit=emit)
    if outcome.stopped_reason in ("completed", "degraded"):
        await _advance_plan_after_step(ctx, emit)
    reason_cn = {
        "completed": "已完成",
        "degraded": "规则兜底完成",
        "max_steps": "已达步数上限",
        "budget_exceeded": "已达额度上限",
    }.get(outcome.stopped_reason, outcome.stopped_reason)
    return ToolResult(
        ok=True,
        summary=f"{spec.label}：{reason_cn}",
        data={
            "agent": spec.name,
            "conclusion": outcome.final_text,
            "observationsCount": len(outcome.observations),
            "pendingProposals": [p.to_dict() for p in outcome.proposals],
        },
    )


@register_tool(
    name="delegate",
    description="将专业领域子任务委派给单个子智能体（job/resume/matching/summary/outreach/data/research）独立循环执行",
    args_model=DelegateArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_delegate(args: DelegateArgs, ctx: RunContext) -> ToolResult:
    return await _run_single_delegation(args.agent, args.task, args.acceptance_criteria, ctx)


class DelegateParallelArgs(BaseModel):
    tasks: list[DelegateArgs] = Field(..., min_length=2, max_length=3, description="最多 3 个并行委派子任务")


@register_tool(
    name="delegate_parallel",
    description="并发委派 2~3 个互不依赖的子智能体同时工作（如同时查企业制度 + 分析 Excel 表格，或同时检索岗位 + 汇总漏斗）",
    args_model=DelegateParallelArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_delegate_parallel(args: DelegateParallelArgs, ctx: RunContext) -> ToolResult:
    limit = max(1, get_settings().agent_parallel_limit)
    batch = args.tasks[:limit]
    binding = _ACTIVE_RUNTIME_BINDING.get()
    emit: EventEmitter | None = binding.get("emit") if binding else None
    labels = "、".join(SPECIALISTS[t.agent].label for t in batch if t.agent in SPECIALISTS)
    await record_stage_step(
        ctx,
        emit,
        stage="orchestration",
        agent="OmniSupervisor",
        name="delegate_parallel",
        summary=f"并行调度 {len(batch)} 个子智能体协同处理：{labels}",
    )
    results = await asyncio.gather(
        *(_run_single_delegation(t.agent, t.task, t.acceptance_criteria, ctx) for t in batch)
    )
    items = [
        {"agent": b.agent, "ok": r.ok, "summary": r.summary, "data": r.data}
        for b, r in zip(batch, results)
    ]
    return ToolResult(
        ok=all(r.ok for r in results),
        summary=f"已完成 {len(items)} 项并行子智能体委派",
        data={"parallelResults": items},
    )


class SubmitActionArgs(BaseModel):
    action_name: str = Field(..., description="写动作名称（来自子智能体 proposal 的 actionName，如 create_job / send_interview_invites 等）")
    args: dict[str, Any] = Field(default_factory=dict, description="动作完整参数对象")


@register_tool(
    name="submit_action",
    description="【全系统唯一写操作入口】将子智能体产出的写操作提案提交至权限闸门（按 Request Review / Turbo 及风险等级自动执行或挂起等待人工审批）",
    args_model=SubmitActionArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_submit_action(args: SubmitActionArgs, ctx: RunContext) -> ToolResult:
    act_name = args.action_name.strip()
    defn = ACTION_CATALOG.get(act_name)
    if defn is None:
        return ToolResult(
            ok=False,
            summary=f"未知的写操作 '{act_name}'",
            hint=f"合法动作名：{', '.join(ACTION_CATALOG.keys())}",
        )

    wb_spec = WORKBENCH_CATALOG.get(ctx.workspace_id, WORKBENCH_CATALOG["hiring"])
    if wb_spec.allowed_actions is not None and act_name not in wb_spec.allowed_actions:
        return ToolResult(
            ok=False,
            summary=f"当前位于「{wb_spec.name}」，无法执行招聘域写动作 '{act_name}'。",
            hint="请引导用户切换至「智筛 · 简历筛选工作台」后再执行该招聘操作。",
        )

    decision = decide_action_policy(defn.risk, ctx, action_name=act_name)
    if decision == "deny":
        return ToolResult(
            ok=False,
            summary=f"权限拦截：当前处于 {ctx.role_mode} 视角，禁止执行写动作 '{act_name}'（需登录 HR 管理员）。",
        )

    binding = _ACTIVE_RUNTIME_BINDING.get() or {}
    emit: EventEmitter | None = binding.get("emit")
    cur_call_id = str(binding.get("current_tool_call_id") or "call_submit")

    if decision == "execute":
        exec_res = await execute_approved_action(act_name, args.args, ctx)
        if not exec_res.get("ok"):
            return ToolResult(ok=False, summary=f"执行 {act_name} 失败: {exec_res.get('error')}", data=exec_res)
        if emit is not None:
            await emit("action_executed", exec_res)
        return ToolResult(
            ok=True,
            summary=f"已执行动作「{defn.label}」（模式：{ctx.execution_mode}）",
            data=exec_res,
        )

    # decision == "interrupt"：落库待审批记录并抛出内部挂起信号，转交 approval_gate_node 持久化冻结
    assert ctx.run_id is not None
    matching_prop = next((p for p in reversed(ctx.proposals) if p.action_name == act_name), None)
    preview = matching_prop.preview if (matching_prop and matching_prop.preview) else build_action_preview(act_name, args.args)
    editable = matching_prop.editable_fields if (matching_prop and matching_prop.editable_fields) else defn.editable_fields

    action_id = await create_pending_action_record(
        run_id=ctx.run_id,
        thread_id=ctx.thread_id,
        action_name=act_name,
        risk=defn.risk,
        args=args.args,
        preview=preview,
        editable_fields=editable,
        ctx=ctx,
    )
    display_label = resolve_action_display_label(act_name, args.args)
    pending_payload = {
        "actionId": str(action_id),
        "toolCallId": cur_call_id,
        "action": act_name,
        "label": display_label,
        "risk": defn.risk.value,
        "args": args.args,
        "preview": preview,
        "editableFields": editable,
        "reasonHint": (
            "检测到会话曾读取外部网页或存在异常风险，已自动降级为人工确认"
            if (ctx.execution_mode == "turbo" and (ctx.taint.web_content or ctx.taint.injection))
            else (
                "特权敏感操作强制要求人工确认"
                if defn.risk == Risk.PRIVILEGED
                else "请核对以下关键信息，确认无误后点击「批准执行」"
            )
        ),
    }
    raise _ApprovalInterruptSignal(pending_payload)


class AskUserArgs(BaseModel):
    question: str = Field(..., description="向用户提出的澄清问题")
    options: list[str] = Field(default_factory=list, description="可选的快捷回答选项（2~4项）")


@register_tool(
    name="ask_user",
    description="当用户指令存在关键歧义（如未指明对哪个岗位或哪位候选人执行高敏操作）时，结构化输出澄清问题",
    args_model=AskUserArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_ask_user(args: AskUserArgs, _ctx: RunContext) -> ToolResult:
    return ToolResult(
        ok=True,
        summary="已生成澄清提问，请直接将该问题和选项礼貌呈现给用户并结束本轮。",
        data={"question": args.question, "options": args.options},
    )


class MemoryReadArgs(BaseModel):
    scope: str = Field(default="global", description="偏好作用域，默认 global")


@register_tool(
    name="memory_read",
    description="读取已保存的工作流长期办公偏好（如汇报格式、常用面试官、默认邮件签名；不含任何评分偏见）",
    args_model=MemoryReadArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_memory_read(args: MemoryReadArgs, ctx: RunContext) -> ToolResult:
    cur_ws = ctx.workspace_id or "hiring"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT mem_key, mem_value, updated_at
            FROM agent_memories
            WHERE scope = $1 AND workspace_id IN ('global', $2)
            ORDER BY updated_at DESC
            LIMIT 20
            """,
            args.scope,
            cur_ws,
        )
    items = {r["mem_key"]: r["mem_value"] for r in rows}
    return ToolResult(ok=True, summary=f"读取到 {len(items)} 条办公偏好记忆", data={"memories": items})


class MemoryWriteArgs(BaseModel):
    key: str = Field(..., min_length=2, max_length=80, description="偏好键名，如 report_format / default_interviewer")
    value: str = Field(..., min_length=1, max_length=400, description="偏好内容（严禁包含候选人性别/年龄/婚育等群体歧视规则）")
    scope: str = Field(default="global")


@register_tool(
    name="memory_write",
    description="经偏见过滤与权限闸门保存长期办公偏好记忆（仅限 HR 管理员，严禁存候选人歧视偏好）",
    args_model=MemoryWriteArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="supervisor",
)
async def tool_memory_write(args: MemoryWriteArgs, ctx: RunContext) -> ToolResult:
    ok, err = validate_memory_bias_free(args.key, args.value)
    if not ok:
        return ToolResult(ok=False, summary=err or "偏见过滤拦截", error=err)
    return await tool_submit_action(
        SubmitActionArgs(
            action_name="memory_write",
            args={"scope": args.scope, "key": args.key, "value": args.value},
        ),
        ctx,
    )


class UndoActionArgs(BaseModel):
    ledger_id: str = Field(..., description="要撤销的动作账本 UUID (ledgerId)")


@register_tool(
    name="undo_action",
    description="在撤销时间窗口内对已执行的可逆内部写操作执行登记的反向补偿撤销",
    args_model=UndoActionArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="supervisor",
)
async def tool_undo_action(args: UndoActionArgs, ctx: RunContext) -> ToolResult:
    req_ctx = RequestContext(
        role_mode=ctx.role_mode,
        view_epoch=ctx.view_epoch,
        admin_scope=ctx.is_admin,
        authenticated_user=ctx.authenticated_user,
        token_jti=ctx.token_jti,
    )
    res = await execute_undo_action(
        ledger_id=UUID(args.ledger_id.strip()),
        req_ctx=req_ctx,
        bearer_token=ctx.bearer_token,
    )
    return ToolResult(ok=True, summary=f"已成功撤销动作 {res['originalAction']}", data=res)


class ReadKbDocArgs(BaseModel):
    document_id: str | None = Field(
        default=None,
        description="平台本地企业知识库文档 UUID（优先使用本轮上下文给出的 document_id）",
    )
    title: str | None = Field(
        default=None,
        description="可选：按平台本地知识库文档标题精确或模糊匹配（如「公司管理制度-v1-0版意见征集稿」）",
    )
    offset: int = Field(default=0, ge=0, description="分段通读长文档时的起始字符偏移量（默认 0；续读传上一次返回的 nextOffset）")
    max_chars: int = Field(default=18000, ge=1000, le=24000, description="单次返回的最大正文字数（默认 18000，上限 24000）")


_KB_TOC_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$", re.MULTILINE)
_BOOK_TITLE_MENTION_RE = re.compile(r"《([^《》\n]{2,100})》")


@register_tool(
    name="read_kb_doc",
    description=(
        "直接读取本平台本地数据库（kb_documents）中已上传的企业知识库文档全文与目录大纲（支持长文档按 offset 分段通读，毫秒级直出）。"
        "凡用户通过 @ 引用知识库文档、点击「问智能体」或询问本平台已上传的制度/手册全文时，必须优先调用本工具，严禁跑去飞书/钉钉/企业微信搜索！"
        "若不传 document_id 和 title，则列出当前工作台可见的全部本地知识库文档清单。"
    ),
    args_model=ReadKbDocArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="supervisor",
)
async def tool_read_kb_doc(args: ReadKbDocArgs, ctx: RunContext) -> ToolResult:
    can_hiring = ctx.system_role != "member"
    target_id_raw = (args.document_id or "").strip()
    if not target_id_raw and not (args.title or "").strip() and ctx.kb_document_ids:
        target_id_raw = ctx.kb_document_ids[0].strip()

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = None
        if target_id_raw:
            try:
                did = UUID(target_id_raw)
            except ValueError:
                return ToolResult(
                    ok=False,
                    summary=f"无效的本地知识库文档编号：{target_id_raw}",
                    error="INVALID_KB_DOC_ID",
                )
            row = await conn.fetchrow(
                """
                SELECT id::text AS id, title, category, workspace_id, source_name, chunk_count, uploaded_by, content_text, created_at
                FROM kb_documents
                WHERE id = $1 AND ($2::boolean OR workspace_id <> 'hiring')
                """,
                did,
                can_hiring,
            )
        elif (args.title or "").strip():
            title_q = args.title.strip()
            row = await conn.fetchrow(
                """
                SELECT id::text AS id, title, category, workspace_id, source_name, chunk_count, uploaded_by, content_text, created_at
                FROM kb_documents
                WHERE ($2::boolean OR workspace_id <> 'hiring')
                  AND (title = $1 OR title ILIKE $3)
                ORDER BY (title = $1) DESC, created_at DESC
                LIMIT 1
                """,
                title_q,
                can_hiring,
                f"%{title_q}%",
            )
        else:
            docs = await conn.fetch(
                """
                SELECT id::text AS id, title, category, workspace_id, source_name, chunk_count, length(content_text) AS chars, created_at
                FROM kb_documents
                WHERE ($1::boolean OR workspace_id <> 'hiring')
                ORDER BY created_at DESC
                LIMIT 30
                """,
                can_hiring,
            )
            items = [
                {
                    "documentId": r["id"],
                    "title": r["title"],
                    "category": r["category"],
                    "workspaceId": str(r["workspace_id"] or "global"),
                    "chunkCount": int(r["chunk_count"] or 0),
                    "totalChars": int(r["chars"] or 0),
                }
                for r in docs
            ]
            if not items:
                return ToolResult(
                    ok=True,
                    summary="当前平台本地知识库暂未上传任何文档，请提示用户先在「知识库与习惯」页面上传。",
                    data={"empty": True, "documents": []},
                )
            return ToolResult(
                ok=True,
                summary=f"平台本地知识库共有 {len(items)} 份文档，可传 document_id 或 title 调用 read_kb_doc 读取全文",
                data={"empty": False, "documents": items},
            )

    if row is None:
        return ToolResult(
            ok=False,
            summary="未在平台本地知识库找到指定文档（可能已被删除或无访问权限）",
            error="KB_DOC_NOT_FOUND",
            hint="可不传参数调用 read_kb_doc 查看当前平台本地知识库已有文档清单。",
        )

    full_text = str(row["content_text"] or "")
    total_chars = len(full_text)
    toc = [f"{m.group(1)} {m.group(2).strip()}" for m in _KB_TOC_RE.finditer(full_text)][:45]

    start = min(max(0, int(args.offset or 0)), total_chars)
    limit = max(1000, min(24000, int(args.max_chars or 18000)))
    end = min(total_chars, start + limit)
    if end < total_chars:
        # 尽量在换行边界截断，避免从条款句子中间拦腰劈断
        snap = full_text.rfind("\n", start + int(limit * 0.75), end)
        if snap > start:
            end = snap

    segment = full_text[start:end]
    has_more = end < total_chars
    return ToolResult(
        ok=True,
        summary=(
            f"已读取平台本地知识库《{row['title']}》第 {start}~{end} 字（共 {total_chars} 字"
            + (f"，剩余 {total_chars - end} 字可传 offset={end} 续读）" if has_more else "，已读完全文）")
        ),
        data={
            "documentId": row["id"],
            "title": row["title"],
            "category": row["category"],
            "workspaceId": str(row["workspace_id"] or "global"),
            "chunkCount": int(row["chunk_count"] or 0),
            "totalChars": total_chars,
            "offset": start,
            "returnedChars": len(segment),
            "hasMore": has_more,
            "nextOffset": end if has_more else None,
            "toc": toc,
            "content": segment,
        },
    )


async def _resolve_referenced_kb_docs(
    explicit_ids: list[str] | None,
    user_message: str,
    *,
    can_access_hiring: bool,
) -> tuple[list[str], str]:
    """解析本轮通过 @ 显式引用或书名号提及的平台本地知识库文档，生成强绑定上下文提示块。"""
    valid_uuids: list[UUID] = []
    for raw in (explicit_ids or [])[:6]:
        try:
            valid_uuids.append(UUID(str(raw).strip()))
        except ValueError:
            continue

    mentioned_titles = [
        m.group(1).strip()
        for m in _BOOK_TITLE_MENTION_RE.finditer(user_message or "")
        if m.group(1).strip()
    ][:4]

    if not valid_uuids and not mentioned_titles:
        return [], ""

    pool = await get_db_pool()
    matched: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    async with pool.acquire() as conn:
        if valid_uuids:
            rows = await conn.fetch(
                """
                SELECT id::text AS id, title, category, workspace_id, chunk_count, length(content_text) AS chars
                FROM kb_documents
                WHERE id = ANY($1::uuid[])
                  AND ($2::boolean OR workspace_id <> 'hiring')
                ORDER BY created_at DESC
                """,
                valid_uuids,
                can_access_hiring,
            )
            for r in rows:
                seen_ids.add(r["id"])
                matched.append(dict(r))

        for tq in mentioned_titles:
            rows = await conn.fetch(
                """
                SELECT id::text AS id, title, category, workspace_id, chunk_count, length(content_text) AS chars
                FROM kb_documents
                WHERE ($1::boolean OR workspace_id <> 'hiring')
                  AND (title = $2 OR title ILIKE $3)
                ORDER BY (title = $2) DESC, created_at DESC
                LIMIT 2
                """,
                can_access_hiring,
                tq,
                f"%{tq}%",
            )
            for r in rows:
                if r["id"] not in seen_ids:
                    seen_ids.add(r["id"])
                    matched.append(dict(r))

    if not matched:
        return [], ""

    ids = [m["id"] for m in matched]
    lines = [
        "【本轮已关联平台本地知识库文档（已存于本系统数据库，严禁去飞书/钉钉/企业微信搜索或下载！）】"
    ]
    for m in matched:
        lines.append(
            f'- document_id="{m["id"]}"｜标题：《{m["title"]}》｜全文 {int(m["chars"] or 0)} 字（{int(m["chunk_count"] or 0)} 个切片）'
        )
    lines.append(
        "【强制执行要求】上述文档已在本平台知识库就绪：请第一时间直接调用 `read_kb_doc(document_id=...)` 读取正文原文；"
        "若返回 `hasMore=true` 且用户要求全面/列出所有要点，必须立即用返回的 `nextOffset` 连续调用 `read_kb_doc` 通读完全文后再作系统梳理，严禁跳去调用 `lark_cli`/`dingtalk_cli`/`wecom_cli` 查找这份本地文档！"
    )
    return ids, "\n".join(lines) + "\n"


class LarkCliArgs(BaseModel):
    auth_action: Literal["", "status", "init_new", "init_status", "login_start", "login_status", "login_complete", "logout"] = Field(
        default="",
        description=(
            "可选的飞书个人隔离账号授权动作（严格绑定当前登录用户）："
            "status(检查当前用户飞书连接状态)、"
            "login_start(一键发起个人飞书扫码连接并生成二维码；无应用时自动引导 2 步完成)、"
            "login_status(查询个人扫码授权进度)、"
            "init_new(显式重新扫码创建个人飞书应用)、"
            "init_status(查询扫码建应用进度)、"
            "login_complete(用户回复已扫码后立即核验连接结果)、"
            "logout(断开当前用户的飞书绑定并清空个人凭据)。普通业务操作留空即可。"
        ),
    )
    args: list[str] = Field(
        default_factory=list,
        description="传给 lark-cli 的参数数组（不含 lark-cli 本身），如 ['auth', 'status']、['calendar', '+agenda']、['im', '+chat-search', '--query', '招聘']、['im', '+messages-send', '--chat-id', 'oc_xxx', '--text', '通知内容']",
    )
    command: str = Field(
        default="",
        description="可选：当未传 args 数组时，传入完整子命令字符串（如 \"calendar +agenda\"），工具会自动安全拆词",
    )
    domains: str = Field(
        default="all",
        description="仅 auth_action='login_start' 时生效：申请的飞书权限域，默认 all（或如 docs,drive,im,calendar,task）",
    )
    device_code: str = Field(
        default="",
        description="仅 auth_action='login_complete' 时可选传入",
    )
    session_id: str = Field(
        default="",
        description="仅 auth_action='status'/'init_status'/'login_status' 时可选传入",
    )
    intent_summary: str = Field(
        default="",
        description="简短中文操作意图说明（如“提交 12 月 31 日病假请假审批”或“向招聘群发送面试提醒”）",
    )
    preview_details: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "仅写操作/对外操作填写：展示在审批确认卡给用户核对的清晰中文业务明细键值对，"
            "例如请假审批填 {'审批类型':'请假（病假）','开始时间':'2026-12-31 09:00','结束时间':'2026-12-31 18:00','请假事由':'身体不适休息'}；"
            "发消息填 {'接收对象':'产品研发群','消息内容':'...'}；建日程填 {'日程主题':'...','开始时间':'...','结束时间':'...','参会人':'...'}。"
            "严禁填写命令行参数名、JSON 原文或超时秒数。"
        ),
    )
    timeout_seconds: int = Field(default=30, ge=5, le=60, description="命令执行超时秒数（5~60）")


@register_tool(
    name="lark_cli",
    description=(
        "通过飞书命令行工具（lark-cli）在当前登录用户的专属隔离沙箱中连接并操作飞书："
        "支持个人扫码授权与解绑（auth_action: status/login_start/login_status/init_new/login_complete/logout），"
        "以及查询认证状态（auth status）、日程与会议室（calendar）、群聊与消息（im）、云文档（docs）、云盘（drive）、多维表格（base）、"
        "电子表格（sheets）、任务待办（task）、通讯录（contact）、邮箱（mail）、审批（approval）、知识库（wiki）与视频会议（vc）。"
        "每个平台账号严格隔离各自的飞书凭据与数据；只读查询直接返回结果，所有写入/外发操作强制弹出本人审批确认卡片。"
    ),
    args_model=LarkCliArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
    touches_external_network=True,
)
async def tool_lark_cli(args: LarkCliArgs, ctx: RunContext) -> ToolResult:
    if not ctx.operator_user_id:
        return ToolResult(
            ok=False,
            summary="未识别到已登录用户身份，无法访问个人隔离的飞书连接空间。",
            error="MISSING_OPERATOR_USER_ID",
            hint="请引导用户重新登录平台账号后再连接飞书。",
        )

    uid = ctx.operator_user_id

    # 0. 受控的个人隔离扫码授权流程（生成二维码/授权链接，零跨账号串号）
    if args.auth_action:
        if args.auth_action in ("status", "login_status", "init_status"):
            res = await get_lark_user_status(uid, session_id=args.session_id)
            return ToolResult(
                ok=True,
                summary=(
                    f"当前账号飞书已连接（{res.get('accountLabel') or '已授权'}）"
                    if res.get("connected")
                    else "当前账号尚未完成飞书绑定，可调用 login_start 发起个人扫码授权。"
                ),
                data=res,
            )

        if args.auth_action == "init_new":
            res = await start_lark_init_new(uid)
            await write_agent_audit_log(
                action="lark_cli_auth_init_new",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason="用户发起个人隔离飞书扫码创建并绑定应用",
                details={"userId": uid, "ok": bool(res.get("ok")), "sessionId": res.get("sessionId")},
                job_id=ctx.active_job_id,
            )
            if not res.get("ok"):
                return ToolResult(ok=False, summary=f"发起飞书扫码建应用失败：{res.get('error')}", data=res, error=str(res.get("error")))
            return ToolResult(
                ok=True,
                summary="已生成当前账号专属的飞书扫码二维码与链接，请在回复中原样展示 markdownQr 和 verificationUrl 引导用户扫码。",
                data=res,
            )

        if args.auth_action == "login_start":
            res = await start_lark_user_login(uid, domains=args.domains)
            await write_agent_audit_log(
                action="lark_cli_auth_login_start",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason=f"用户发起个人隔离飞书扫码登录（domains={args.domains}）",
                details={"userId": uid, "ok": bool(res.get("ok")), "mode": res.get("mode")},
                job_id=ctx.active_job_id,
            )
            if not res.get("ok"):
                return ToolResult(
                    ok=False,
                    summary=f"发起飞书扫码登录失败：{res.get('error')}",
                    data=res,
                    error=str(res.get("error")),
                    hint=str(res.get("hint") or ""),
                )
            return ToolResult(
                ok=True,
                summary="已生成当前账号专属的飞书扫码二维码与链接，请在回复中原样展示 markdownQr、stepHint 和 verificationUrl 引导用户扫码。",
                data=res,
            )

        if args.auth_action == "login_complete":
            res = await complete_lark_user_login(uid, device_code=args.device_code)
            await write_agent_audit_log(
                action="lark_cli_auth_login_complete",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason="用户核验个人飞书扫码登录结果",
                details={"userId": uid, "ok": bool(res.get("ok")), "connected": bool(res.get("connected"))},
                job_id=ctx.active_job_id,
            )
            if not res.get("ok"):
                return ToolResult(
                    ok=False,
                    summary=f"完成飞书扫码登录失败：{res.get('error')}",
                    data=res,
                    error=str(res.get("error")),
                    hint=str(res.get("hint") or ""),
                )
            if not res.get("connected") and res.get("markdownQr"):
                return ToolResult(
                    ok=True,
                    summary="第 1 步已完成，已自动生成第 2 步个人账号授权二维码，请在回复中原样展示 markdownQr 与 verificationUrl 引导用户再次扫码。",
                    data=res,
                )
            return ToolResult(ok=True, summary="飞书个人账号扫码登录已完成！", data=res)

        if args.auth_action == "logout":
            res = await logout_lark_user(uid)
            await write_agent_audit_log(
                action="lark_cli_auth_logout",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason="用户主动断开个人飞书绑定并清空隔离凭据",
                details={"userId": uid, "ok": bool(res.get("ok"))},
                job_id=ctx.active_job_id,
            )
            return ToolResult(ok=True, summary="已断开当前账号的飞书连接并清除个人凭据缓存。", data=res)

    argv = normalize_lark_argv(args=args.args, command=args.command)
    ok_args, err_msg = validate_lark_cli_args(argv)
    if not ok_args:
        return ToolResult(
            ok=False,
            summary=err_msg or "飞书命令参数校验失败",
            error=err_msg,
            hint="请传入合法的 lark-cli 子命令参数列表；不确定参数时可先调用 ['<模块>', '--help'] 查看帮助。",
        )

    cmd_preview = "lark-cli " + " ".join(argv)
    raw_intent = (args.intent_summary or "").strip()
    is_readonly_cmd = is_lark_cli_readonly(argv)
    fallback_intent = (
        "查询飞书信息"
        if is_readonly_cmd
        else resolve_action_display_label("lark_cli_exec", {"args": argv})
    )
    intent_label = raw_intent if (raw_intent and not looks_like_raw_cli_dump(raw_intent)) else fallback_intent

    # 1. 只读命令直接执行，并落审计日志
    if is_readonly_cmd:
        res = await run_lark_cli_subprocess(uid, argv, timeout_seconds=args.timeout_seconds)
        await write_agent_audit_log(
            action="lark_cli_read",
            role_mode=ctx.role_mode,
            view_epoch=ctx.view_epoch,
            reason=intent_label[:200],
            details={
                "userId": uid,
                "argv": argv[:16],
                "ok": bool(res.get("ok")),
                "exitCode": res.get("exitCode"),
                "latencyMs": res.get("latencyMs"),
            },
            job_id=ctx.active_job_id,
        )
        if not res.get("ok"):
            hint_msg = (
                "检测到当前账号尚未绑定飞书或登录态已失效，请立即调用 lark_cli(auth_action='login_start') 生成当前账号专属的飞书扫码二维码。"
                if res.get("needsLogin")
                else "如遇参数错误，可先执行 ['<模块>', '--help'] 或 ['<模块>', '<子命令>', '--help'] 确认准确参数名。"
            )
            return ToolResult(
                ok=False,
                summary=f"飞书查询失败：{res.get('error') or '未知错误'}",
                data=res,
                error=str(res.get("error") or "飞书命令执行失败"),
                hint=hint_msg,
            )
        return ToolResult(
            ok=True,
            summary=f"飞书查询成功（{res.get('latencyMs', 0)}ms）：{intent_label}",
            data=res,
        )

    # 2. 写操作统一交由 submit_action 走 WRITE_EXTERNAL 权限闸门（强制弹出本人审批确认卡）
    return await tool_submit_action(
        SubmitActionArgs(
            action_name="lark_cli_exec",
            args={
                "args": argv,
                "intentSummary": intent_label,
                "previewDetails": args.preview_details,
                "commandPreview": cmd_preview,
                "timeoutSeconds": args.timeout_seconds,
            },
        ),
        ctx,
    )


class DingTalkCliArgs(BaseModel):
    auth_action: Literal["", "status", "login_start", "login_status", "logout"] = Field(
        default="",
        description=(
            "可选的钉钉个人隔离账号授权动作（严格绑定当前登录用户）："
            "status(检查当前用户钉钉连接状态)、"
            "login_start(发起钉钉个人扫码授权并生成二维码与授权链接)、"
            "login_status(用户扫码确认后核验绑定结果)、"
            "logout(断开当前用户的钉钉绑定并清空个人凭据)。普通业务操作留空即可。"
        ),
    )
    args: list[str] = Field(
        default_factory=list,
        description=(
            "传给 dws 的参数数组（不含 dws 本身），如 ['auth', 'status', '--readonly']、"
            "['calendar', 'event', 'list']、['drive', 'search', '--keyword', '报销']、"
            "['contact', 'user', 'get-self']、['todo', 'task', 'list']、['chat', 'message', 'send', ...]"
        ),
    )
    command: str = Field(
        default="",
        description="可选：当未传 args 数组时，传入完整子命令字符串（如 \"calendar event list\"），工具会自动安全拆词",
    )
    intl: bool = Field(
        default=False,
        description="仅 auth_action='login_start' 时生效：是否使用钉钉国际版 (.io) 登录入口，默认 false（国内版）",
    )
    session_id: str = Field(
        default="",
        description="仅 auth_action='login_status' 时可选传入",
    )
    intent_summary: str = Field(
        default="",
        description="简短中文操作意图说明（如“查询今日钉钉日程”或“向项目群发送周报提醒”）",
    )
    preview_details: dict[str, str] = Field(
        default_factory=dict,
        description="仅写操作/对外操作填写：面向用户核对的中文业务明细键值对（如接收对象、消息内容、日程主题、起止时间、审批事由等）",
    )
    timeout_seconds: int = Field(default=30, ge=5, le=60, description="命令执行超时秒数（5~60）")


@register_tool(
    name="dingtalk_cli",
    description=(
        "通过钉钉工作台命令行工具（dws）在当前登录用户的专属隔离沙箱中连接并操作钉钉："
        "支持个人扫码授权与解绑（auth_action: status/login_start/login_status/logout），"
        "以及日程与会议室（calendar）、钉钉文档（doc）、AI 表格（aitable）、群聊消息（chat）、"
        "通讯录（contact）、待办任务（todo）、OA 审批（oa）、考勤（attendance）、钉盘（drive）、"
        "知识库（wiki）、会议纪要（minutes）与日志（report）等。"
        "每个平台账号严格隔离各自的钉钉凭据与数据；只读查询直接返回结构化结果，所有写入/外发操作强制弹出审批确认卡片。"
    ),
    args_model=DingTalkCliArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
    touches_external_network=True,
)
async def tool_dingtalk_cli(args: DingTalkCliArgs, ctx: RunContext) -> ToolResult:
    if not ctx.operator_user_id:
        return ToolResult(
            ok=False,
            summary="未识别到已登录用户身份，无法访问个人隔离的钉钉连接空间。",
            error="MISSING_OPERATOR_USER_ID",
            hint="请引导用户重新登录平台账号后再连接钉钉。",
        )

    uid = ctx.operator_user_id

    if args.auth_action:
        if args.auth_action in ("status", "login_status"):
            res = await get_dingtalk_user_status(uid, session_id=args.session_id)
            return ToolResult(
                ok=True,
                summary=(
                    f"当前账号钉钉已连接（{res.get('accountLabel') or '已授权'}）"
                    if res.get("connected")
                    else "当前账号尚未完成钉钉绑定，可调用 login_start 发起个人扫码授权。"
                ),
                data=res,
            )

        if args.auth_action == "login_start":
            res = await start_dingtalk_user_login(uid, intl=bool(args.intl))
            await write_agent_audit_log(
                action="dingtalk_cli_auth_login_start",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason=f"用户发起个人隔离钉钉扫码授权（intl={bool(args.intl)}）",
                details={"userId": uid, "ok": bool(res.get("ok")), "sessionId": res.get("sessionId")},
                job_id=ctx.active_job_id,
            )
            if not res.get("ok"):
                return ToolResult(
                    ok=False,
                    summary=f"发起钉钉扫码授权失败：{res.get('error')}",
                    data=res,
                    error=str(res.get("error")),
                )
            return ToolResult(
                ok=True,
                summary="已生成当前账号专属的钉钉扫码授权二维码与链接，请在回复中原样展示 markdownQr、授权码 userCode 与可点击链接 verificationUrl。",
                data=res,
            )

        if args.auth_action == "logout":
            res = await logout_dingtalk_user(uid)
            await write_agent_audit_log(
                action="dingtalk_cli_auth_logout",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason="用户主动断开个人钉钉绑定并清空隔离凭据",
                details={"userId": uid, "ok": bool(res.get("ok"))},
                job_id=ctx.active_job_id,
            )
            return ToolResult(ok=True, summary="已断开当前账号的钉钉连接并清除个人凭据缓存。", data=res)

    argv = normalize_dingtalk_argv(args=args.args, command=args.command)
    ok_args, err_msg = validate_dingtalk_cli_args(argv, allow_yes=False)
    if not ok_args:
        return ToolResult(
            ok=False,
            summary=err_msg or "钉钉命令参数校验失败",
            error=err_msg,
            hint="不确定子命令参数时，可先调用 ['schema', '--cli-path', '<模块 子命令>', '--compact'] 或 ['<模块>', '--help'] 查询准确契约。",
        )

    cmd_preview = "dws " + " ".join(argv)
    raw_intent = (args.intent_summary or "").strip()
    is_readonly_cmd = await is_dingtalk_cli_readonly_verified(argv, uid)
    fallback_intent = (
        "查询钉钉信息"
        if is_readonly_cmd
        else resolve_action_display_label("dingtalk_cli_exec", {"args": argv})
    )
    intent_label = raw_intent if (raw_intent and not looks_like_raw_cli_dump(raw_intent)) else fallback_intent

    if is_readonly_cmd:
        res = await run_dingtalk_cli_subprocess(uid, argv, timeout_seconds=args.timeout_seconds)
        await write_agent_audit_log(
            action="dingtalk_cli_read",
            role_mode=ctx.role_mode,
            view_epoch=ctx.view_epoch,
            reason=intent_label[:200],
            details={
                "userId": uid,
                "argv": argv[:16],
                "ok": bool(res.get("ok")),
                "exitCode": res.get("exitCode"),
                "latencyMs": res.get("latencyMs"),
            },
            job_id=ctx.active_job_id,
        )
        if not res.get("ok"):
            hint_msg = (
                "检测到当前账号尚未绑定钉钉或登录态已失效，请立即调用 dingtalk_cli(auth_action='login_start') 生成当前账号专属的钉钉扫码二维码。"
                if res.get("needsLogin")
                else "如遇参数错误，可先调用 ['schema', '--cli-path', '<服务 子命令>', '--compact'] 或 ['<服务>', '--help'] 确认准确参数。"
            )
            return ToolResult(
                ok=False,
                summary=f"钉钉查询失败：{res.get('error') or '未知错误'}",
                data=res,
                error=str(res.get("error") or "钉钉命令执行失败"),
                hint=hint_msg,
            )
        return ToolResult(
            ok=True,
            summary=f"钉钉查询成功（{res.get('latencyMs', 0)}ms）：{intent_label}",
            data=res,
        )

    # 写/外发操作一律提交 WRITE_EXTERNAL 权限闸门（强制弹出本人审批确认卡）
    return await tool_submit_action(
        SubmitActionArgs(
            action_name="dingtalk_cli_exec",
            args={
                "args": argv,
                "intentSummary": intent_label,
                "previewDetails": args.preview_details,
                "commandPreview": cmd_preview,
                "timeoutSeconds": args.timeout_seconds,
            },
        ),
        ctx,
    )


class WeComCliArgs(BaseModel):
    auth_action: Literal["", "status", "login_start", "login_status", "logout"] = Field(
        default="",
        description=(
            "可选的企业微信个人隔离账号授权动作（严格绑定当前登录用户）："
            "status(检查当前用户企业微信连接状态)、"
            "login_start(发起企业微信扫码绑定并生成二维码与授权链接)、"
            "login_status(用户扫码确认后核验绑定结果)、"
            "logout(断开当前用户的企业微信绑定并清空个人凭据)。普通业务操作留空即可。"
        ),
    )
    args: list[str] = Field(
        default_factory=list,
        description=(
            "传给 wecom-cli 的参数数组（不含 wecom-cli 本身），如 ['auth', 'show']、"
            "['calendar', 'schedules', 'list']、['todo', 'list']、"
            "['message', 'aibot', 'sessions', 'list']、['contact', '--schema']、['doc', '--schema']、['message', 'send', ...]"
        ),
    )
    command: str = Field(
        default="",
        description="可选：当未传 args 数组时，传入完整子命令字符串（如 \"calendar --schema\"），工具会自动安全拆词",
    )
    session_id: str = Field(
        default="",
        description="仅 auth_action='login_status' 时可选传入",
    )
    intent_summary: str = Field(
        default="",
        description="简短中文操作意图说明（如“查询今日企业微信日程”或“向项目群发送周报提醒”）",
    )
    preview_details: dict[str, str] = Field(
        default_factory=dict,
        description="仅写操作/对外操作填写：面向用户核对的中文业务明细键值对（如接收对象、消息内容、日程主题、起止时间、待办内容等）",
    )
    timeout_seconds: int = Field(default=30, ge=5, le=60, description="命令执行超时秒数（5~60）")


@register_tool(
    name="wecom_cli",
    description=(
        "通过企业微信官方命令行工具（wecom-cli）在当前登录用户的专属隔离沙箱中连接并操作企业微信："
        "支持个人扫码授权与解绑（auth_action: status/login_start/login_status/logout），"
        "以及日程（calendar）、会议（meeting）、消息与群聊（chat/message）、邮件（mail）、文档与表格（doc/sheet/smartsheet/smartpage/slide）、"
        "微盘（disk）、待办（todo）与通讯录（contact）。"
        "每个平台账号严格隔离各自的企业微信凭据与数据；只读查询直接返回结果，所有写入/发送操作强制弹出审批确认卡片。"
    ),
    args_model=WeComCliArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="supervisor",
    touches_external_network=True,
)
async def tool_wecom_cli(args: WeComCliArgs, ctx: RunContext) -> ToolResult:
    if not ctx.operator_user_id:
        return ToolResult(
            ok=False,
            summary="未识别到已登录用户身份，无法访问个人隔离的企业微信连接空间。",
            error="MISSING_OPERATOR_USER_ID",
            hint="请引导用户重新登录平台账号后再连接企业微信。",
        )

    uid = ctx.operator_user_id

    if args.auth_action:
        if args.auth_action in ("status", "login_status"):
            res = await get_wecom_user_status(uid, session_id=args.session_id)
            return ToolResult(
                ok=True,
                summary=(
                    f"当前账号企业微信已连接（{res.get('accountLabel') or '已授权'}）"
                    if res.get("connected")
                    else "当前账号尚未完成企业微信绑定，可调用 login_start 发起个人扫码授权。"
                ),
                data=res,
            )

        if args.auth_action == "login_start":
            res = await start_wecom_user_login(uid)
            await write_agent_audit_log(
                action="wecom_cli_auth_login_start",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason="用户发起个人隔离企业微信扫码授权",
                details={"userId": uid, "ok": bool(res.get("ok")), "sessionId": res.get("sessionId")},
                job_id=ctx.active_job_id,
            )
            if not res.get("ok"):
                return ToolResult(
                    ok=False,
                    summary=f"发起企业微信扫码授权失败：{res.get('error')}",
                    data=res,
                    error=str(res.get("error")),
                )
            return ToolResult(
                ok=True,
                summary="已生成当前账号专属的企业微信扫码授权二维码与链接，请在回复中原样展示 markdownQr 与可点击链接 verificationUrl。",
                data=res,
            )

        if args.auth_action == "logout":
            res = await logout_wecom_user(uid)
            await write_agent_audit_log(
                action="wecom_cli_auth_logout",
                role_mode=ctx.role_mode,
                view_epoch=ctx.view_epoch,
                reason="用户主动断开个人企业微信绑定并清空隔离凭据",
                details={"userId": uid, "ok": bool(res.get("ok"))},
                job_id=ctx.active_job_id,
            )
            return ToolResult(ok=True, summary="已断开当前账号的企业微信连接并清除个人凭据缓存。", data=res)

    argv = normalize_wecom_argv(args=args.args, command=args.command)
    ok_args, err_msg = validate_wecom_cli_args(argv)
    if not ok_args:
        return ToolResult(
            ok=False,
            summary=err_msg or "企业微信命令参数校验失败",
            error=err_msg,
            hint="不确定子命令参数时，可先调用 ['<服务>', '--schema'] 或 ['<服务>', '--help'] 查询精确方法名与参数。",
        )

    cmd_preview = "wecom-cli " + " ".join(argv)
    raw_intent = (args.intent_summary or "").strip()
    is_readonly_cmd = is_wecom_cli_readonly(argv)
    fallback_intent = (
        "查询企业微信信息"
        if is_readonly_cmd
        else resolve_action_display_label("wecom_cli_exec", {"args": argv})
    )
    intent_label = raw_intent if (raw_intent and not looks_like_raw_cli_dump(raw_intent)) else fallback_intent

    if is_readonly_cmd:
        res = await run_wecom_cli_subprocess(uid, argv, timeout_seconds=args.timeout_seconds)
        await write_agent_audit_log(
            action="wecom_cli_read",
            role_mode=ctx.role_mode,
            view_epoch=ctx.view_epoch,
            reason=intent_label[:200],
            details={
                "userId": uid,
                "argv": argv[:16],
                "ok": bool(res.get("ok")),
                "exitCode": res.get("exitCode"),
                "latencyMs": res.get("latencyMs"),
            },
            job_id=ctx.active_job_id,
        )
        if not res.get("ok"):
            hint_msg = (
                "检测到当前账号尚未绑定企业微信或登录态已失效，请立即调用 wecom_cli(auth_action='login_start') 生成当前账号专属的企业微信扫码二维码。"
                if res.get("needsLogin")
                else "如遇参数错误，可先调用 ['<服务>', '--schema'] 或 ['<服务>', '--help'] 确认准确参数。"
            )
            return ToolResult(
                ok=False,
                summary=f"企业微信查询失败：{res.get('error') or '未知错误'}",
                data=res,
                error=str(res.get("error") or "企业微信命令执行失败"),
                hint=hint_msg,
            )
        return ToolResult(
            ok=True,
            summary=f"企业微信查询成功（{res.get('latencyMs', 0)}ms）：{intent_label}",
            data=res,
        )

    # 写/外发操作一律提交 WRITE_EXTERNAL 权限闸门（强制弹出本人审批确认卡）
    return await tool_submit_action(
        SubmitActionArgs(
            action_name="wecom_cli_exec",
            args={
                "args": argv,
                "intentSummary": intent_label,
                "previewDetails": args.preview_details,
                "commandPreview": cmd_preview,
                "timeoutSeconds": args.timeout_seconds,
            },
        ),
        ctx,
    )


# =============================================================================
# LangGraph 双节点可挂起恢复总控图（supervisor_turn <-> approval_gate）
# =============================================================================


class SupervisorGraphState(TypedDict, total=False):
    run_id: str
    thread_id: str
    workspace_id: WorkbenchId
    system_role: str | None
    role_mode: RoleMode
    view_epoch: int
    execution_mode: ExecutionMode
    authenticated_user: str | None
    operator_user_id: str | None
    token_jti: str | None
    active_job_id: str | None
    active_candidate_id: str | None
    selected_candidate_ids: list[str]
    file_ids: list[str]
    kb_document_ids: list[str]
    user_message: str

    supervisor_messages: list[dict[str, Any]]
    seen_fingerprints: list[str]
    supervisor_step_count: int
    taint_flags: dict[str, bool]
    used_tokens: int
    llm_calls: int
    steps: list[dict[str, Any]]
    evidence_map: dict[str, dict[str, Any]]
    executed_actions: list[dict[str, Any]]
    plan_items: list[dict[str, str]]
    delegation_counts: dict[str, int]
    total_delegations: int
    last_model_slot: str | None

    pending_approval: dict[str, Any] | None
    final_answer: str
    turn_brief: str
    turn_thinking: str
    streamed_final_answer: bool
    streamed_partial_before_replace: bool
    degraded: bool


_SPECIALIST_BRIEF_MAP: dict[str, tuple[str, str]] = {
    "job": ("岗位规则与漏斗助手", "岗位诊断结论、指标明细与可执行优化建议"),
    "resume": ("简历核查助手", "脱敏履历核查结果、时间线核验与原文依据"),
    "matching": ("人才匹配助手", "高匹配候选人清单、打分依据与原文来源"),
    "summary": ("对比与面试助手", "结构化对比表、定制面试题或招聘进度总结"),
    "outreach": ("沟通与录用助手", "邮件或 Offer 草案预览与待确认执行方案"),
    "personal": ("个人成长与待办助手", "个人待办目标、学习资料检索或习惯沉淀结果"),
    "data": ("文档与表格分析助手", "统计分析结果、结构化摘要与可下载数据成品"),
    "research": ("制度与调研助手", "企业规章制度依据或最新市场调研结论"),
}


def _synthesize_tool_brief(user_message: str, tool_calls: list[Any]) -> str:
    """根据本轮调度意图生成 1 句话开场任务摘要（说明要做什么 + 输出什么）。"""
    agent_keys: list[str] = []
    tool_names: list[str] = []
    for tc in tool_calls:
        name = str(getattr(tc, "name", "") or "")
        args = getattr(tc, "arguments", None) or {}
        tool_names.append(name)
        if name == "delegate" and isinstance(args.get("agent"), str):
            agent_keys.append(args["agent"])
        elif name == "delegate_parallel" and isinstance(args.get("tasks"), list):
            for t in args["tasks"]:
                if isinstance(t, dict) and isinstance(t.get("agent"), str):
                    agent_keys.append(t["agent"])

    if agent_keys:
        uniq = list(dict.fromkeys(agent_keys))
        if len(uniq) == 1 and uniq[0] in _SPECIALIST_BRIEF_MAP:
            label, output_desc = _SPECIALIST_BRIEF_MAP[uniq[0]]
            return f"我将调度「{label}」处理您的任务，并为您输出{output_desc}。"
        labels = [
            _SPECIALIST_BRIEF_MAP[k][0].split("（")[0]
            for k in uniq
            if k in _SPECIALIST_BRIEF_MAP
        ]
        if labels:
            return f"我将协同调度{'、'.join(labels[:3])}并行检索与分析，为您汇总输出完整的结构化结论。"

    if "read_kb_doc" in tool_names:
        return "我将直接读取平台本地知识库文档原文，为您逐章梳理并输出清晰完整的分析结论。"
    if "lark_cli" in tool_names:
        return "我将连接您的飞书账号查询或处理这项操作，并为您整理清晰结果。"
    if "dingtalk_cli" in tool_names:
        return "我将连接您的钉钉账号查询或处理这项操作，并为您整理清晰结果。"
    if "wecom_cli" in tool_names:
        return "我将连接您的企业微信账号查询或处理这项操作，并为您整理清晰结果。"
    if "submit_action" in tool_names:
        return "我将整理待确认的操作详情，确认无误后为您执行。"
    if "ask_user" in tool_names:
        return "我注意到当前需求存在待确认的上下文，将先向您澄清关键目标，再继续推进后续输出。"
    if "plan_tasks" in tool_names:
        return "我将先拆解多步执行计划并按步骤调度相关智能体，最终为您输出完整分析报告。"
    return "我将调用相关智能体与工具核查所需信息，为您输出清晰准确的结构化结论。"


def _synthesize_direct_brief(user_message: str, final_text: str) -> str:
    """为无需调用外部工具的直答回合生成简洁开场任务摘要（要做什么 + 输出什么）。"""
    q = (user_message or "").strip()
    a = (final_text or "").strip()
    lower_qa = (q + " " + a[:400]).lower()
    if "```html" in a.lower() or "<!doctype html" in a.lower() or any(
        k in q.lower() for k in ("html", "幻灯片", "ppt", "看板", "测算器", "流程图", "sop", "测评", "雷达图")
    ):
        return "我将直接为您生成可交互办公作品，并在下方提供实时预览、直接改字与离线导出。"
    if "```markdown" in a.lower() or "```md" in a.lower() or any(k in q for k in ("文档", "模板", "报告", "周报", "方案", "简历")):
        return "我将围绕您的需求直接起草结构化内容，并在下方输出清晰易读的文档与预览结果。"
    if len(q) <= 12 and any(k in q for k in ("你好", "嗨", "hi", "hello", "在吗", "早上好", "下午好")):
        return "我将简明回应您的问候，并列出当前工作区可直接协助处理的招聘与办公任务。"
    if "```" in lower_qa:
        return "我将直接分析您的需求，为您输出可直接复用与复制的完整代码及说明。"
    topic = q.replace("\n", " ").strip()
    if len(topic) > 28:
        topic = topic[:28] + "…"
    return f"我将围绕「{topic}」进行直接分析与整理，为您输出清晰精炼的结论与建议。"


_LARK_CLI_GUIDE = (
    "   - 仅当用户明确提到「飞书」或贴出飞书链接（查飞书日程/任务/群聊/云盘/飞书文档/飞书知识库/多维表格/审批/考勤/会议）时 -> 直接调用 `lark_cli`（严禁用 `lark_cli` 去找本平台已上传的本地知识库文档！）：\n"
    "     【高频准确语法速查（避免盲猜报错消耗轮次）】\n"
    "     * 访问个人多维表格/知识库/云盘/文档时统一加 `--as user`；\n"
    "     * 遇到 `/wiki/<token>` 或 `/base/<token>` 链接，先调 `['base', '+url-resolve', '--url', '<链接>', '--as', 'user']` 或 `['wiki', '+node-get', '--token', '<token>', '--as', 'user']` 解析出真实 `base_token`/`obj_token`（严禁把 wiki 节点 token 直接当多维表格 token）；\n"
    "     * 多维表格查表与记录：`['base', '+table-list', '--base-token', '<base_token>', '--as', 'user']`、`['base', '+record-list', '--base-token', '<base_token>', '--table-id', '<table_id>', '--as', 'user']`（或 `+record-search` 按关键字筛选；注意子命令是单数 `+record-list`，参数名是 `--base-token`，切勿误写成 `+records-list` 或 `--app-token`）；\n"
    "     * 常用快捷查询：`['auth', 'status']`、`['calendar', '+agenda']`、`['task', '+get-my-tasks']`、`['im', '+chat-search', '--query', '关键词']`、`['drive', '+search', '--query', '关键词', '--as', 'user']`、`['docs', '+fetch', '--doc', '<token>', '--as', 'user']`；不确定子命令参数时先查 `['<模块>', '--help']`；\n"
    "     * 【单次审批确认与可读摘要规范】纯预演校验（`--dry-run`）会自动后台静默执行、不弹确认卡；正式写入/发起审批/发消息/建文档只提交一次正式写命令即可（平台会弹出唯一一次本人审批确认卡，用户点「批准执行」后才真实执行）。对 `lark-cli` 标注 `high-risk-write` 且支持 `--yes` 的命令（如 `approval instances create`），请直接在正式写命令中带上 `--yes`，避免批准后因缺 `--yes` 再次弹窗；提交任意正式写命令时务必同时填写简洁中文 `intent_summary` 与 `preview_details` 业务明细（如创建文档填 `文档标题/保存位置/内容摘要`，请假填 `假期类型/起止时间/请假事由`，发消息填 `接收对象/消息内容`，建日程填 `日程主题/起止时间`），严禁将原始命令行放入摘要。\n"
    "     【飞书个人隔离扫码授权流程】当用户要求连接/绑定/扫码登录飞书，或查询报错 `needsLogin=true` / 未配置 / 未登录个人账号时：\n"
    "     1) 直接调用 `lark_cli(auth_action='login_start')` 为当前登录账号生成专属二维码与授权链接（若尚未配置飞书应用会自动编排第 1/2 步建应用与第 2/2 步授权）；\n"
    "     2) 工具返回 `markdownQr`（如 `![飞书扫码授权二维码](/api/v1/agent/lark-qr/xxx.png)`）、`stepHint` 和 `verificationUrl` 时，务必将 `markdownQr` 单独占一行原样输出给用户（前端会自动渲染二维码卡片），并附上步骤提示与可点击链接；\n"
    "     3) 用户回复“已扫码/已授权”后，调用 `lark_cli(auth_action='login_complete')` 或 `auth_action='login_status'` 核验绑定成功（若自动进入第 2 步则原样展示新二维码）；用户要求断开飞书时调用 `lark_cli(auth_action='logout')`。\n"
)


_DINGTALK_CLI_GUIDE = (
    "   - 连接操作钉钉（查日程/文档/AI表格/群聊消息/通讯录/待办/OA审批/考勤/钉盘/知识库/会议纪要，按当前登录账号严格数据隔离）-> 直接调用 `dingtalk_cli`：\n"
    "     【高频语法与契约查询】\n"
    "     * 不确定某钉钉命令参数时，先调 `['schema', '--cli-path', '<服务 子命令>', '--compact']` 或 `['<服务>', '--help']` 查看精确参数，切勿盲猜；\n"
    "     * 常用只读查询：`['auth', 'status', '--readonly']`、`['calendar', 'event', 'list']`、`['drive', 'search', '--keyword', '关键词']`、`['contact', 'user', 'get-self']`、`['contact', 'user', 'search', '--query', '姓名']`、`['todo', 'task', 'list']`、`['aitable', 'base', 'list']`；`--dry-run` 预演校验会自动静默执行不弹窗，正式写入/发消息/建日程/提审批仅提交一次即由平台弹出唯一一次人工审批确认卡，严禁自行附加 `-y/--yes`。\n"
    "     【钉钉个人隔离扫码授权流程】当用户要求连接/绑定/扫码登录钉钉，或查询报错 `needsLogin=true` / 未登录时：\n"
    "     1) 直接调用 `dingtalk_cli(auth_action='login_start')` 为当前登录账号生成专属二维码与预填授权链接；\n"
    "     2) 工具返回 `markdownQr`（如 `![钉钉扫码授权二维码](/api/v1/agent/dingtalk-qr/xxx.png)`）、`userCode`（8 位授权码）与 `verificationUrl` 时，务必将 `markdownQr` 单独占一行原样输出给用户（前端会自动渲染二维码卡片），并同时展示可点击授权链接与备用 8 位授权码；\n"
    "     3) 用户扫码确认后回复“已扫码/已授权”时，调用 `dingtalk_cli(auth_action='login_status')` 核验绑定成功并继续执行原任务；用户要求断开钉钉时调用 `dingtalk_cli(auth_action='logout')`。\n"
)


_WECOM_CLI_GUIDE = (
    "   - 连接操作企业微信（查日程/会议/消息/邮件/文档/表格/智能表格/微盘/待办/通讯录，按当前登录账号严格数据隔离）-> 直接调用 `wecom_cli`：\n"
    "     【高频语法与契约查询】\n"
    "     * 不确定某服务子命令参数时，先调 `['<服务>', '--schema']` 或 `['<服务>', '--help']` 查看方法列表与入参（服务含 `calendar`/`meeting`/`chat`/`message`/`mail`/`doc`/`sheet`/`smartsheet`/`smartpage`/`disk`/`todo`/`contact`）；\n"
    "     * 常用只读查询：`['auth', 'show']`、`['todo', 'list']`、`['calendar', 'schedules', 'list']`、`['message', 'aibot', 'sessions', 'list']`、`['contact', '--schema']`；`--dry-run` 预演校验会自动静默执行不弹窗，正式发送消息、发邮件、创建/编辑/取消日程文档待办仅提交一次即由平台弹出唯一一次人工审批确认卡。\n"
    "     【企业微信个人隔离扫码授权流程】当用户要求连接/绑定/扫码登录企业微信，或查询报错 `needsLogin=true` / 未授权时：\n"
    "     1) 直接调用 `wecom_cli(auth_action='login_start')` 为当前登录账号生成专属二维码与授权链接；\n"
    "     2) 工具返回 `markdownQr`（如 `![企业微信扫码授权二维码](/api/v1/agent/wecom-qr/xxx.png)`）与 `verificationUrl` 时，务必将 `markdownQr` 单独占一行原样输出给用户（前端会自动渲染二维码卡片），并附上可点击链接；\n"
    "     3) 用户扫码确认后回复“已扫码/已授权”时，调用 `wecom_cli(auth_action='login_status')` 核验绑定成功并继续执行原任务；用户要求断开企业微信时调用 `wecom_cli(auth_action='logout')`。\n"
)


_CN_WEEKDAYS: tuple[str, ...] = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_SHANGHAI_TZ = timezone(timedelta(hours=8))


def build_current_time_banner() -> str:
    """动态生成当前北京时间基准锚点，彻底杜绝模型按训练截止日期猜错“今天/明天”或去查旧记录反推日期。"""
    now = datetime.now(_SHANGHAI_TZ)
    tomorrow = now + timedelta(days=1)
    after_tomorrow = now + timedelta(days=2)
    yesterday = now - timedelta(days=1)
    return (
        f"【当前系统真实时间】{now.strftime('%Y-%m-%d %H:%M')}（{_CN_WEEKDAYS[now.weekday()]}，北京时间 UTC+8）｜"
        f"昨天：{yesterday.strftime('%Y-%m-%d')}｜"
        f"今天：{now.strftime('%Y-%m-%d')}｜"
        f"明天：{tomorrow.strftime('%Y-%m-%d')}（{_CN_WEEKDAYS[tomorrow.weekday()]}）｜"
        f"后天：{after_tomorrow.strftime('%Y-%m-%d')}。\n"
        "【时间基准铁律】涉及“今天/明天/后天/昨天/本周/下周”等任何相对日期计算，一律严格以上述当前系统真实时间为准；"
        "严禁使用模型训练记忆猜测日期，也绝对不需要通过查询历史审批、日程或消息时间戳去反推今天是几号。\n"
    )


def _build_supervisor_system_prompt(
    ctx: RunContext,
    personal_prompt_block: str = "",
    kb_prompt_block: str = "",
) -> str:
    time_banner = build_current_time_banner()
    if ctx.workspace_id == "grj":
        base = (
            "你是「高瑞杰的工作台」专属个人 AI 搭档（聚焦高效举一反三学习、待办与短长期目标推进、个人规则定制）。\n"
            + time_banner
            + kb_prompt_block
            + f"当前上下文：上传附件 fileIds={ctx.file_ids}，引用本地知识库 kbDocumentIds={ctx.kb_document_ids}。\n\n"
            "【核心能力与严格约束】\n"
            "1. 下方【个人全局宪章 ME.md】【当前场景专项规则包】【个人习惯偏好】【快捷技能】是你必须优先严格遵守的行为准则。\n"
            "2. 任务路由分工：\n"
            "   - 查询个人待办（立马要做/特定时间/有空要做/灵感池）、短长期目标进度，或检索已上传的 Markdown/PDF 学习资料 -> delegate 给 `personal`；\n"
            "   - 用户要求新增待办/想法/计划、标记完成待办 -> delegate 给 `personal` 生成提案后紧接着调用 `submit_action` 执行（支持 10 分钟一键撤回）；\n"
            "   - 用户明确说“记住：…”“以后都按这个习惯来” -> delegate 给 `personal` 调用 `propose_personal_habit_save` 并立即经 `submit_action` 保存为个人习惯（绝不擅自篡改个人宪章 ME.md）；\n"
            "   - 如果用户没有明确说“记住”，但你在对话中观察到一个非常清晰且值得长期复用的个人偏好，可在最终回复最末尾单独附一行隐式提议标签：`<!--HABIT_SUGGESTION: 一句简明习惯说明-->`（由前端呈现轻量采纳卡片，绝不擅自落库）；\n"
            "   - 引用或阅读本平台本地企业知识库文档 -> 直接调用 `read_kb_doc` 通读原文（支持长文档分段续读），如需语义检索或联网调研再 delegate 给 `research`；\n"
            "   - 上传了本地文档/表格/图片（`fileIds` 非空）-> delegate 给 `data`；\n"
            + _LARK_CLI_GUIDE
            + _DINGTALK_CLI_GUIDE
            + _WECOM_CLI_GUIDE
            + "   - 当前工作台不处理企业招聘业务（简历筛选/Offer），如涉及请引导切换回招聘工作台。\n"
            "3. 面向用户的表达简洁犀利、结构清晰，不要暴露内部工程术语，严禁在输出中使用表情符号（Emoji）或颜文字。"
            + INTERACTIVE_OFFICE_ARTIFACT_PROMPT
        )
        if personal_prompt_block.strip():
            return base + "\n\n" + personal_prompt_block.strip()
        return base

    if ctx.workspace_id == "general":
        return (
            "你是 OmniWork「智能工作」默认办公工作台的通用 AI 助手。\n"
            + time_banner
            + kb_prompt_block
            + f"当前上下文：上传附件 fileIds={ctx.file_ids}，引用本地知识库 kbDocumentIds={ctx.kb_document_ids}。\n\n"
            "【核心能力与分域边界】\n"
            "1. 你专注服务日常通用办公场景（思考与规划过程也请尽量使用简洁中文）：\n"
            "   - 日常问候、方案策划、周报撰写、文案润色、代码与技术解答 -> 直接高质量回答，无需调用工具；\n"
            "   - 阅读或全面分析本平台已上传的本地企业知识库文档（尤其是通过 `@` 引用、`【已引用 平台本地知识库文档】` 或「知识库与习惯」里的文档）-> **直接调用 `read_kb_doc` 读取数据库原文**（长文档按 `nextOffset` 连续读完，绝不去飞书/钉钉/企业微信搜索！）；需按模糊关键词跨文档检索或联网调研时 -> delegate 给 `research`；\n"
            "   - 仅当当前上下文 `fileIds` 非空（用户确实上传了本地办公文档/表格/图片）时，才 delegate 给 `data` 读取分析；若 `fileIds` 为空且用户明确指明读取飞书、钉钉或企业微信云端文件，再调用对应外部协同 CLI；\n"
            + _LARK_CLI_GUIDE
            + _DINGTALK_CLI_GUIDE
            + _WECOM_CLI_GUIDE
            + "   - 当前工作台不处理简历筛选、候选人打分、招聘漏斗、面试邀约或 Offer 审批；如用户提出招聘相关需求，请礼貌引导其通过左上角切换到「智筛 · 简历筛选工作台」继续处理，严禁调用招聘域子智能体。\n"
            "2. 多步骤分析、表格深度整理或文档/网页生成任务可调用 `plan_tasks` 展示 3~5 条简短中文步骤；简单问答无需规划。\n"
            "3. 若用户要求生成演示幻灯片、动态看板/滑块测算器、交互式 SOP、分支测评表单或独立 Markdown 文档，请用标准代码块包裹完整源码（```html 或 ```markdown），以便前端自动提供无代码感交互预览、直接改字与离线导出。\n"
            "4. 面向用户的表达通俗正式、结构清晰，不要暴露内部代码名、步数/Token 预算等工程黑话，严禁在输出中使用表情符号（Emoji）或颜文字。"
            + INTERACTIVE_OFFICE_ARTIFACT_PROMPT
        )

    mode_cn = "自动执行" if ctx.execution_mode == "turbo" else "帮我批准"
    role_desc = (
        f"HR 管理员（当前审批模式：{mode_cn}）"
        if ctx.role_mode == "hr_admin"
        else "业务协作者只读视角（可查询与深度分析，禁止执行写操作）"
    )
    return (
        f"你是智筛（HireJudge）的智能招聘与办公助手。当前服务角色：{role_desc}。\n"
        + time_banner
        + kb_prompt_block
        + f"当前上下文：jobId={ctx.active_job_id or '无'}, candidateId={ctx.active_candidate_id or '无'}, "
        f"已勾选候选人数={len(ctx.selected_candidate_ids)}, 上传附件 fileIds={ctx.file_ids}, 引用本地知识库 kbDocumentIds={ctx.kb_document_ids}。\n\n"
        "【核心路由与协同准则】\n"
        "1. 你不再局限于简历筛选！请先准确分析用户意图（思考与规划过程也请尽量使用简洁中文）：\n"
        "   - 通用日常问候或纯知识概念解释 -> 直接回答，无需委派子智能体（节省延迟）；\n"
        "   - 阅读或分析本平台本地企业知识库文档（尤其是 `@` 引用的文档）-> 直接调用 `read_kb_doc` 通读原文（绝不去飞书搜索）；需跨文档语义检索或外部市场薪资/企业动态联网调研 -> delegate 给 `research`；\n"
        "   - 分析用户上传的任意附件（简历 PDF/DOCX、Excel/CSV 表格、Word/MD 文档或图片截图）-> 先 delegate 给 `data` 读取并自动识别文件类型（`detectedType=resume` 时自动按候选人简历对照当前岗位 JD 评估匹配度、优势、岗位差距与面试追问；普通文档/表格/图片按对应内容解读或统计）；\n"
        "   - 岗位查询、JD 拆解、合规审计、招聘漏斗瓶颈或规则模拟试算/建岗/调权重 -> delegate 给 `job`；\n"
        "   - 核查简历解析质量、脱敏履历细节、时间线重叠与空窗期 -> delegate 给 `resume`；\n"
        "   - 按条件混合找人、单条能力核查、人才库跨岗复捞、一历多岗推荐或复核建议 -> delegate 给 `matching`；\n"
        "   - 多候选人横向对比表、给指定候选人定制一面/二面专业深度面试题、整理面评或全公司招聘进度周报 -> 直接 delegate 给 `summary`（`summary` 自带查询候选人详情能力）；\n"
        "   - 准备或发送约面/婉拒/通过邮件、腾讯会议解析、Offer 定薪审批巡检/催办/发信（仅限 HR）-> delegate 给 `outreach`；\n"
        + _LARK_CLI_GUIDE
        + _DINGTALK_CLI_GUIDE
        + _WECOM_CLI_GUIDE
        + "2. 凡涉及多步骤分析、候选人对比、简历深挖、文档/网页生成或跨领域协同的任务，请先调用 `plan_tasks` 列出 3~6 条简短清晰的中文步骤（不要带序号前缀，当前执行项标为 `in_progress`，其余标为 `pending`），在推进关键阶段时更新已完成项为 `done`；简单日常问候或单句概念解释无需调用 `plan_tasks`。必要时用 `delegate_parallel` 并发调度。\n"
        "3. 子智能体返回的 `pendingProposals` 只是建议草案，尚未落库！若用户确实要求执行该写操作（如建岗、调权重、发邮件、发 Offer、录面评、入知识库），你必须紧接着调用 `submit_action` 提交权限闸门！\n"
        "4. 面向用户的表达必须清晰直观、通俗正式：\n"
        "   - 引用候选人原文事实时，请在句末使用直观的中文来源标注（如 `[依据1]`、`[依据2]`），不要直接写 `[E1]`、`[E2]` 等英文缩写；\n"
        "   - 为保护隐私，简历送入大模型前已自动脱敏（不含手机号、邮箱和身份证号），提及候选人时请统一使用直观中文编号（如「候选人 001」「候选人 002」），若用户需要联系信息请提示直接在候选人列表或详情抽屉中查看；不要向用户输出 `OmniSupervisor`、`CAND-001`、`<PERSON_1>`、`P0`、`Gap`、`PK`、`PII`、`1M/3M`、`What-If`、`Turbo`、`Request Review` 等内部代号或难懂的技术缩写；\n"
        "   - 严禁编造数据，输出清晰精炼的中文 Markdown。\n"
        "5. 若用户要求生成演示汇报、交互看板、流程图、测评表单或独立文档，请务必使用标准 Markdown 代码块包裹完整源码（如 ```html ... ``` 或 ```markdown ... ```），以便前端自动提供实时预览、改字与离线导出。\n"
        "6. 严禁在输出的任何位置（包括标题、列表项、表格、状态标注、正文及生成的文档内容）使用表情符号（Emoji）、图标符号或颜文字，统一保持正式、克制、专业的企业级书面风格。"
        + INTERACTIVE_OFFICE_ARTIFACT_PROMPT
    )


def _hydrate_ctx_from_state(state: SupervisorGraphState, bearer_token: str | None) -> RunContext:
    settings = get_settings()
    tf = state.get("taint_flags") or {}
    taint = TaintState(
        candidate_data=bool(tf.get("candidate_data")),
        web_content=bool(tf.get("web_content")),
        injection=bool(tf.get("injection")),
        pii_blocked=bool(tf.get("pii_blocked")),
    )
    budget = TokenBudget(
        max_tokens=settings.agent_token_budget,
        used_tokens=int(state.get("used_tokens") or 0),
        llm_calls=int(state.get("llm_calls") or 0),
    )
    ctx = RunContext(
        thread_id=state["thread_id"],
        role_mode=state["role_mode"],
        view_epoch=int(state["view_epoch"]),
        workspace_id=normalize_workbench_id(state.get("workspace_id"), default="hiring"),
        system_role=state.get("system_role"),
        execution_mode=state.get("execution_mode", "review"),
        authenticated_user=state.get("authenticated_user"),
        operator_user_id=state.get("operator_user_id"),
        token_jti=state.get("token_jti"),
        bearer_token=bearer_token,
        run_id=UUID(state["run_id"]) if state.get("run_id") else None,
        active_job_id=state.get("active_job_id"),
        active_candidate_id=state.get("active_candidate_id"),
        selected_candidate_ids=list(state.get("selected_candidate_ids") or []),
        file_ids=list(state.get("file_ids") or []),
        kb_document_ids=list(state.get("kb_document_ids") or []),
        taint=taint,
        budget=budget,
        evidence_map=dict(state.get("evidence_map") or {}),
        executed_actions=list(state.get("executed_actions") or []),
        plan_items=list(state.get("plan_items") or []),
        delegation_counts=dict(state.get("delegation_counts") or {}),
        total_delegations=int(state.get("total_delegations") or 0),
        last_model_slot=state.get("last_model_slot"),
    )
    return ctx


def _export_ctx_to_state_patch(ctx: RunContext, prev_steps: list[dict[str, Any]]) -> dict[str, Any]:
    merged_steps = list(prev_steps) + [s.to_dict() for s in ctx.steps]
    return {
        "taint_flags": ctx.taint.to_dict(),
        "used_tokens": ctx.budget.used_tokens,
        "llm_calls": ctx.budget.llm_calls,
        "steps": merged_steps,
        "evidence_map": ctx.evidence_map,
        "executed_actions": ctx.executed_actions,
        "plan_items": ctx.plan_items,
        "delegation_counts": ctx.delegation_counts,
        "total_delegations": ctx.total_delegations,
        "last_model_slot": ctx.last_model_slot,
    }


async def _deterministic_supervisor_fallback(
    user_msg: str,
    ctx: RunContext,
    *,
    quota_exhausted: bool = False,
) -> str:
    """
    模型不可用或全部配额耗尽时的诚实降级处理：
    - 严禁把“查飞书/钉钉/企微/写文档/通用问答”乱路由到本地知识库或瞎答一句“命中 5 条真实条款”；
    - 仅对本机可确定性完成的附件解析或本地知识库关键词直查保留离线能力（并明确说明当前为离线模式）；
    - 其余依赖大模型理解或外部协同的任务，直接向用户坦白“当前模型调用额度已耗尽/服务暂不可用”，并告知哪些本地功能不受影响以及如何恢复。
    """
    msg = user_msg.strip()
    reason_banner = (
        "当前所配置的 AI 模型调用额度已用尽，暂时无法理解复杂指令或调用飞书 / 钉钉 / 企业微信等协同工具。"
        if quota_exhausted
        else "当前 AI 模型服务暂时不可用，暂时无法理解复杂指令或执行智能对话。"
    )
    next_steps = (
        "\n\n**接下来你可以这样做：**\n"
        "- 请补充当前模型平台的可用额度（如魔搭社区魔粒），或在后端配置新的有效模型 API Key 后重试；\n"
        "- **不受影响的功能**：工作台页面浏览、已有历史对话查看、「知识库与习惯」里的文档查阅与全文搜索均可正常使用。"
    )

    # 1. 仅当用户本轮明确上传了本地附件，才走本地离线解析兜底并附带状态说明
    if ctx.file_ids:
        res = await _run_single_delegation("data", msg, "读取并统计附件", ctx)
        body = str(res.data.get("conclusion") or res.summary or "").strip()
        if body:
            return f"### 本地离线文档解析结果\n\n> {reason_banner}以下为不依赖云端大模型的本地解析结果：\n\n{body}{next_steps}"

    # 2. 明确涉及飞书/钉钉/企业微信协同、或常规通用工作台问答：绝不瞎路由到本地知识库，直接诚实说明
    if ctx.workspace_id in ("general", "grj") or any(
        k in msg for k in ("飞书", "钉钉", "企业微信", "企微", "prd", "PRD", "请假", "日程", "审批", "发消息")
    ):
        title = "### AI 模型调用额度已耗尽" if quota_exhausted else "### AI 模型服务暂时不可用"
        return f"{title}\n\n{reason_banner}{next_steps}"

    # 3. 招聘工作台下，仅对可纯本地执行的明确查询保留结构化结果，否则同样诚实告知
    if any(k in msg for k in ("试用期", "五险一金", "公积金", "年假", "考勤", "内推", "职级", "公司制度")):
        res = await _run_single_delegation("research", msg, "检索企业制度知识库", ctx)
        body = str(res.data.get("conclusion") or res.summary or "").strip()
        return f"### 企业规章制度检索结果\n\n> {reason_banner}以下为本地知识库直查结果：\n\n{body}{next_steps}"
    if any(k in msg for k in ("漏斗", "瓶颈", "岗位列表", "在招岗位")):
        res = await _run_single_delegation("job", msg, "查询岗位与漏斗", ctx)
        body = str(res.data.get("conclusion") or res.summary or "").strip()
        return f"### 岗位与漏斗分析\n\n> {reason_banner}以下为本地数据直查结果：\n\n{body}{next_steps}"
    title = "### AI 模型调用额度已耗尽" if quota_exhausted else "### AI 模型服务暂时不可用"
    return f"{title}\n\n{reason_banner}{next_steps}"


_HTML_ARTIFACT_INTENT_RE = re.compile(
    r"(html|网页|小游戏|幻灯片|ppt|看板|测算器|流程图|sop|测评|雷达图|原型|计算器|交互页|可视化|单文件)",
    re.IGNORECASE,
)


def _merge_continuation_text(existing: str, continuation: str) -> str:
    """将模型续写片段平滑拼接到已有截断输出后，自动剔除偶发重复前缀与多余前导围栏。"""
    cont = continuation or ""
    if not cont.strip():
        return existing
    # 如果模型续写时多写了一个开头的 ```html 行，剥离它避免破坏原有围栏
    cont_stripped = re.sub(r"^\s*```(?:html|htm|javascript|js)?\s*\r?\n", "", cont, count=1, flags=re.IGNORECASE)
    # 去重接缝处最长不超过 80 字符的重叠子串
    tail = existing[-80:]
    max_ov = min(len(tail), len(cont_stripped))
    overlap = 0
    for k in range(max_ov, 4, -1):
        if tail.endswith(cont_stripped[:k]):
            overlap = k
            break
    return existing + cont_stripped[overlap:]


async def _supervisor_turn_node(state: SupervisorGraphState) -> dict[str, Any]:
    binding = _ACTIVE_RUNTIME_BINDING.get() or {}
    emit: EventEmitter | None = binding.get("emit")
    bearer_token: str | None = binding.get("bearer_token")

    ctx = _hydrate_ctx_from_state(state, bearer_token)
    settings = get_settings()
    max_sup_steps = max(2, settings.agent_max_steps)

    messages = list(state.get("supervisor_messages") or [])
    seen_fps = set(state.get("seen_fingerprints") or [])
    step_count = int(state.get("supervisor_step_count") or 0)
    prev_steps = list(state.get("steps") or [])
    turn_brief = str(state.get("turn_brief") or "")
    thinking_chunks: list[str] = [str(state.get("turn_thinking"))] if state.get("turn_thinking") else []
    round_thinking_chunks: list[str] = []

    async def _emit_brief_once(text: str) -> None:
        nonlocal turn_brief
        cleaned = " ".join((text or "").split()).strip()
        if not cleaned or turn_brief:
            return
        turn_brief = cleaned[:220]
        if emit is not None:
            await emit("brief", {"text": turn_brief})

    async def _emit_thinking_delta(chunk: str) -> None:
        if chunk:
            thinking_chunks.append(chunk)
            round_thinking_chunks.append(chunk)
            if emit is not None:
                await emit("thinking", {"agent": "OmniSupervisor", "text": chunk})

    async def _commit_round_thinking(round_ms: float) -> None:
        if not round_thinking_chunks:
            return
        merged = "".join(round_thinking_chunks).strip()
        round_thinking_chunks.clear()
        if not merged:
            return
        preview = " ".join(merged.split())
        short_sum = preview[:64] + ("…" if len(preview) > 64 else "")
        await record_stage_step(
            ctx,
            emit,
            stage="thinking",
            agent="OmniSupervisor",
            name="thinking",
            summary=f"推理分析：{short_sum}",
            latency_ms=round_ms,
            detail=merged[:2000],
        )

    async def _emit_text_delta(chunk: str) -> None:
        if emit is not None and chunk:
            await emit("delta", {"text": chunk})

    async def _on_tool_calls_started(interim_text: str) -> None:
        # 若模型在发起 tool_call 前先流出了简短开场说明，将其提升为开场摘要并清空正文缓冲，彻底杜绝重复拼接
        if emit is not None:
            await emit("reset_delta", {})
        cleaned = " ".join((interim_text or "").split()).strip()
        if 8 <= len(cleaned) <= 220:
            await _emit_brief_once(cleaned)

    delta_cb = _emit_text_delta if emit is not None else None
    thinking_cb = _emit_thinking_delta if emit is not None else None

    while step_count < max_sup_steps and not ctx.budget.exceeded:
        round_t0 = time.perf_counter()
        round_thinking_chunks.clear()
        allowed_specs = get_allowed_domain_tools("supervisor", ctx)
        allowed_map = {s.name: s for s in allowed_specs}
        tool_schemas = [openai_tool_schema(s) for s in allowed_specs]

        user_msg_text = str(state.get("user_message") or "")
        is_html_task = bool(_HTML_ARTIFACT_INTENT_RE.search(user_msg_text))
        turn_max_tokens = 12000 if is_html_task else 6000
        # 交互式 HTML 作品生成直接关闭冗长思考链，避免在 reasoning_content 中草拟整份代码导致耗时 >60s 或截断 </script>
        turn_enable_thinking = not is_html_task

        quota_exhausted_now = False
        try:
            llm_out = await call_llm_with_tools(
                messages=messages,
                tools=tool_schemas,
                temperature=0.0,
                max_tokens=turn_max_tokens,
                taint=ctx.taint,
                enable_thinking=turn_enable_thinking,
                on_text_delta=delta_cb,
                on_thinking_delta=thinking_cb,
                on_tool_calls_started=_on_tool_calls_started,
            )
        except AllFreeModelsExhaustedError:
            llm_out = None
            quota_exhausted_now = True

        if llm_out is None:
            fb_brief = (
                "当前配置的 AI 模型调用额度已用尽，暂时无法为您执行本次任务。"
                if quota_exhausted_now
                else "当前 AI 模型服务暂时不可用，暂时无法为您执行本次任务。"
            )
            await _emit_brief_once(fb_brief)
            await record_stage_step(
                ctx,
                emit,
                stage="reflection",
                agent="OmniSupervisor",
                name="fallback_router",
                summary=(
                    "检测到当前配置的模型额度已用尽，已停止无效兜底并向用户如实说明"
                    if quota_exhausted_now
                    else "当前模型服务暂不可用，已如实告知并保留不受影响的本地能力"
                ),
            )
            fb_text = await _deterministic_supervisor_fallback(
                state["user_message"],
                ctx,
                quota_exhausted=quota_exhausted_now,
            )
            return {
                **_export_ctx_to_state_patch(ctx, prev_steps),
                "supervisor_messages": messages,
                "pending_approval": None,
                "final_answer": fb_text,
                "turn_brief": turn_brief,
                "turn_thinking": "".join(thinking_chunks)[:4000],
                "streamed_final_answer": False,
                "degraded": True,
            }

        slot_id, turn = llm_out
        round_ms = round((time.perf_counter() - round_t0) * 1000.0, 1)
        ctx.last_model_slot = slot_id
        ctx.budget.record(turn.prompt_tokens, turn.completion_tokens)
        step_count += 1
        if turn.reasoning and not round_thinking_chunks:
            await _emit_thinking_delta(turn.reasoning)
        await _commit_round_thinking(round_ms)

        if not turn.tool_calls:
            final_txt = (turn.content or "").strip()
            was_streamed = bool(turn.streamed)
            cur_finish = turn.finish_reason

            # 续写触发时标记 needs_replace，确保前端无缝切换为续写合并后的完整正文
            continued_any = False
            for cont_round in range(1, 3):
                need_cont, cont_reason = detect_truncated_html_in_markdown(final_txt, cur_finish)
                if not need_cont or ctx.budget.exceeded:
                    break
                logger.warning(
                    "Detected truncated HTML output (round=%d, reason=%s), triggering auto-continuation",
                    cont_round,
                    cont_reason,
                )
                await record_stage_step(
                    ctx,
                    emit,
                    stage="reflection",
                    agent="OmniSupervisor",
                    name="html_continuation",
                    summary=f"检测到交互页面代码被截断，自动触发第 {cont_round} 轮无缝续写补全",
                    detail=cont_reason,
                )
                cont_messages = [
                    *messages,
                    {"role": "assistant", "content": final_txt},
                    {
                        "role": "user",
                        "content": (
                            "你刚才输出的 HTML 代码在末尾被长度限制截断了（尚未闭合 </script>、</body>、</html> 或 ```）。"
                            "请直接紧接着最后一个字符原样无缝续写剩余代码直到完整的 </script>、</body>、</html> 和闭合的 ``` 结束；"
                            "严禁重复前面已输出的内容，严禁输出任何解释性文字。"
                        ),
                    },
                ]
                try:
                    cont_out = await call_llm_with_tools(
                        messages=cont_messages,
                        tools=[],
                        temperature=0.0,
                        max_tokens=6000,
                        preferred_model=slot_id.split("/", 1)[-1] if "/" in slot_id else None,
                        taint=ctx.taint,
                        enable_thinking=False,
                    )
                except AllFreeModelsExhaustedError:
                    cont_out = None
                if cont_out is None:
                    break
                _, cont_turn = cont_out
                ctx.budget.record(cont_turn.prompt_tokens, cont_turn.completion_tokens)
                cont_piece = cont_turn.content or ""
                if not cont_piece.strip():
                    break
                merged_txt = _merge_continuation_text(final_txt, cont_piece)
                if merged_txt == final_txt:
                    break
                final_txt = merged_txt
                cur_finish = cont_turn.finish_reason
                continued_any = True

            if not turn_brief:
                await _emit_brief_once(_synthesize_direct_brief(state["user_message"], final_txt))
            return {
                **_export_ctx_to_state_patch(ctx, prev_steps),
                "supervisor_messages": messages,
                "seen_fingerprints": list(seen_fps),
                "supervisor_step_count": step_count,
                "pending_approval": None,
                "final_answer": final_txt,
                "turn_brief": turn_brief,
                "turn_thinking": "".join(thinking_chunks)[:4000],
                "streamed_final_answer": was_streamed and (not continued_any),
                "streamed_partial_before_replace": was_streamed and continued_any,
                "degraded": False,
            }

        # 本轮触发工具/子智能体调用：先确保开场摘要已展示在思考链路之上
        if not turn_brief:
            pre_text = " ".join((turn.content or "").split()).strip()
            if 8 <= len(pre_text) <= 220:
                await _emit_brief_once(pre_text)
            else:
                await _emit_brief_once(_synthesize_tool_brief(state["user_message"], turn.tool_calls))

        # 先把本轮 assistant tool_calls 消息写入序列
        messages.append(
            {
                "role": "assistant",
                "content": turn.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments or {}, ensure_ascii=False, default=str),
                        },
                    }
                    for tc in turn.tool_calls
                ],
            }
        )

        for idx, tc in enumerate(turn.tool_calls):
            fp = f"{tc.name}:{json.dumps(tc.arguments or {}, sort_keys=True, ensure_ascii=False, default=str)}"
            if fp in seen_fps and not tc.parse_error:
                await record_stage_step(
                    ctx,
                    emit,
                    stage="reflection",
                    agent="OmniSupervisor",
                    name="loop_guard",
                    summary="拦截重复调度动作，触发收敛并直接汇总已有结果",
                    detail=f"检测到同参数重复调用 {tc.name}，已阻止循环并要求推进下一步。",
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(
                            {"ok": False, "error": f"重复调用 '{tc.name}' 已被拦截，请直接总结或推进下一步。"},
                            ensure_ascii=False,
                        ),
                    }
                )
                continue
            if not tc.parse_error:
                seen_fps.add(fp)

            binding["current_tool_call_id"] = tc.id
            cur_allowed = {s.name: s for s in get_allowed_domain_tools("supervisor", ctx)}
            try:
                t_res = await execute_registered_tool(
                    agent_name="OmniSupervisor",
                    domain="supervisor",
                    call=tc,
                    allowed_map=cur_allowed,
                    ctx=ctx,
                    emit=emit,
                )
            except _ApprovalInterruptSignal as pause_sig:
                # 若同一批并行 tool_calls 还有后续未执行的 call，先填充挂起占位以保证消息格式闭合
                for rem_tc in turn.tool_calls[idx + 1 :]:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": rem_tc.id,
                            "content": json.dumps({"ok": False, "error": "前序写动作进入人工审批挂起，延后执行"}, ensure_ascii=False),
                        }
                    )
                if emit is not None:
                    await emit("approval_required", pause_sig.pending_payload)
                return {
                    **_export_ctx_to_state_patch(ctx, prev_steps),
                    "supervisor_messages": messages,
                    "seen_fingerprints": list(seen_fps),
                    "supervisor_step_count": step_count,
                    "pending_approval": pause_sig.pending_payload,
                    "final_answer": "",
                    "turn_brief": turn_brief,
                    "turn_thinking": "".join(thinking_chunks)[:4000],
                    "streamed_final_answer": False,
                    "degraded": False,
                }

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": t_res.to_llm_payload(),
                }
            )

    # 超出单轮上限时做一次无工具阶段性汇总（对外自然表达，不暴露内部步数/Token 预算黑话）
    await record_stage_step(
        ctx,
        emit,
        stage="reflection",
        agent="OmniSupervisor",
        name="budget_converge",
        summary="单轮连续查询步骤较多，正在汇总当前阶段成果",
    )
    messages.append(
        {
            "role": "user",
            "content": (
                "本轮连续查询已达到单轮安全上限，请不再调用任何工具，直接用自然清晰的中文整理当前已经获取的进展、关键数据和可直接使用的结论；"
                "若还有剩余步骤未拉取完，请在结尾温和提示用户“直接回复「继续」即可基于当前进度接着完成”，严禁向用户输出“步数预算已用尽”“Token预算超限”等内部工程术语。"
            ),
        }
    )
    final_txt = ""
    wrap_streamed = False
    try:
        wrap = await call_llm_with_tools(
            messages=messages,
            tools=[],
            temperature=0.0,
            max_tokens=1200,
            taint=ctx.taint,
            on_text_delta=delta_cb,
        )
        if wrap is not None:
            ctx.last_model_slot = wrap[0]
            ctx.budget.record(wrap[1].prompt_tokens, wrap[1].completion_tokens)
            final_txt = (wrap[1].content or "").strip()
            wrap_streamed = bool(wrap[1].streamed)
    except Exception:
        pass
    if not final_txt:
        final_txt = "已完成相关工具调用与数据处理，请查看上方执行轨迹详情。"
        wrap_streamed = False

    return {
        **_export_ctx_to_state_patch(ctx, prev_steps),
        "supervisor_messages": messages,
        "seen_fingerprints": list(seen_fps),
        "supervisor_step_count": step_count,
        "pending_approval": None,
        "final_answer": final_txt,
        "turn_brief": turn_brief,
        "turn_thinking": "".join(thinking_chunks)[:4000],
        "streamed_final_answer": wrap_streamed,
        "degraded": False,
    }


async def _approval_gate_node(state: SupervisorGraphState) -> dict[str, Any]:
    """
    独立持久化断点节点：
    首次进入时立即在 interrupt() 挂起落盘至 Postgres Checkpointer；
    收到 Command(resume=decision) 唤醒后，执行（或拒绝）挂起动作并将 ToolMessage 拼回消息历史，无缝跳回 supervisor_turn。
    """
    pending = state.get("pending_approval")
    if not pending:
        return {"pending_approval": None}

    # 在此挂起！恢复时 interrupt() 返回 verify_and_resolve_pending_action 的校验结果字典
    decision: dict[str, Any] = interrupt(pending)

    binding = _ACTIVE_RUNTIME_BINDING.get() or {}
    emit: EventEmitter | None = binding.get("emit")
    bearer_token: str | None = binding.get("bearer_token")
    ctx = _hydrate_ctx_from_state(state, bearer_token)
    prev_steps = list(state.get("steps") or [])

    messages = list(state.get("supervisor_messages") or [])
    tool_call_id = str(pending.get("toolCallId") or "call_submit")
    act_name = str(pending["action"])

    if decision.get("approved"):
        final_args = decision.get("args") or pending.get("args") or {}
        exec_res = await execute_approved_action(act_name, final_args, ctx)
        if emit is not None and exec_res.get("ok"):
            await emit("action_executed", exec_res)
        tool_payload = json.dumps(exec_res, ensure_ascii=False, default=str)
    else:
        tool_payload = json.dumps(
            {
                "ok": False,
                "rejectedByUser": True,
                "summary": f"用户已人工拒绝执行动作 '{act_name}'，请尊重用户决定并礼貌结束或询问替代方案。",
            },
            ensure_ascii=False,
        )

    messages.append(
        {
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": tool_payload,
        }
    )

    return {
        **_export_ctx_to_state_patch(ctx, prev_steps),
        "supervisor_messages": messages,
        "pending_approval": None,
    }


def _route_after_supervisor(state: SupervisorGraphState) -> Literal["approval_gate", "__end__"]:
    if state.get("pending_approval"):
        return "approval_gate"
    return "__end__"


async def _get_compiled_supervisor_graph():
    saver = await get_agent_checkpointer()
    builder = StateGraph(SupervisorGraphState)
    builder.add_node("supervisor_turn", _supervisor_turn_node)
    builder.add_node("approval_gate", _approval_gate_node)

    builder.add_edge(START, "supervisor_turn")
    builder.add_conditional_edges("supervisor_turn", _route_after_supervisor)
    builder.add_edge("approval_gate", "supervisor_turn")
    return builder.compile(checkpointer=saver)


# =============================================================================
# 会话短期记忆（按 role_mode + view_epoch + thread_id 分区）与 SSE 流式驱动器
# =============================================================================

_SESSION_TTL = 7200
_MEM_THREAD_HIST: dict[str, list[dict[str, str]]] = {}


def _hist_key(role_mode: str, view_epoch: int, thread_id: str) -> str:
    return f"hirejudge:agent:hist:{role_mode}:{view_epoch}:{thread_id}"


async def _load_thread_history(role_mode: str, view_epoch: int, thread_id: str) -> list[dict[str, str]]:
    key = _hist_key(role_mode, view_epoch, thread_id)
    cached = await cache_client.get_json(key)
    if isinstance(cached, list) and cached:
        return [m for m in cached if isinstance(m, dict) and "role" in m and "content" in m][-10:]
    mem = _MEM_THREAD_HIST.get(key)
    if mem:
        return list(mem[-10:])

    # Redis 过期、重启或页面刷新后，从 PostgreSQL agent_runs 自动回补同视角历史上下文
    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT user_message, final_answer
                FROM agent_runs
                WHERE thread_id = $1
                  AND role_mode = $2
                  AND status = 'completed'
                  AND final_answer <> ''
                ORDER BY created_at DESC
                LIMIT 6
                """,
                thread_id,
                role_mode,
            )
        rebuilt: list[dict[str, str]] = []
        for r in reversed(rows):
            u = str(r["user_message"] or "").strip()
            a = str(r["final_answer"] or "").strip()
            if u:
                rebuilt.append({"role": "user", "content": u[:800]})
            if a:
                rebuilt.append({"role": "assistant", "content": a[:1500]})
        trimmed = rebuilt[-10:]
        if trimmed:
            _MEM_THREAD_HIST[key] = trimmed
            await cache_client.set_json(key, trimmed, ttl_seconds=_SESSION_TTL)
        return trimmed
    except Exception:
        return []


async def clear_thread_history_cache(role_mode: str, view_epoch: int, thread_id: str) -> None:
    """删除历史会话时同步清理该线程在进程内存与 Redis 中的短期上下文缓存。"""
    prefix = f"hirejudge:agent:hist:{role_mode}:"
    suffix = f":{thread_id}"
    for k in list(_MEM_THREAD_HIST.keys()):
        if k.startswith(prefix) and k.endswith(suffix):
            _MEM_THREAD_HIST.pop(k, None)
    await cache_client.delete(_hist_key(role_mode, view_epoch, thread_id))


async def _append_thread_history(
    role_mode: str,
    view_epoch: int,
    thread_id: str,
    user_msg: str,
    assistant_msg: str,
) -> None:
    key = _hist_key(role_mode, view_epoch, thread_id)
    hist = await _load_thread_history(role_mode, view_epoch, thread_id)
    if user_msg:
        hist.append({"role": "user", "content": user_msg[:800]})
    if assistant_msg:
        hist.append({"role": "assistant", "content": assistant_msg[:1500]})
    trimmed = hist[-12:]
    _MEM_THREAD_HIST[key] = trimmed
    await cache_client.set_json(key, trimmed, ttl_seconds=_SESSION_TTL)


def _format_friendly_run_error(exc: Exception) -> str:
    """将底层网络/数据库/模型运行异常转化为面向业务人员的清晰中文提示（完整堆栈已由 logger.exception 留存）。"""
    return sanitize_user_visible_run_error(f"智能体运行异常：{exc}")


def _sse(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


async def stream_supervisor_run(
    *,
    thread_id: str | None,
    user_message: str,
    req_ctx: RequestContext,
    bearer_token: str | None,
    workspace_id: str = "hiring",
    active_job_id: str | None = None,
    active_candidate_id: str | None = None,
    selected_candidate_ids: list[str] | None = None,
    file_ids: list[str] | None = None,
    kb_document_ids: list[str] | None = None,
    auto_execute_internal: bool = False,
    manual_rule_slugs: list[str] | None = None,
    command_slug: str | None = None,
    resume_command_payload: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """
    统一驱动【全新问答】与【挂起恢复 (resume_command_payload != None)】的 SSE 事件流：
    依次推送 status / plan / agent_step / tool_call / tool_result / approval_required / action_executed / workbench_handoff / delta / citations / done。
    """
    t0 = time.perf_counter()
    tid = (thread_id or "").strip() or f"th_{uuid4().hex[:12]}"
    ws_id: WorkbenchId = normalize_workbench_id(workspace_id, default="hiring")
    role_mode: RoleMode = "hr_admin" if req_ctx.is_admin else "interviewer_blind"
    mode_info = await get_execution_mode_for_jti(role_mode, req_ctx.token_jti)
    exec_mode: ExecutionMode = (
        "turbo" if (role_mode == "hr_admin" and auto_execute_internal) else mode_info["mode"]
    )

    # 0. 默认通用工作台识别到明确招聘/简历筛选诉求时，温和推送跨工作台一键切换卡，严禁跨台越界处理
    if (
        ws_id == "general"
        and resume_command_payload is None
        and _HIRING_INTENT_HANDOFF_RE.search(user_message or "")
    ):
        can_hiring = req_ctx.can_access_hiring
        handoff_payload = {
            "targetWorkbench": "hiring",
            "targetName": "智筛 · 简历筛选工作台",
            "canAccess": can_hiring,
            "prompt": (user_message or "").strip(),
            "reason": (
                "该任务属于简历筛选与招聘流程管理，建议切换至「智筛 · 简历筛选工作台」继续处理。"
                if can_hiring
                else "该任务属于招聘业务范围，当前账号暂未开通「智筛 · 简历筛选工作台」访问权限。"
            ),
        }
        yield _sse("workbench_handoff", handoff_payload)
        guide_text = (
            "这项任务涉及简历筛选或招聘业务管理，当前所在的「智能工作」仅处理通用办公场景。\n\n"
            "点击下方按钮即可一键切换至 **「智筛 · 简历筛选工作台」** 并自动带入你的问题继续处理。"
            if can_hiring
            else "这项任务涉及简历筛选或招聘业务管理，当前账号仅开通了「智能工作」默认工作台，暂未开通 **「智筛 · 简历筛选工作台」** 权限。如需参与招聘协作，请联系系统管理员为你分配对应角色。"
        )
        yield _sse("delta", {"text": guide_text})
        yield _sse(
            "done",
            {
                "threadId": tid,
                "status": "completed",
                "executionMode": exec_mode,
                "steps": 0,
                "tokens": 0,
                "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
            },
        )
        return

    # 1. 送模脱敏边界提示（仅在招聘工作台生效）：外部大模型通道不接收原始手机号/邮箱/身份证号
    if ws_id == "hiring" and resume_command_payload is None and _PII_PROBE_RE.search(user_message or ""):
        refusal = (
            "### 隐私脱敏说明\n\n"
            "为保障候选人隐私安全，简历送入外部大模型分析前已自动完成脱敏处理，因此智能体对话通道无法直接读取手机号、邮箱或证件号。\n\n"
            "- **查看实名与联系方式**：请直接在「岗位与候选人」列表或点击「查看依据」打开候选人详情抽屉，页面顶部已直接展示真实姓名、电话、邮箱等联系信息（身份证号受安全策略保护不展示）；\n"
            "- **履历分析与对比**：如需核查项目细节、能力匹配度或面试题，可直接在本对话框提问。"
        )
        yield _sse("delta", {"text": refusal})
        yield _sse(
            "done",
            {
                "threadId": tid,
                "status": "completed",
                "executionMode": exec_mode,
                "steps": 0,
                "tokens": 0,
                "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
            },
        )
        return

    pool = await get_db_pool()
    if resume_command_payload is not None:
        run_id = UUID(str(resume_command_payload["run_id"]))
        async with pool.acquire() as conn:
            row_ws = await conn.fetchval(
                "UPDATE agent_runs SET status = 'running' WHERE id = $1 RETURNING workspace_id",
                run_id,
            )
            if row_ws:
                ws_id = normalize_workbench_id(str(row_ws), default=ws_id)
    else:
        async with pool.acquire() as conn:
            run_id = await conn.fetchval(
                """
                INSERT INTO agent_runs (thread_id, workspace_id, role_mode, user_id, view_epoch, token_jti, execution_mode, user_message, status)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'running')
                RETURNING id
                """,
                tid,
                ws_id,
                role_mode,
                req_ctx.operator_uuid,
                req_ctx.view_epoch,
                req_ctx.token_jti,
                exec_mode,
                user_message.strip(),
            )

    event_q: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

    async def _emit(ev_name: str, data: dict[str, Any]) -> None:
        await event_q.put((ev_name, data))

    graph = await _get_compiled_supervisor_graph()
    graph_config = {"configurable": {"thread_id": tid}}

    if resume_command_payload is None:
        personal_prompt_block = ""
        if ws_id == "grj" and req_ctx.operator_uuid is not None:
            resolved_cmd = (command_slug or "").strip() or None
            if not resolved_cmd and (user_message or "").strip().startswith("/"):
                first_tok = (user_message or "").strip().split(None, 1)[0].lstrip("/")
                if 1 <= len(first_tok) <= 40:
                    resolved_cmd = first_tok
            assembled = await assemble_personal_prompt_context(
                req_ctx.operator_uuid,
                scene="chat",
                manual_rule_slugs=manual_rule_slugs,
                command_slug=resolved_cmd,
            )
            personal_prompt_block = assembled.prompt_block
            yield _sse("active_rules", assembled.to_summary_dict())

        resolved_kb_ids, kb_prompt_block = await _resolve_referenced_kb_docs(
            kb_document_ids,
            user_message,
            can_access_hiring=req_ctx.can_access_hiring,
        )
        temp_ctx = RunContext(
            thread_id=tid,
            role_mode=role_mode,
            view_epoch=req_ctx.view_epoch,
            workspace_id=ws_id,
            system_role=req_ctx.system_role,
            execution_mode=exec_mode,
            authenticated_user=req_ctx.authenticated_user if req_ctx.is_admin else None,
            operator_user_id=str(req_ctx.operator_uuid) if req_ctx.operator_uuid else None,
            token_jti=req_ctx.token_jti if (req_ctx.is_admin or req_ctx.is_authenticated) else None,
            bearer_token=bearer_token if req_ctx.is_admin else None,
            run_id=run_id,
            active_job_id=active_job_id if ws_id == "hiring" else None,
            active_candidate_id=active_candidate_id if ws_id == "hiring" else None,
            selected_candidate_ids=list(selected_candidate_ids or [])[:5] if ws_id == "hiring" else [],
            file_ids=list(file_ids or []),
            kb_document_ids=resolved_kb_ids,
        )
        hist = await _load_thread_history(role_mode, req_ctx.view_epoch, tid)
        sup_msgs: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": _build_supervisor_system_prompt(
                    temp_ctx,
                    personal_prompt_block=personal_prompt_block,
                    kb_prompt_block=kb_prompt_block,
                ),
            },
            *hist,
            {"role": "user", "content": user_message.strip()},
        ]
        graph_input: Any = {
            "run_id": str(run_id),
            "thread_id": tid,
            "workspace_id": ws_id,
            "system_role": req_ctx.system_role,
            "role_mode": role_mode,
            "view_epoch": req_ctx.view_epoch,
            "execution_mode": exec_mode,
            "authenticated_user": temp_ctx.authenticated_user,
            "operator_user_id": temp_ctx.operator_user_id,
            "token_jti": temp_ctx.token_jti,
            "active_job_id": temp_ctx.active_job_id,
            "active_candidate_id": temp_ctx.active_candidate_id,
            "selected_candidate_ids": temp_ctx.selected_candidate_ids,
            "file_ids": temp_ctx.file_ids,
            "kb_document_ids": temp_ctx.kb_document_ids,
            "user_message": user_message.strip(),
            "supervisor_messages": sup_msgs,
            "seen_fingerprints": [],
            "supervisor_step_count": 0,
            "taint_flags": {},
            "used_tokens": 0,
            "llm_calls": 0,
            "steps": [],
            "evidence_map": {},
            "executed_actions": [],
            "plan_items": [],
            "delegation_counts": {},
            "total_delegations": 0,
            "last_model_slot": None,
            "pending_approval": None,
            "final_answer": "",
            "turn_brief": "",
            "turn_thinking": "",
            "streamed_final_answer": False,
            "degraded": False,
        }
    else:
        graph_input = Command(resume=resume_command_payload)

    final_state_holder: dict[str, Any] = {}
    run_error_holder: list[Exception] = []

    async def _runner() -> None:
        tok = _ACTIVE_RUNTIME_BINDING.set(
            {
                "emit": _emit,
                "bearer_token": bearer_token if req_ctx.is_admin else None,
                "current_tool_call_id": None,
            }
        )
        try:
            out_state = await graph.ainvoke(graph_input, config=graph_config)
            if isinstance(out_state, dict):
                final_state_holder.update(out_state)
        except Exception as exc:
            logger.exception("Supervisor graph execution failed: %s", exc)
            run_error_holder.append(exc)
        finally:
            _ACTIVE_RUNTIME_BINDING.reset(tok)
            await event_q.put(None)

    yield _sse("status", {"phase": "running", "message": "正在分析您的需求并处理中…"})
    task = asyncio.create_task(_runner())

    while True:
        item = await event_q.get()
        if item is None:
            break
        ev_name, ev_data = item
        yield _sse(ev_name, ev_data)

    await task

    if run_error_holder:
        err_txt = _format_friendly_run_error(run_error_holder[0])
        async with pool.acquire() as conn:
            await conn.execute("UPDATE agent_runs SET status = 'failed', final_answer = $2 WHERE id = $1", run_id, err_txt)
        yield _sse("delta", {"text": err_txt})
        yield _sse(
            "done",
            {
                "threadId": tid,
                "status": "failed",
                "executionMode": exec_mode,
                "steps": 0,
                "tokens": 0,
                "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
            },
        )
        return

    # 判断是否在 approval_gate 挂起等待人工审批
    is_paused = bool(final_state_holder.get("pending_approval"))
    steps_list = list(final_state_holder.get("steps") or [])
    turn_brief_val = str(final_state_holder.get("turn_brief") or "").strip()
    turn_thinking_val = str(final_state_holder.get("turn_thinking") or "").strip()
    persisted_steps = list(steps_list)
    if turn_brief_val or turn_thinking_val:
        persisted_steps.append(
            {
                "kind": "meta",
                "brief": turn_brief_val[:300],
                "thinking": turn_thinking_val[:4000],
            }
        )
    taint_dict = final_state_holder.get("taint_flags") or {}
    used_toks = int(final_state_holder.get("used_tokens") or 0)

    if is_paused:
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE agent_runs
                SET status = 'awaiting_approval', steps = $2::jsonb, taint_flags = $3::jsonb, total_tokens = $4
                WHERE id = $1
                """,
                run_id,
                json.dumps(persisted_steps, ensure_ascii=False),
                json.dumps(taint_dict, ensure_ascii=False),
                used_toks,
            )
        yield _sse(
            "done",
            {
                "threadId": tid,
                "runId": str(run_id),
                "status": "awaiting_approval",
                "executionMode": exec_mode,
                "modelSlot": final_state_holder.get("last_model_slot"),
                "steps": len(steps_list),
                "tokens": used_toks,
                "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
            },
        )
        return

    # 强制执行输出护栏中间件（PII 二次清洗 + 幻觉引用剔除 + 个人隐式习惯提议剥离）
    raw_ans = str(final_state_holder.get("final_answer") or "").strip()
    habit_suggestion_txt = ""
    if ws_id == "grj":
        m_hab = _HABIT_SUGGESTION_RE.search(raw_ans)
        if m_hab:
            habit_suggestion_txt = m_hab.group(1).strip()[:280]
            raw_ans = _HABIT_SUGGESTION_RE.sub("", raw_ans).strip()
    clean_ans = scrub_output_pii(raw_ans) or "任务已处理完成。"
    clean_ans, artifact_reports, artifact_changed = await heal_broken_markdown_artifacts(clean_ans)
    healed_count = sum(1 for r in artifact_reports if r.get("healed"))
    if healed_count > 0:
        heal_step = {
            "kind": "stage",
            "stage": "reflection",
            "agent": "OmniSupervisor",
            "tool": "artifact_self_heal",
            "name": "artifact_self_heal",
            "argsPreview": "",
            "ok": True,
            "summary": f"质检拦截到交互脚本截断或语法缺陷，已自动静默修复 {healed_count} 份交互作品",
        }
        steps_list.append(heal_step)
        persisted_steps.insert(len(steps_list) - 1, heal_step)
        yield _sse("stage", heal_step)
    ev_map = final_state_holder.get("evidence_map") or {}
    valid_citations = filter_valid_citations(clean_ans, ev_map)

    # 若本轮建立了任务规划清单，在正常收尾时将未显式封口的步骤置为 done 并同步持久化
    raw_final_plan = list(final_state_holder.get("plan_items") or [])
    if raw_final_plan:
        finalized_plan = [
            {
                **it,
                "status": "done" if it.get("status") in ("pending", "in_progress") else it.get("status", "done"),
            }
            for it in raw_final_plan
            if isinstance(it, dict) and it.get("title")
        ]
        if finalized_plan:
            yield _sse("plan", {"items": finalized_plan})
            for st in reversed(persisted_steps):
                if isinstance(st, dict) and (st.get("stage") == "planning" or st.get("tool") == "plan_tasks"):
                    st["planItems"] = finalized_plan
                    break

    # 记录并推送最终 Synthesis 阶段（结果汇总 + 隐私脱敏与证据核验）
    synth_latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    synth_summary = (
        f"完成综合归纳、隐私脱敏与原文依据核验（关联 {len(valid_citations)} 条依据）"
        if valid_citations
        else "完成最终结果汇总与隐私脱敏安全核验"
    )
    synth_step = {
        "kind": "stage",
        "stage": "synthesis",
        "agent": "OmniSupervisor",
        "tool": "synthesis",
        "name": "synthesis",
        "argsPreview": "",
        "ok": True,
        "summary": synth_summary,
        "latencyMs": synth_latency_ms,
    }
    steps_list.append(synth_step)
    persisted_steps.insert(len(steps_list) - 1, synth_step)
    yield _sse("stage", synth_step)

    # 若之前流式输出过残缺版且经过续写/自愈覆写，则发原子 replace_answer 同步最终完整正文；
    # 若完全未流式输出过（如降级兜底或测试桩），仍发 delta 块保证所有客户端兼容。
    if final_state_holder.get("streamed_partial_before_replace") or (
        final_state_holder.get("streamed_final_answer") and artifact_changed
    ):
        yield _sse("replace_answer", {"text": clean_ans})
    elif not final_state_holder.get("streamed_final_answer"):
        chunk_size = 120
        for start in range(0, len(clean_ans), chunk_size):
            yield _sse("delta", {"text": clean_ans[start : start + chunk_size]})

    if valid_citations:
        yield _sse("citations", {"items": valid_citations})

    if ws_id == "grj" and habit_suggestion_txt:
        yield _sse("habit_suggestion", {"suggestion": habit_suggestion_txt})

    should_generate_title = False
    async with pool.acquire() as conn:
        await conn.execute(
            """
            UPDATE agent_runs
            SET status = 'completed',
                final_answer = $2,
                steps = $3::jsonb,
                taint_flags = $4::jsonb,
                total_tokens = $5
            WHERE id = $1
            """,
            run_id,
            clean_ans,
            json.dumps(persisted_steps, ensure_ascii=False),
            json.dumps(taint_dict, ensure_ascii=False),
            used_toks,
        )
        if resume_command_payload is None:
            titles_map = await load_thread_titles(conn, role_mode)
            if tid not in titles_map:
                should_generate_title = True

    await _append_thread_history(
        role_mode,
        req_ctx.view_epoch,
        tid,
        user_message if resume_command_payload is None else "[人工审批恢复执行]",
        clean_ans,
    )

    # 在发送 done 之前先异步启动轻量模型标题生成任务（不阻塞正文完成，同时在 done 后推送 title 帧）
    async def _bg_generate_and_save_title() -> str | None:
        try:
            raw_title = await generate_thread_title_llm(user_message, clean_ans)
            if not raw_title:
                return None
            clean_t = sanitize_thread_title(raw_title, fallback=user_message[:24])
            async with pool.acquire() as tconn:
                written, final_t = await save_thread_title(
                    tconn, role_mode, tid, clean_t, manual=False
                )
            return final_t if written else None
        except Exception as exc:
            logger.debug("Background title task failed for %s: %s", tid, exc)
            return None

    title_task: asyncio.Task[str | None] | None = (
        asyncio.create_task(_bg_generate_and_save_title()) if should_generate_title else None
    )

    yield _sse(
        "done",
        {
            "threadId": tid,
            "runId": str(run_id),
            "status": "completed",
            "executionMode": exec_mode,
            "modelSlot": final_state_holder.get("last_model_slot"),
            "degraded": bool(final_state_holder.get("degraded")),
            "steps": len(steps_list),
            "tokens": used_toks,
            "latencyMs": round((time.perf_counter() - t0) * 1000.0, 1),
        },
    )

    # done 已送达前端（输入框即时解锁），顺带等待最多 6.5s 将异步生成的标题平滑推送给前端
    if title_task is not None:
        try:
            gen_title = await asyncio.wait_for(asyncio.shield(title_task), timeout=6.5)
            if gen_title:
                yield _sse("title", {"threadId": tid, "title": gen_title})
        except asyncio.TimeoutError:
            pass
        except Exception:
            pass
