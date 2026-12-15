"""
通用多轮智能体推理与工具调用循环（run_agent_loop）：
1. 按 (role_mode, taint_flags) 动态计算每一步允许暴露的工具 Schema；
2. 原生 Tool Calling + JSON 协议模拟双兼容；
3. 工具参数 Pydantic 校验失败、业务异常、空结果均转化为结构化 ToolMessage 回喂模型实现自纠；
4. 重复调用指纹检测（同工具+同参数连续/重复调用直接拦截并提示换策略）；
5. 步数上限（agent_max_steps）与 Token 预算上限（agent_token_budget）硬熔断，超限时触发无工具收尾总结。
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import hashlib
import json
import logging
import time
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from agents.llm_client import ToolCallItem, call_llm_with_tools
from agents.runtime.context import (
    ActionProposal,
    AgentOutcome,
    EventEmitter,
    RunContext,
    StepRecord,
    TraceStage,
)
from agents.runtime.registry import (
    REGISTRY,
    ToolResult,
    ToolSpec,
    WRITE_RISKS,
    get_allowed_domain_tools,
    openai_tool_schema,
)
from core.config import get_settings
from core.exceptions import AllFreeModelsExhaustedError

logger = logging.getLogger(__name__)

FallbackHandler = Callable[[str, RunContext], Awaitable[AgentOutcome]]


@dataclass
class AgentSpec:
    name: str
    label: str
    domain: str
    build_system_prompt: Callable[[RunContext], str]
    max_steps: int | None = None
    force_json_simulation: bool = False
    fallback_handler: FallbackHandler | None = None


def _call_fingerprint(tool_name: str, args: dict[str, Any]) -> str:
    canonical = json.dumps(args or {}, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{tool_name}:{canonical}".encode("utf-8")).hexdigest()[:20]


def _preview_args(args: dict[str, Any]) -> str:
    raw = json.dumps(args or {}, ensure_ascii=False, default=str)
    return raw if len(raw) <= 140 else raw[:137] + "..."


async def record_stage_step(
    ctx: RunContext,
    emit: EventEmitter | None,
    *,
    stage: TraceStage,
    agent: str,
    name: str,
    summary: str,
    ok: bool = True,
    latency_ms: float = 0.0,
    args_preview: str = "",
    detail: str | None = None,
    plan_items: list[dict[str, str]] | None = None,
    parent_agent: str | None = None,
    span_id: str | None = None,
    kind: str = "stage",
) -> StepRecord:
    """将阶段性思考/规划/调度/反思/汇总节点写入 RunContext.steps 并同步推送至 SSE。"""
    norm_kind = kind if kind in ("stage", "agent", "tool") else "stage"
    step = StepRecord(
        agent=agent,
        tool=name,
        args_preview=args_preview,
        ok=ok,
        summary=summary,
        latency_ms=round(latency_ms, 1),
        stage=stage,
        kind=norm_kind,  # type: ignore[arg-type]
        detail=detail,
        plan_items=plan_items,
        parent_agent=parent_agent,
        span_id=span_id,
    )
    ctx.steps.append(step)
    if emit is not None:
        payload: dict[str, Any] = {
            "kind": norm_kind,
            "stage": stage,
            "agent": agent,
            "name": name,
            "summary": summary,
            "ok": ok,
            "latencyMs": step.latency_ms,
        }
        if args_preview:
            payload["argsPreview"] = args_preview
        if detail:
            payload["detail"] = detail
        if plan_items:
            payload["planItems"] = plan_items
        if parent_agent:
            payload["parentAgent"] = parent_agent
        if span_id:
            payload["spanId"] = span_id
        await emit("stage", payload)
    return step


async def execute_registered_tool(
    agent_name: str,
    domain: str,
    call: ToolCallItem,
    allowed_map: dict[str, ToolSpec],
    ctx: RunContext,
    emit: EventEmitter | None = None,
    parent_agent: str | None = None,
    span_id: str | None = None,
) -> ToolResult:
    """在强鉴权、强参数校验与污染追踪下执行单个已注册工具。"""
    t0 = time.perf_counter()
    args_prev = _preview_args(call.arguments)
    if emit is not None and call.name not in ("delegate", "delegate_parallel"):
        await emit(
            "tool_call",
            {
                "agent": agent_name,
                "tool": call.name,
                "argsPreview": args_prev,
                "parentAgent": parent_agent,
                "spanId": span_id,
            },
        )

    # 1. JSON 参数语法错误回传自纠
    if call.parse_error:
        res = ToolResult(
            ok=False,
            summary="工具参数 JSON 解析失败",
            error=call.parse_error,
            hint="请检查参数 JSON 格式，确保传入合法的键值对对象后重试。",
        )
        await _record_and_emit_result(
            agent_name, call.name, args_prev, res, t0, ctx, emit, parent_agent=parent_agent, span_id=span_id
        )
        return res

    # 2. 白名单与角色/污染越权硬拦截
    spec = allowed_map.get(call.name)
    if spec is None:
        global_spec = REGISTRY.get(call.name)
        if global_spec is not None and (
            ctx.role_mode not in global_spec.roles
            or (ctx.role_mode != "hr_admin" and global_spec.risk in WRITE_RISKS)
        ):
            err_msg = f"权限拒绝：当前视角（{ctx.role_mode}）无权调用工具 '{call.name}'。"
            hint = "请仅使用当前允许的只读工具，并告知用户该操作需切换至 HR 管理员视角。"
        elif global_spec is not None and ctx.taint.candidate_data and global_spec.touches_external_network:
            err_msg = f"安全隔离拦截：当前会话已加载候选人内部数据，禁止调用外网工具 '{call.name}'。"
            hint = "请基于已获取的内部数据直接作答，或提示用户新建独立会话进行外部联网查询。"
        else:
            err_msg = f"未知或不属于当前智能体域（{domain}）的工具：'{call.name}'。"
            hint = f"请仅从可用工具列表中选择：{', '.join(allowed_map.keys())}"
        res = ToolResult(ok=False, summary=err_msg, error=err_msg, hint=hint)
        await _record_and_emit_result(
            agent_name, call.name, args_prev, res, t0, ctx, emit, parent_agent=parent_agent, span_id=span_id
        )
        return res

    # 3. Pydantic 强类型参数校验（失败回传字段级提示让模型自纠）
    try:
        validated_args = spec.args_model.model_validate(call.arguments or {})
    except ValidationError as v_exc:
        res = ToolResult(
            ok=False,
            summary=f"工具 '{call.name}' 参数校验未通过",
            error=str(v_exc.errors(include_url=False)),
            hint="请根据上述字段错误修正参数类型或补齐必填项后重新调用。",
        )
        await _record_and_emit_result(
            agent_name, call.name, args_prev, res, t0, ctx, emit, parent_agent=parent_agent, span_id=span_id
        )
        return res

    # 4. 执行工具 handler 并捕获业务异常回传
    try:
        res = await spec.handler(validated_args, ctx)
    except Exception as exc:
        # 注意：LangGraph GraphInterrupt 与内部审批挂起信号不能被当作普通业务异常吞掉，必须向上抛出！
        if exc.__class__.__name__ in ("GraphInterrupt", "NodeInterrupt", "_ApprovalInterruptSignal"):
            raise
        logger.warning("Tool '%s' raised exception: %s", call.name, exc)
        res = ToolResult(
            ok=False,
            summary=f"工具 '{call.name}' 执行异常: {exc}",
            error=str(exc),
            hint="请检查传入的 ID/条件是否有效，或改用其他查询工具。",
        )

    # 5. 更新污染标记、全局证据字典与动作草案收集器
    if spec.taints:
        ctx.taint.apply_taints(spec.taints)
    if res.detected_injection:
        ctx.taint.injection = True
    if res.evidences:
        assigned = ctx.register_evidences(res.evidences)
        res.data.setdefault("evidenceTags", assigned)
    if res.proposals:
        ctx.proposals.extend(res.proposals)

    await _record_and_emit_result(
        agent_name, call.name, args_prev, res, t0, ctx, emit, parent_agent=parent_agent, span_id=span_id
    )
    return res


async def _record_and_emit_result(
    agent_name: str,
    tool_name: str,
    args_prev: str,
    res: ToolResult,
    t0: float,
    ctx: RunContext,
    emit: EventEmitter | None,
    parent_agent: str | None = None,
    span_id: str | None = None,
) -> None:
    ms = round((time.perf_counter() - t0) * 1000.0, 1)

    # delegate / delegate_parallel 已在进入子智能体前发射过 Orchestration 阶段节点；仅在失败时记录 Reflection
    if tool_name in ("delegate", "delegate_parallel"):
        if not res.ok:
            await record_stage_step(
                ctx,
                emit,
                stage="reflection",
                agent=agent_name,
                name=tool_name,
                summary=f"调度受限并触发自纠：{res.summary}",
                ok=False,
                latency_ms=ms,
                args_preview=args_prev,
                detail=res.hint or res.error,
            )
        return

    if tool_name == "plan_tasks" and res.ok:
        await record_stage_step(
            ctx,
            emit,
            stage="planning",
            agent=agent_name,
            name=tool_name,
            summary=res.summary,
            ok=res.ok,
            latency_ms=ms,
            plan_items=list(ctx.plan_items) if ctx.plan_items else None,
        )
        return

    step = StepRecord(
        agent=agent_name,
        tool=tool_name,
        args_preview=args_prev,
        ok=res.ok,
        summary=res.summary,
        latency_ms=ms,
        stage="tool_call",
        kind="tool",
        parent_agent=parent_agent,
        span_id=span_id,
    )
    ctx.steps.append(step)
    if emit is not None:
        payload: dict[str, Any] = {
            "kind": "tool",
            "stage": "tool_call",
            "agent": agent_name,
            "tool": tool_name,
            "argsPreview": args_prev,
            "ok": res.ok,
            "summary": res.summary,
            "latencyMs": ms,
        }
        if parent_agent:
            payload["parentAgent"] = parent_agent
        if span_id:
            payload["spanId"] = span_id
        await emit("tool_result", payload)

    # 工具失败或被安全/参数校验拦截时，显式记录 Observation / Reflection 自纠节点
    if not res.ok:
        detail_msg = res.hint or res.error or "已将错误约束回喂模型，准备调整参数或切换策略重试。"
        await record_stage_step(
            ctx,
            emit,
            stage="reflection",
            agent=agent_name,
            name="self_correction",
            summary=f"观察到工具执行受阻，已触发自动反思与纠偏",
            ok=False,
            latency_ms=0.0,
            detail=detail_msg,
            parent_agent=parent_agent,
            span_id=span_id,
        )


async def run_agent_loop(
    spec: AgentSpec,
    task_prompt: str,
    ctx: RunContext,
    emit: EventEmitter | None = None,
    extra_history: list[dict[str, str]] | None = None,
) -> AgentOutcome:
    """运行单个智能体的多轮感知—工具调用—自纠—总结循环。"""
    settings = get_settings()
    max_steps = spec.max_steps if spec.max_steps is not None else settings.agent_max_steps
    span_id = f"sub_{uuid4().hex[:8]}"
    t_agent = time.perf_counter()

    sub_step = StepRecord(
        agent=spec.name,
        tool=spec.label,
        args_preview="",
        ok=True,
        summary=f"{spec.label}接手子任务并开始执行",
        latency_ms=0.0,
        stage="sub_agent",
        kind="agent",
        span_id=span_id,
    )
    ctx.steps.append(sub_step)
    if emit is not None:
        await emit(
            "agent_step",
            {
                "agent": spec.name,
                "label": spec.label,
                "phase": "start",
                "stage": "sub_agent",
                "spanId": span_id,
                "summary": sub_step.summary,
            },
        )

    async def _finish_sub_step(summary_text: str, ok_flag: bool = True) -> None:
        sub_step.latency_ms = round((time.perf_counter() - t_agent) * 1000.0, 1)
        sub_step.summary = summary_text
        sub_step.ok = ok_flag
        if emit is not None:
            await emit(
                "agent_step",
                {
                    "agent": spec.name,
                    "label": spec.label,
                    "phase": "end",
                    "stage": "sub_agent",
                    "spanId": span_id,
                    "ok": ok_flag,
                    "latencyMs": sub_step.latency_ms,
                    "summary": summary_text,
                },
            )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": spec.build_system_prompt(ctx)},
    ]
    for h in (extra_history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            messages.append({"role": h["role"], "content": str(h["content"])[:600]})
    messages.append({"role": "user", "content": task_prompt})

    seen_fingerprints: set[str] = set()
    local_observations: list[dict[str, Any]] = []
    start_proposal_idx = len(ctx.proposals)
    stopped_reason: Any = "completed"
    used_slot: str | None = None

    for _step_idx in range(max_steps):
        if ctx.budget.exceeded:
            stopped_reason = "budget_exceeded"
            break

        allowed_specs = get_allowed_domain_tools(spec.domain, ctx)
        allowed_map = {s.name: s for s in allowed_specs}
        tool_schemas = [openai_tool_schema(s) for s in allowed_specs]

        try:
            llm_out = await call_llm_with_tools(
                messages=messages,
                tools=tool_schemas,
                temperature=0.0,
                max_tokens=1500,
                force_json_simulation=spec.force_json_simulation,
                taint=ctx.taint,
            )
        except AllFreeModelsExhaustedError:
            llm_out = None

        if llm_out is None:
            if spec.fallback_handler is not None:
                await record_stage_step(
                    ctx,
                    emit,
                    stage="reflection",
                    agent=spec.name,
                    name="fallback_engine",
                    summary=f"{spec.label}主模型暂不可用，自动切换确定性规则引擎执行",
                    parent_agent=spec.name,
                    span_id=span_id,
                )
                fb_out = await spec.fallback_handler(task_prompt, ctx)
                await _finish_sub_step(f"{spec.label}已通过规则兜底完成")
                return fb_out
            stopped_reason = "degraded"
            break

        used_slot, turn = llm_out
        ctx.last_model_slot = used_slot
        ctx.budget.record(turn.prompt_tokens, turn.completion_tokens)

        if not turn.tool_calls:
            final_txt = (turn.content or "").strip()
            obs_note = f"（完成 {len(local_observations)} 次观测）" if local_observations else ""
            await _finish_sub_step(f"{spec.label}已完成分析{obs_note}")
            return AgentOutcome(
                agent_name=spec.name,
                final_text=final_txt,
                observations=local_observations,
                proposals=ctx.proposals[start_proposal_idx:],
                stopped_reason="completed",
                model_slot=used_slot,
            )

        # 追加 assistant tool_calls 消息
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

        for tc in turn.tool_calls:
            fp = _call_fingerprint(tc.name, tc.arguments)
            if fp in seen_fingerprints and not tc.parse_error:
                await record_stage_step(
                    ctx,
                    emit,
                    stage="reflection",
                    agent=spec.name,
                    name="loop_guard",
                    summary=f"拦截重复工具调用，引导调整查询参数或收敛结论",
                    detail=f"检测到同参数重复调用 {tc.name}，已由循环熔断器阻断并回喂收敛提示。",
                    parent_agent=spec.name,
                    span_id=span_id,
                )
                dup_msg = json.dumps(
                    {
                        "ok": False,
                        "error": f"检测到重复调用工具 '{tc.name}' 且参数完全相同，已被循环熔断器拦截。",
                        "hint": "请基于已有观测结果直接给出最终结论，或修改查询参数。",
                    },
                    ensure_ascii=False,
                )
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": dup_msg})
                continue

            if not tc.parse_error:
                seen_fingerprints.add(fp)

            # 每次调用前重新获取 allowed_map，确保同轮前一个工具触发污染后后一个工具立即受限！
            current_allowed = {s.name: s for s in get_allowed_domain_tools(spec.domain, ctx)}
            t_res = await execute_registered_tool(
                agent_name=spec.name,
                domain=spec.domain,
                call=tc,
                allowed_map=current_allowed,
                ctx=ctx,
                emit=emit,
                parent_agent=spec.name,
                span_id=span_id,
            )
            local_observations.append({"tool": tc.name, "ok": t_res.ok, "summary": t_res.summary, "data": t_res.data})
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": t_res.to_llm_payload(),
                }
            )
    else:
        stopped_reason = "max_steps"

    # 若因达到步数或预算上限退出循环，发起一次无工具强制收尾调用
    final_summary = ""
    if stopped_reason in ("max_steps", "budget_exceeded"):
        messages.append(
            {
                "role": "user",
                "content": "已达到工具调用步数或预算上限，请不再调用任何工具，直接基于上述已获取的观测结果输出简洁结论。",
            }
        )
        try:
            wrap_out = await call_llm_with_tools(
                messages=messages,
                tools=[],
                temperature=0.0,
                max_tokens=1000,
                force_json_simulation=spec.force_json_simulation,
                taint=ctx.taint,
            )
            if wrap_out is not None:
                used_slot, wrap_turn = wrap_out
                ctx.budget.record(wrap_turn.prompt_tokens, wrap_turn.completion_tokens)
                final_summary = (wrap_turn.content or "").strip()
        except Exception:
            pass

    if not final_summary:
        if local_observations:
            final_summary = "\n".join(f"- {o['summary']}" for o in local_observations)
        elif spec.fallback_handler is not None:
            fb_out = await spec.fallback_handler(task_prompt, ctx)
            await _finish_sub_step(f"{spec.label}已通过规则兜底完成")
            return fb_out

    reason_cn = {
        "completed": "已完成",
        "degraded": "已由规则兜底完成",
        "max_steps": "已达步数上限并收尾",
        "budget_exceeded": "已达额度上限并收尾",
    }.get(stopped_reason, stopped_reason)
    if stopped_reason in ("max_steps", "budget_exceeded"):
        await record_stage_step(
            ctx,
            emit,
            stage="reflection",
            agent=spec.name,
            name="budget_converge",
            summary=f"{spec.label}{reason_cn}，基于已有观测直接汇总结论",
            parent_agent=spec.name,
            span_id=span_id,
        )
    await _finish_sub_step(f"{spec.label}{reason_cn}")

    return AgentOutcome(
        agent_name=spec.name,
        final_text=final_summary,
        observations=local_observations,
        proposals=ctx.proposals[start_proposal_idx:],
        stopped_reason=stopped_reason,
        model_slot=used_slot,
    )
