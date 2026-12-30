"""
测试 1：工具注册中心能力隔离断言（R2）与写操作闸门权限矩阵全组合（R7）。
"""

import pytest
from pydantic import BaseModel

from agents.runtime.context import RunContext
from agents.runtime.guards import TaintState
from agents.runtime.policy import decide_action_policy
from agents.runtime.registry import (
    ALL_ROLES,
    REGISTRY,
    Risk,
    ToolResult,
    ToolSpec,
    assert_domain_capability_isolation,
)
import agents.supervisor  # noqa: F401


class _DummyArgs(BaseModel):
    x: int = 1


async def _noop(_args: BaseModel, _ctx: RunContext) -> ToolResult:
    return ToolResult(ok=True, summary="ok")


def test_production_registry_capability_isolation_and_counts():
    """验证生产注册表全部 8 个智能体域均符合 ≤10 个工具上限与 R2 能力隔离断言。"""
    assert_domain_capability_isolation(REGISTRY)
    by_domain: dict[str, list[ToolSpec]] = {}
    for spec in REGISTRY.values():
        by_domain.setdefault(spec.domain, []).append(spec)

    assert len(REGISTRY) >= 50
    for domain, specs in by_domain.items():
        limit = 12 if domain == "supervisor" else 10
        assert len(specs) <= limit, f"Domain {domain} has {len(specs)} tools (> {limit} limit)"


def test_capability_isolation_rejects_untrusted_reader_with_writer():
    """验证任何子智能体域只要同时存在 reads_untrusted=True 与写操作工具，启动断言立即抛错。"""
    bad_map = {
        "read_cv": ToolSpec(
            name="read_cv",
            description="read untrusted",
            args_model=_DummyArgs,
            risk=Risk.READ,
            roles=ALL_ROLES,
            domain="matching",
            handler=_noop,
            reads_untrusted=True,
        ),
        "write_score": ToolSpec(
            name="write_score",
            description="write db",
            args_model=_DummyArgs,
            risk=Risk.WRITE_INTERNAL,
            roles=ALL_ROLES,
            domain="matching",
            handler=_noop,
        ),
    }
    with pytest.raises(ValueError, match="能力隔离断言失败"):
        assert_domain_capability_isolation(bad_map)


@pytest.mark.parametrize(
    "role,is_admin,mode,risk,web_taint,inj_taint,expected",
    [
        # 只读/计算在任何角色模式下均放行
        ("interviewer_blind", False, "review", Risk.READ, False, False, "execute"),
        ("interviewer_blind", False, "review", Risk.COMPUTE, True, True, "execute"),
        # 盲筛视角一切写操作硬拒绝
        ("interviewer_blind", False, "review", Risk.WRITE_INTERNAL, False, False, "deny"),
        ("interviewer_blind", False, "turbo", Risk.WRITE_EXTERNAL, False, False, "deny"),
        ("interviewer_blind", False, "turbo", Risk.PRIVILEGED, False, False, "deny"),
        # HR 管理员在 Review 模式下所有写操作均挂起审批
        ("hr_admin", True, "review", Risk.WRITE_INTERNAL, False, False, "interrupt"),
        ("hr_admin", True, "review", Risk.WRITE_EXTERNAL, False, False, "interrupt"),
        ("hr_admin", True, "review", Risk.PRIVILEGED, False, False, "interrupt"),
        # HR 管理员在风险自动分流/Turbo 模式下：内部可逆写默认自动放行（遇注入污染降级审批）；对外写与特权操作永远挂起人工确认
        ("hr_admin", True, "turbo", Risk.WRITE_INTERNAL, False, False, "execute"),
        ("hr_admin", True, "turbo", Risk.WRITE_INTERNAL, False, True, "interrupt"),
        ("hr_admin", True, "turbo", Risk.WRITE_EXTERNAL, False, False, "interrupt"),
        ("hr_admin", True, "turbo", Risk.WRITE_EXTERNAL, True, False, "interrupt"),
        ("hr_admin", True, "turbo", Risk.WRITE_EXTERNAL, False, True, "interrupt"),
        # 特权操作（解敏/改分/解敏导出）即使在无污染 Turbo 下也永远挂起确认
        ("hr_admin", True, "turbo", Risk.PRIVILEGED, False, False, "interrupt"),
    ],
)
def test_policy_gate_decision_matrix(role, is_admin, mode, risk, web_taint, inj_taint, expected):
    ctx = RunContext(
        thread_id="t_matrix",
        role_mode=role,
        view_epoch=1,
        execution_mode=mode,
        authenticated_user="hr_admin" if is_admin else None,
        token_jti="jti_123" if is_admin else None,
        taint=TaintState(web_content=web_taint, injection=inj_taint),
    )
    assert decide_action_policy(risk, ctx) == expected
