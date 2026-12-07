"""
统一工具注册中心（ToolRegistry）与能力隔离启动断言（R2 / R5）：
1. 每个工具强绑定 Pydantic 参数模型、风险等级、允许角色、所属智能体域及污染属性；
2. 注册与启动时强制断言：任何包含 reads_untrusted=True 工具的子智能体域严禁持有写操作工具；
3. 运行时按 (role_mode, taint_flags) 动态裁剪可见工具集（如加载候选人数据后自动移除外网工具）。
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
import json
from typing import Any

from pydantic import BaseModel

from agents.runtime.context import ActionProposal, RunContext


class Risk(StrEnum):
    READ = "read"
    COMPUTE = "compute"
    WRITE_INTERNAL = "write_internal"
    WRITE_EXTERNAL = "write_external"
    PRIVILEGED = "privileged"


WRITE_RISKS: frozenset[Risk] = frozenset(
    {Risk.WRITE_INTERNAL, Risk.WRITE_EXTERNAL, Risk.PRIVILEGED}
)
ALL_ROLES: frozenset[str] = frozenset({"interviewer_blind", "hr_admin"})
ADMIN_ONLY: frozenset[str] = frozenset({"hr_admin"})


@dataclass
class ToolResult:
    """强类型工具执行结果（含错误与自纠提示，绝不静默吞异常）。"""

    ok: bool
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    evidences: list[dict[str, Any]] = field(default_factory=list)
    proposals: list[ActionProposal] = field(default_factory=list)
    error: str | None = None
    hint: str | None = None
    detected_injection: bool = False

    def to_llm_payload(self, max_chars: int = 3200) -> str:
        payload: dict[str, Any] = {
            "ok": self.ok,
            "summary": self.summary,
        }
        if self.ok:
            payload["data"] = self.data
            if self.proposals:
                payload["proposals"] = [p.to_dict() for p in self.proposals]
        else:
            payload["error"] = self.error or self.summary
            if self.hint:
                payload["hint"] = self.hint

        raw = json.dumps(payload, ensure_ascii=False, default=str)
        if len(raw) > max_chars:
            raw = raw[:max_chars] + "...(truncated)"
        return raw


ToolHandler = Callable[[BaseModel, RunContext], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    risk: Risk
    roles: frozenset[str]
    domain: str
    handler: ToolHandler
    reads_untrusted: bool = False
    touches_external_network: bool = False
    taints: frozenset[str] = frozenset()


REGISTRY: dict[str, ToolSpec] = {}


def assert_domain_capability_isolation(registry: dict[str, ToolSpec] | None = None) -> None:
    """
    核心安全不变量断言（R2）：
    除顶层 supervisor 外，任何持有 reads_untrusted=True 工具的子智能体域，严禁同时注册任何写权限工具。
    """
    target = registry if registry is not None else REGISTRY
    by_domain: dict[str, list[ToolSpec]] = {}
    for spec in target.values():
        by_domain.setdefault(spec.domain, []).append(spec)

    for domain, specs in by_domain.items():
        if domain == "supervisor":
            continue
        untrusted_readers = [s.name for s in specs if s.reads_untrusted]
        writers = [s.name for s in specs if s.risk in WRITE_RISKS]
        if untrusted_readers and writers:
            raise ValueError(
                f"能力隔离断言失败：子智能体域 '{domain}' 同时包含读取不可信内容的工具 {untrusted_readers} "
                f"与写操作工具 {writers}，违反 R2 安全隔离原则！"
            )


def register_tool(
    *,
    name: str,
    description: str,
    args_model: type[BaseModel],
    risk: Risk = Risk.READ,
    roles: frozenset[str] = ALL_ROLES,
    domain: str,
    reads_untrusted: bool = False,
    touches_external_network: bool = False,
    taints: frozenset[str] = frozenset(),
) -> Callable[[ToolHandler], ToolHandler]:
    """装饰器：注册受控工具并在注册期立即执行能力隔离校验。"""

    def _decorator(fn: ToolHandler) -> ToolHandler:
        spec = ToolSpec(
            name=name,
            description=description,
            args_model=args_model,
            risk=risk,
            roles=roles,
            domain=domain,
            handler=fn,
            reads_untrusted=reads_untrusted,
            touches_external_network=touches_external_network,
            taints=taints,
        )
        candidate_map = dict(REGISTRY)
        candidate_map[name] = spec
        assert_domain_capability_isolation(candidate_map)
        REGISTRY[name] = spec
        return fn

    return _decorator


def get_allowed_domain_tools(domain: str, ctx: RunContext) -> list[ToolSpec]:
    """
    按当前角色与污染状态动态计算某智能体域允许暴露给 LLM 的工具列表：
    1. 盲筛角色物理剥离 ADMIN_ONLY 及所有写工具；
    2. 一旦 ctx.taint.candidate_data 为 True，立即物理移除所有 touches_external_network 工具（防 R5 外带）。
    """
    allowed: list[ToolSpec] = []
    for spec in REGISTRY.values():
        if spec.domain != domain:
            continue
        if ctx.role_mode not in spec.roles:
            continue
        if ctx.role_mode != "hr_admin" and spec.risk in WRITE_RISKS:
            continue
        if ctx.taint.candidate_data and spec.touches_external_network:
            continue
        allowed.append(spec)
    return allowed


def _inline_json_schema(node: Any, defs: dict[str, Any], depth: int = 0) -> Any:
    """递归内联 Pydantic v2 生成的 $defs/$ref 并扁平化可空 anyOf，确保所有 OpenAI/百炼模型槽位 100% 接受。"""
    if depth > 12:
        return node
    if isinstance(node, list):
        return [_inline_json_schema(item, defs, depth + 1) for item in node]
    if not isinstance(node, dict):
        return node

    if "$ref" in node and isinstance(node["$ref"], str):
        ref_key = node["$ref"].rsplit("/", 1)[-1]
        target = defs.get(ref_key)
        if isinstance(target, dict):
            merged = dict(target)
            for k, v in node.items():
                if k != "$ref":
                    merged[k] = v
            return _inline_json_schema(merged, defs, depth + 1)

    if "anyOf" in node and isinstance(node["anyOf"], list):
        non_null = [
            branch
            for branch in node["anyOf"]
            if not (isinstance(branch, dict) and branch.get("type") == "null")
        ]
        if len(non_null) == 1 and isinstance(non_null[0], dict):
            merged = dict(non_null[0])
            for k, v in node.items():
                if k not in ("anyOf", "title"):
                    if k == "default" and v is None:
                        continue
                    merged[k] = v
            return _inline_json_schema(merged, defs, depth + 1)

    cleaned: dict[str, Any] = {}
    for k, v in node.items():
        if k in ("title", "$defs"):
            continue
        cleaned[k] = _inline_json_schema(v, defs, depth + 1)
    return cleaned


def openai_tool_schema(spec: ToolSpec) -> dict[str, Any]:
    """生成标准 OpenAI Function Calling JSON Schema（递归内联 $defs/$ref 并剥离 title 等冗余元字段）。"""
    raw_schema = spec.args_model.model_json_schema()
    defs = raw_schema.get("$defs") or {}
    props = {
        k: _inline_json_schema(v, defs)
        for k, v in (raw_schema.get("properties") or {}).items()
    }
    parameters: dict[str, Any] = {
        "type": "object",
        "properties": props,
    }
    if raw_schema.get("required"):
        parameters["required"] = raw_schema["required"]
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": parameters,
        },
    }
