"""
测试 2：通用多轮智能体循环（run_agent_loop）：
覆盖参数校验错误回传后自纠、重复调用指纹熔断、步数与 Token 预算熔断、以及 JSON 模拟工具调用协议解析。
"""

import pytest
from pydantic import BaseModel, Field

from agents.llm_client import (
    AssistantTurn,
    ToolCallItem,
    _parse_json_tool_simulation,
    set_mock_tool_llm_handler,
)
from agents.runtime.context import RunContext, TokenBudget
from agents.runtime.loop import AgentSpec, run_agent_loop
from agents.runtime.registry import ALL_ROLES, REGISTRY, Risk, ToolResult, register_tool


class _CalcTaxArgs(BaseModel):
    monthly_salary: int = Field(..., ge=1000, description="月薪整数")


@register_tool(
    name="_test_calc_tax",
    description="测试专用算税工具",
    args_model=_CalcTaxArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="_unit_test_domain",
)
async def _tool_test_calc_tax(args: _CalcTaxArgs, _ctx: RunContext) -> ToolResult:
    return ToolResult(ok=True, summary=f"税额={int(args.monthly_salary * 0.1)}", data={"tax": int(args.monthly_salary * 0.1)})


@pytest.fixture(autouse=True)
def _reset_mock_llm():
    set_mock_tool_llm_handler(None)
    yield
    set_mock_tool_llm_handler(None)


@pytest.mark.asyncio
async def test_agent_loop_self_correction_on_validation_error():
    """第1轮故意传非法参数 (<1000)，收到校验错误 ToolMessage 后第2轮自纠为 20000，第3轮输出最终结论。"""
    turns = [
        AssistantTurn(tool_calls=[ToolCallItem(id="c1", name="_test_calc_tax", arguments={"monthly_salary": 50})]),
        AssistantTurn(tool_calls=[ToolCallItem(id="c2", name="_test_calc_tax", arguments={"monthly_salary": 20000})]),
        AssistantTurn(content="已完成自纠计算：税额为 2000 元。"),
    ]
    observed_tool_msgs: list[str] = []

    def _fake_llm(messages, _tools):
        for m in messages:
            if m.get("role") == "tool":
                observed_tool_msgs.append(m["content"])
        return turns.pop(0)

    set_mock_tool_llm_handler(_fake_llm)
    spec = AgentSpec(
        name="TestSelfHealAgent",
        label="自纠测试智能体",
        domain="_unit_test_domain",
        build_system_prompt=lambda _c: "测试系统提示",
    )
    ctx = RunContext(thread_id="t_heal", role_mode="interviewer_blind", view_epoch=1)
    out = await run_agent_loop(spec, "帮我算月薪2万的税", ctx)

    assert out.stopped_reason == "completed"
    assert "2000" in out.final_text
    assert any("参数校验未通过" in msg or "greater_than_equal" in msg for msg in observed_tool_msgs)
    assert len(ctx.steps) == 2
    assert ctx.steps[0].ok is False
    assert ctx.steps[1].ok is True


@pytest.mark.asyncio
async def test_agent_loop_duplicate_call_circuit_breaker_and_max_steps():
    """连续传入完全相同的工具与参数时触发重复调用熔断，且在达到 max_steps 时安全强制收尾。"""
    call_idx = 0

    def _looping_llm(messages, tools):
        nonlocal call_idx
        call_idx += 1
        if not tools:
            return AssistantTurn(content="达到上限强制收尾完成。")
        return AssistantTurn(
            tool_calls=[ToolCallItem(id=f"dup_{call_idx}", name="_test_calc_tax", arguments={"monthly_salary": 15000})]
        )

    set_mock_tool_llm_handler(_looping_llm)
    spec = AgentSpec(
        name="TestLoopGuardAgent",
        label="防死循环测试",
        domain="_unit_test_domain",
        build_system_prompt=lambda _c: "测试",
        max_steps=3,
    )
    ctx = RunContext(thread_id="t_dup", role_mode="interviewer_blind", view_epoch=1)
    out = await run_agent_loop(spec, "测试死循环保护", ctx)

    assert out.stopped_reason == "max_steps"
    assert "强制收尾" in out.final_text
    # 尽管循环了 3 轮，真实工具 handler 只被执行了第 1 次，后 2 次均被指纹熔断器直接拦截！
    assert len(ctx.steps) == 1


@pytest.mark.asyncio
async def test_agent_loop_token_budget_ceiling():
    """Token 预算耗尽时立即停止继续调用工具并进入收尾。"""
    set_mock_tool_llm_handler(lambda _m, _t: AssistantTurn(content="预算收尾结论"))
    spec = AgentSpec(
        name="TestBudgetAgent",
        label="预算熔断测试",
        domain="_unit_test_domain",
        build_system_prompt=lambda _c: "测试",
    )
    ctx = RunContext(
        thread_id="t_budget",
        role_mode="interviewer_blind",
        view_epoch=1,
        budget=TokenBudget(max_tokens=100, used_tokens=150),
    )
    out = await run_agent_loop(spec, "超预算请求", ctx)
    assert out.stopped_reason == "budget_exceeded"
    assert "预算收尾结论" in out.final_text


def test_json_tool_simulation_parser():
    """验证不支持原生 tools 的槽位使用的 JSON 模拟协议解析器。"""
    raw_call = '```json\n{"thought": "先查税", "tool_calls": [{"name": "_test_calc_tax", "arguments": {"monthly_salary": 18000}}]}\n```'
    t1 = _parse_json_tool_simulation(raw_call)
    assert t1 is not None and len(t1.tool_calls) == 1
    assert t1.tool_calls[0].name == "_test_calc_tax"
    assert t1.tool_calls[0].arguments == {"monthly_salary": 18000}

    raw_final = '{"final": "计算完毕，结果无误。"}'
    t2 = _parse_json_tool_simulation(raw_final)
    assert t2 is not None and not t2.tool_calls
    assert t2.content == "计算完毕，结果无误。"
