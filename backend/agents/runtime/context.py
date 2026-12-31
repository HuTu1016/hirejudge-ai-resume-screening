"""
智能体单次运行上下文（RunContext）、Token 预算器与结构化观测类型。
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from agents.runtime.guards import TaintState

RoleMode = Literal["interviewer_blind", "hr_admin"]
ExecutionMode = Literal["review", "turbo"]
WorkspaceId = Literal["general", "hiring", "grj"]
TraceStage = Literal[
    "thinking",
    "planning",
    "orchestration",
    "sub_agent",
    "tool_call",
    "reflection",
    "synthesis",
]
EventEmitter = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class TokenBudget:
    """单次多智能体运行的输入+输出 Token 预算与调用轮数统计。"""

    max_tokens: int = 80000
    used_tokens: int = 0
    llm_calls: int = 0

    def record(self, prompt_tokens: int, completion_tokens: int) -> None:
        self.used_tokens += max(0, int(prompt_tokens)) + max(0, int(completion_tokens))
        self.llm_calls += 1

    @property
    def exceeded(self) -> bool:
        return self.used_tokens >= self.max_tokens


@dataclass
class StepRecord:
    """单步阶段/工具/子智能体调用轨迹记录（落库 agent_runs.steps 并推送前端）。"""

    agent: str
    tool: str
    args_preview: str
    ok: bool
    summary: str
    latency_ms: float
    stage: TraceStage = "tool_call"
    kind: Literal["stage", "agent", "tool"] = "tool"
    detail: str | None = None
    plan_items: list[dict[str, str]] | None = None
    parent_agent: str | None = None
    span_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "kind": self.kind,
            "stage": self.stage,
            "agent": self.agent,
            "tool": self.tool,
            "argsPreview": self.args_preview,
            "ok": self.ok,
            "summary": self.summary,
            "latencyMs": self.latency_ms,
        }
        if self.detail:
            payload["detail"] = self.detail
        if self.plan_items:
            payload["planItems"] = self.plan_items
        if self.parent_agent:
            payload["parentAgent"] = self.parent_agent
        if self.span_id:
            payload["spanId"] = self.span_id
        return payload


@dataclass
class ActionProposal:
    """子智能体向总控提交的结构化写操作建议（子智能体本身不直接写库）。"""

    action_name: str
    args: dict[str, Any]
    summary: str
    preview: dict[str, Any] = field(default_factory=dict)
    editable_fields: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "actionName": self.action_name,
            "args": self.args,
            "summary": self.summary,
            "preview": self.preview,
            "editableFields": self.editable_fields,
        }


@dataclass
class AgentOutcome:
    """单个智能体循环结束后的标准化返回结果。"""

    agent_name: str
    final_text: str
    observations: list[dict[str, Any]] = field(default_factory=list)
    proposals: list[ActionProposal] = field(default_factory=list)
    stopped_reason: Literal["completed", "max_steps", "budget_exceeded", "degraded"] = "completed"
    model_slot: str | None = None


@dataclass
class RunContext:
    """贯穿总控与子智能体的强鉴权运行上下文。"""

    thread_id: str
    role_mode: RoleMode
    view_epoch: int
    workspace_id: WorkspaceId = "hiring"
    system_role: str | None = None
    execution_mode: ExecutionMode = "review"
    authenticated_user: str | None = None
    operator_user_id: str | None = None
    token_jti: str | None = None
    bearer_token: str | None = None
    run_id: UUID | None = None

    active_job_id: str | None = None
    active_candidate_id: str | None = None
    selected_candidate_ids: list[str] = field(default_factory=list)
    file_ids: list[str] = field(default_factory=list)
    kb_document_ids: list[str] = field(default_factory=list)

    taint: TaintState = field(default_factory=TaintState)
    budget: TokenBudget = field(default_factory=TokenBudget)
    steps: list[StepRecord] = field(default_factory=list)
    evidence_map: dict[str, dict[str, Any]] = field(default_factory=dict)
    proposals: list[ActionProposal] = field(default_factory=list)
    executed_actions: list[dict[str, Any]] = field(default_factory=list)
    plan_items: list[dict[str, str]] = field(default_factory=list)

    delegation_counts: dict[str, int] = field(default_factory=dict)
    total_delegations: int = 0
    last_model_slot: str | None = None

    @property
    def is_admin(self) -> bool:
        return (
            self.role_mode == "hr_admin"
            and self.authenticated_user is not None
            and bool(self.token_jti)
        )

    def register_evidences(self, items: list[dict[str, Any]]) -> list[str]:
        """将工具提取的脱敏原文证据合入全局 evidence_map 并分配唯一 [E#] 标签。"""
        assigned_tags: list[str] = []
        for ev in items:
            quote = str(ev.get("quote") or "").strip()
            if not quote:
                continue
            existing_tag = next(
                (
                    tag
                    for tag, cur in self.evidence_map.items()
                    if cur.get("quote") == quote and cur.get("candidateCode") == ev.get("candidateCode")
                ),
                None,
            )
            if existing_tag:
                assigned_tags.append(existing_tag)
                continue
            next_idx = len(self.evidence_map) + 1
            tag = f"E{next_idx}"
            entry = dict(ev)
            entry["tag"] = tag
            entry.setdefault("index", int(ev.get("index") or next_idx))
            self.evidence_map[tag] = entry
            assigned_tags.append(tag)
        return assigned_tags
