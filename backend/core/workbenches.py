"""
OmniWork 声明式多工作台注册中心（Backend Registry）：
- 统一维护已上线工作台（general 默认通用工作台 / hiring 智筛·简历筛选工作台）的元数据、准入角色、可用子智能体域与写操作白名单；
- 同步提供规划中只读预览卡片，支撑前端「+ 更多工作台」目录展示；
- 所有跨台鉴权、工具裁剪与个人偏好校验均以本模块为唯一事实源。
"""

from dataclasses import dataclass
from typing import Literal

from core.exceptions import HireJudgeError
from core.security import RequestContext, SystemRole

WorkbenchId = Literal["general", "hiring", "grj"]
WorkspaceScopeId = Literal["global", "general", "hiring", "grj"]

VALID_WORKBENCH_IDS: frozenset[str] = frozenset({"general", "hiring", "grj"})
VALID_WORKSPACE_SCOPES: frozenset[str] = frozenset({"global", "general", "hiring", "grj"})

# 普通通用工作台允许执行的通用写操作（绝不含岗位/候选人/邮件/Offer 等招聘域动作）
GENERAL_ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {
        "ingest_kb_doc",
        "memory_write",
        "lark_cli_exec",
        "dingtalk_cli_exec",
        "wecom_cli_exec",
    }
)

# 高瑞杰的工作台专属允许执行的个人写操作（严格隔离招聘域，零污染通用办公台）
PERSONAL_ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {
        "personal_todo_create",
        "personal_todo_complete",
        "personal_habit_save",
        "personal_rule_toggle",
        "lark_cli_exec",
        "dingtalk_cli_exec",
        "wecom_cli_exec",
    }
)


@dataclass(frozen=True)
class WorkbenchSpec:
    id: WorkbenchId
    name: str
    short_name: str
    subtitle: str
    description: str
    icon: str
    is_default: bool
    removable: bool
    allowed_roles: frozenset[SystemRole]
    allowed_agent_domains: frozenset[str]
    allowed_actions: frozenset[str] | None  # None 表示不额外限制（按角色与闸门裁决全量动作）
    badge: str = ""
    public_entry: bool = False  # True 表示全员在切换器与目录均可见入口，非授权账号点击弹出专属验证切号


@dataclass(frozen=True)
class UpcomingWorkbenchPreview:
    id: str
    name: str
    description: str
    category: str
    icon: str


WORKBENCH_CATALOG: dict[WorkbenchId, WorkbenchSpec] = {
    "general": WorkbenchSpec(
        id="general",
        name="智能工作",
        short_name="智能工作",
        subtitle="OmniWork",
        description="日常通用 AI 办公工作台：自由问答、文档与表格分析、企业知识库检索、联网调研、飞书/钉钉/企业微信协同。",
        icon="sparkles",
        is_default=True,
        removable=False,
        allowed_roles=frozenset({"admin", "hr", "interviewer", "approver", "member"}),
        allowed_agent_domains=frozenset({"data", "research"}),
        allowed_actions=GENERAL_ALLOWED_ACTIONS,
        badge="默认",
        public_entry=False,
    ),
    "hiring": WorkbenchSpec(
        id="hiring",
        name="智筛 · 简历筛选工作台",
        short_name="简历筛选工作台",
        subtitle="HireJudge",
        description="智能简历解析脱敏、四维岗位匹配打分、原文证据核验、招聘看板、人才库复捞与 Offer 审批。",
        icon="briefcase",
        is_default=False,
        removable=True,
        allowed_roles=frozenset({"admin", "hr", "interviewer", "approver"}),
        allowed_agent_domains=frozenset(
            {"job", "resume", "matching", "summary", "outreach", "data", "research"}
        ),
        allowed_actions=None,
        badge="招聘",
        public_entry=False,
    ),
    "grj": WorkbenchSpec(
        id="grj",
        name="高瑞杰的工作台",
        short_name="高瑞杰的工作台",
        subtitle="个人成长与行动空间",
        description="AI 举一反三学习工坊（Markdown/PDF）、极简心流待办与短长期目标规划、个性化 .md 与 Dot 习惯规则定制中心。",
        icon="compass",
        is_default=False,
        removable=True,
        allowed_roles=frozenset({"admin"}),
        allowed_agent_domains=frozenset({"personal", "data", "research"}),
        allowed_actions=PERSONAL_ALLOWED_ACTIONS,
        badge="专属",
        public_entry=True,
    ),
}

