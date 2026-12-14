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

from pydantic import ValidationError

from agents.llm_client import ToolCallItem, call_llm_with_tools
from agents.runtime.context import (
    ActionProposal,
    AgentOutcome,
    EventEmitter,
    RunContext,
    StepRecord,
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


async def execute_registered_tool(
    agent_name: str,
    domain: str,
    call: ToolCallItem,
    allowed_map: dict[str, ToolSpec],
    ctx: RunContext,
    emit: EventEmitter | None = None,
) -> ToolResult:
    """在强鉴权、强参数校验与污染追踪下执行单个已注册工具。"""
    t0 = time.perf_counter()
    args_prev = _preview_args(call.arguments)
    if emit is not None:
        await emit(
            "tool_call",
            {"agent": agent_name, "tool": call.name, "argsPreview": args_prev},
        )

    # 1. JSON 参数语法错误回传自纠
    if call.parse_error:
        res = ToolResult(
            ok=False,
            summary="工具参数 JSON 解析失败",
            error=call.parse_error,
            hint="请检查参数 JSON 格式，确保传入合法的键值对对象后重试。",
        )
        await _record_and_emit_result(agent_name, call.name, args_prev, res, t0, ctx, emit)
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
        await _record_and_emit_result(agent_name, call.name, args_prev, res, t0, ctx, emit)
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
        await _record_and_emit_result(agent_name, call.name, args_prev, res, t0, ctx, emit)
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

    await _record_and_emit_result(agent_name, call.name, args_prev, res, t0, ctx, emit)
    return res


async def _record_and_emit_result(
    agent_name: str,
    tool_name: str,
    args_prev: str,
    res: ToolResult,
    t0: float,
    ctx: RunContext,
    emit: EventEmitter | None,
) -> None:
    ms = round((time.perf_counter() - t0) * 1000.0, 1)
    step = StepRecord(
        agent=agent_name,
        tool=tool_name,
        args_preview=args_prev,
        ok=res.ok,
        summary=res.summary,
        latency_ms=ms,
    )
    ctx.steps.append(step)
    if emit is not None:
        await emit(
            "tool_result",
            {
                "agent": agent_name,
                "tool": tool_name,
                "argsPreview": args_prev,
                "ok": res.ok,
                "summary": res.summary,
                "latencyMs": ms,
            },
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

    if emit is not None:
        await emit("agent_step", {"agent": spec.name, "label": spec.label, "phase": "start", "summary": f"{spec.label}开始处理任务"})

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
                fb_out = await spec.fallback_handler(task_prompt, ctx)
                if emit is not None:
                    await emit("agent_step", {"agent": spec.name, "label": spec.label, "phase": "end", "summary": f"{spec.label}已通过确定性引擎完成"})
                return fb_out
            stopped_reason = "degraded"
            break

        used_slot, turn = llm_out
        ctx.last_model_slot = used_slot
        ctx.budget.record(turn.prompt_tokens, turn.completion_tokens)

        if not turn.tool_calls:
            final_txt = (turn.content or "").strip()
            if emit is not None:
                await emit("agent_step", {"agent": spec.name, "label": spec.label, "phase": "end", "summary": f"{spec.label}已完成推理"})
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
            return await spec.fallback_handler(task_prompt, ctx)

    if emit is not None:
        await emit("agent_step", {"agent": spec.name, "label": spec.label, "phase": "end", "summary": f"{spec.label}已收尾（{stopped_reason}）"})

    return AgentOutcome(
        agent_name=spec.name,
        final_text=final_summary,
        observations=local_observations,
        proposals=ctx.proposals[start_proposal_idx:],
        stopped_reason=stopped_reason,
        model_slot=used_slot,
    )