WORKBENCH_ORDER: tuple[WorkbenchId, ...] = ("general", "hiring", "grj")

UPCOMING_WORKBENCHES: tuple[UpcomingWorkbenchPreview, ...] = (
    UpcomingWorkbenchPreview(
        id="doc_review",
        name="文档审校工作台",
        description="公文方案润色、多版本差异核对与结构化排版输出。",
        category="办公写作",
        icon="file-check",
    ),
    UpcomingWorkbenchPreview(
        id="edu_prep",
        name="教学教研工作台",
        description="课程教案编排、学情数据洞察与题库分层出题辅助。",
        category="教研教学",
        icon="graduation-cap",
    ),
    UpcomingWorkbenchPreview(
        id="legal_compliance",
        name="法务合规工作台",
        description="合同关键条款审查、风险点标红与企业制度合规问答。",
        category="合规法务",
        icon="scale",
    ),
)


def normalize_workbench_id(raw: str | None, *, default: WorkbenchId = "hiring") -> WorkbenchId:
    val = (raw or "").strip().lower()
    if val in VALID_WORKBENCH_IDS:
        return val  # type: ignore[return-value]
    return default


def normalize_workspace_scope(raw: str | None, *, default: WorkspaceScopeId = "global") -> WorkspaceScopeId:
    val = (raw or "").strip().lower()
    if val in VALID_WORKSPACE_SCOPES:
        return val  # type: ignore[return-value]
    return default


def get_accessible_workbenches(system_role: SystemRole | None) -> list[WorkbenchSpec]:
    if not system_role:
        return [WORKBENCH_CATALOG["general"]]
    return [
        WORKBENCH_CATALOG[wid]
        for wid in WORKBENCH_ORDER
        if system_role in WORKBENCH_CATALOG[wid].allowed_roles
    ]


def can_role_access_workbench(system_role: SystemRole | None, workbench_id: str) -> bool:
    if workbench_id not in WORKBENCH_CATALOG or not system_role:
        return False
    return system_role in WORKBENCH_CATALOG[workbench_id].allowed_roles  # type: ignore[index]


def assert_workbench_accessible(ctx: RequestContext, workbench_id: str) -> WorkbenchSpec:
    if workbench_id not in WORKBENCH_CATALOG:
        raise HireJudgeError(404, f"工作台「{workbench_id}」不存在", "WORKBENCH_NOT_FOUND")
    spec = WORKBENCH_CATALOG[workbench_id]  # type: ignore[index]
    if not ctx.system_role or ctx.system_role not in spec.allowed_roles:
        raise HireJudgeError(
            status_code=403,
            detail=f"当前账号未开通「{spec.name}」访问权限，请联系系统管理员配置",
            code="FORBIDDEN_WORKBENCH_ACCESS",
        )
    return spec


def default_workbench_for_role(system_role: SystemRole | None) -> WorkbenchId:
    """首次登录智能分流：普通成员与系统管理员先落「智能工作」，招聘专职角色直达「简历筛选工作台」。"""
    if system_role in ("hr", "interviewer", "approver"):
        return "hiring"
    return "general"


def default_pinned_for_role(system_role: SystemRole | None) -> list[WorkbenchId]:
    """首次登录默认钉选列表：管理员默认挂载通用/招聘/高瑞杰工作台；招聘角色挂载通用+招聘；普通成员仅挂默认台。"""
    if system_role == "admin":
        return ["general", "hiring", "grj"]
    if system_role in ("hr", "interviewer", "approver"):
        return ["general", "hiring"]
    return ["general"]


def sanitize_pinned_list(
    raw_ids: list[str] | None,
    system_role: SystemRole | None,
) -> list[WorkbenchId]:
    """规范化个人钉选列表：强制 general 首位且不可移除，剔除无权限或未知 ID。"""
    allowed = {spec.id for spec in get_accessible_workbenches(system_role)}
    result: list[WorkbenchId] = ["general"]
    for item in raw_ids or []:
        wid = str(item or "").strip().lower()
        if wid in allowed and wid not in result:
            result.append(wid)  # type: ignore[arg-type]
    return result
