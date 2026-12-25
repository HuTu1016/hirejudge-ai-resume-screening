from typing import Literal
from pydantic import Field, model_validator
from schemas.common import CamelModel

RecommendationTier = Literal["强烈推荐", "建议复核", "不予推荐"]
StatusBadgeKind = Literal[
    "calibrated",
    "model_divergence",
    "rule_changed",
    "prompt_injection",
    "knockout_failed",
]
BatchMicroStage = Literal[
    "uploading",
    "ocr_parsing",
    "pii_masking",
    "scoring",
    "completed",
    "person_conflict",
    "prompt_injection_locked",
    "timeout_failed",
]
PipelineStage = Literal[
    "screened",
    "interview_invited",
    "interview_passed",
    "interview_rejected",
    "offer_approval",
    "offer_ready",
    "offer_sent",
]
InterviewQuestionDimension = Literal[
    "core_skill",
    "project_deep_dive",
    "architecture_boundary",
    "quantified_impact",
    "gap_and_risk",
]


class ErrorResponse(CamelModel):
    """统一业务异常响应信封：所有可预期错误均返回该结构。"""

    detail: str = Field(
        ...,
        description="面向研发与前端展示的中文错误原因说明",
        examples=["请先登录 HR 管理员账号（缺少有效 Bearer JWT 认证令牌）"],
    )
    code: str = Field(
        ...,
        description="机器可识别的大写业务错误码（详见左侧《错误码手册》）",
        examples=["AUTH_REQUIRED"],
    )


class PostgresHealthStatus(CamelModel):
    """PostgreSQL 16 + pgvector 数据库健康探针状态。"""

    connected: bool = Field(..., description="PostgreSQL 连接池是否正常联通", examples=[True])
    pgvector: bool = Field(..., description="数据库是否已启用 pgvector 向量扩展", examples=[True])
    tables: int | None = Field(default=None, description="public 模式下已初始化的数据表总数（正常应为 11）", examples=[11])
    error: str | None = Field(default=None, description="连接异常时的错误摘要（正常连接时为 null）", examples=[None])


class RedisHealthStatus(CamelModel):
    """Redis 7 热缓存与队列健康状态。"""

    connected: bool = Field(..., description="Redis 节点是否可正常 PING 响应", examples=[True])
    mode: Literal["redis_write_through", "postgres_fallback"] = Field(
        ...,
        description="当前缓存运行模式：`redis_write_through`（Redis 正常启用）或 `postgres_fallback`（Redis 离线自动降级直查 PG）",
        examples=["redis_write_through"],
    )


class AuthHealthStatus(CamelModel):
    """认证安全模式摘要。"""

    mode: str = Field(..., description="当前生效的管理员认证协议标识", examples=["jwt_hs256_bearer"])
    header_spoofing_blocked: bool = Field(
        ...,
        description="是否已强制阻断伪造 X-Role-Mode 请求头越权",
        examples=[True],
    )


class QueueHealthStatus(CamelModel):
    """批处理持久化任务队列运行状态。"""

    engine: Literal["redis_persistent_worker", "local_worker_fallback"] = Field(
        ...,
        description="队列调度引擎：`redis_persistent_worker`（Redis + PG 双持久化）或 `local_worker_fallback`（本地回退队列）",
        examples=["redis_persistent_worker"],
    )
    workers_alive: int = Field(..., ge=0, description="当前存活的异步批处理 Worker 协程数量", examples=[3])
    pending_depth: int = Field(..., ge=0, description="当前待消费的排队批次深度", examples=[0])
    recovered_on_startup: int = Field(..., ge=0, description="本次服务启动时从 PostgreSQL 自动断点恢复的中断批次数", examples=[0])


class EmbeddingHealthStatus(CamelModel):
    """本地 ONNX 512 维中文语义向量引擎状态。"""

    model: str = Field(..., description="配置的语义向量模型名称", examples=["BAAI/bge-small-zh-v1.5"])
    dimensions: int = Field(..., description="输出语义向量维度（与 pgvector VECTOR(512) 严格对齐）", examples=[512])
    engine: Literal["fastembed_onnx", "fastembed_onnx_ready", "hash_fallback", "hash_low_memory_mode"] = Field(
        ...,
        description="当前推理引擎：`fastembed_onnx`（已加载）、`fastembed_onnx_ready`（就绪待懒加载）、`hash_fallback`（哈希兜底降级）、`hash_low_memory_mode`（云端低内存哈希模式）",
        examples=["fastembed_onnx_ready"],
    )
    vector_degraded: bool = Field(
        ...,
        description="是否处于特征哈希降级态（`false` 表示正常使用真实语义向量）",
        examples=[False],
    )


class LlmHealthStatus(CamelModel):
    """跨平台多模型热备轮换池实时健康与额度状态。"""

    configured: bool = Field(..., description="是否已配置至少一个有效云端大模型 API Key", examples=[True])
    mode: Literal["live_multi_provider_llm", "deterministic_fallback"] = Field(
        ...,
        description="大模型运行模式：`live_multi_provider_llm`（真云端模型）或 `deterministic_fallback`（离线确定性兜底）",
        examples=["live_multi_provider_llm"],
    )
    primary_model: str = Field(..., description="当前主路由模型槽位或默认主模型名", examples=["teleai/Xing4.1-Preview"])
    jury_models: list[str] = Field(
        default_factory=list,
        description="跨厂商三模型仲裁候选模型列表",
        examples=[["Xing4.1-Preview", "qwen3.8-omni-flash", "kimi-k3.1-pro", "qwen4-max"]],
    )
    free_model_pool: list[str] = Field(
        default_factory=list,
        description="已配置有效密钥的全部免费模型有序热备槽位（格式 `provider/model`）",
        examples=[["teleai/Xing4.1-Preview", "dashscope/qwen3.8-omni-flash"]],
    )
    available_free_models: list[str] = Field(
        default_factory=list,
        description="当前未被熔断、可直接调度的可用免费模型槽位列表",
        examples=[["teleai/Xing4.1-Preview"]],
    )
    exhausted_free_models: list[str] = Field(
        default_factory=list,
        description="当前因免费额度用尽而被熔断跳过的模型槽位列表",
        examples=[[]],
    )
    active_model: str | None = Field(
        default=None,
        description="当前处于激活状态的优先模型槽位（全部耗尽或未配置时为 null）",
        examples=["teleai/Xing4.1-Preview"],
    )
    all_free_quota_exhausted: bool = Field(
        ...,
        description="是否所有跨平台免费模型均已耗尽额度（为 `true` 时批处理上传将直接返回 HTTP 402）",
        examples=[False],
    )


class AgentCheckpointerHealth(CamelModel):
    """LangGraph 检查点持久化组件健康状态。"""

    backend: str = Field(..., description="当前生效的检查点后端（`postgres_psycopg` 或 `memory_fallback`）")
    persistent: bool = Field(..., description="是否具备跨进程重启持久化恢复能力")
    error: str | None = Field(default=None, description="降级或告警说明")


class AgentRuntimeHealthStatus(CamelModel):
    """多智能体运行时健康状态摘要。"""

    checkpointer: AgentCheckpointerHealth = Field(..., description="LangGraph 检查点后端状态")
    registered_tools: int = Field(..., ge=0, description="当前注册中心已通过能力隔离校验的工具总数")


class HealthCheckResponse(CamelModel):
    """全栈系统健康监控响应体。"""

    status: Literal["ok", "degraded"] = Field(
        ...,
        description="系统整体状态：PostgreSQL 联通时为 `ok`，否则为 `degraded`",
        examples=["ok"],
    )
    postgres: PostgresHealthStatus = Field(..., description="PostgreSQL 16 与 pgvector 连接状态")
    redis: RedisHealthStatus = Field(..., description="Redis 7 连接与降级状态")
    auth: AuthHealthStatus = Field(..., description="JWT 认证与防越权状态")
    queue: QueueHealthStatus = Field(..., description="批处理持久化队列与 Worker 状态")
    embedding: EmbeddingHealthStatus = Field(..., description="本地 512 维语义向量引擎状态")
    llm: LlmHealthStatus = Field(..., description="跨平台多厂商大模型轮换池与熔断状态")
    agent: AgentRuntimeHealthStatus | None = Field(default=None, description="通用多智能体运行时与检查点状态")


class ResetQuotaCacheResponse(CamelModel):
    """重置大模型额度熔断缓存响应体。"""

    status: str = Field(default="ok", description="操作执行结果标识", examples=["ok"])
    cleared_models: list[str] = Field(
        default_factory=list,
        description="本次从内存与 Redis 熔断表中清除的模型槽位列表",
        examples=[["teleai/Xing4.1-Preview"]],
    )
    available_free_models: list[str] = Field(
        default_factory=list,
        description="重置后当前可调度的有序免费模型槽位列表",
        examples=[["teleai/Xing4.1-Preview", "dashscope/qwen3.8-omni-flash"]],
    )


class AuthMeResponse(CamelModel):
    """当前请求 JWT 会话状态响应体（覆盖四类企业角色）。"""

    authenticated: bool = Field(..., description="当前请求是否通过有效 JWT 认证", examples=[True])
    role: Literal["interviewer_blind", "hr_admin"] = Field(
        ...,
        description="兼容视图模式：`hr_admin` 或 `interviewer_blind`",
        examples=["hr_admin"],
    )
    system_role: Literal["admin", "hr", "interviewer", "approver", "member"] | None = Field(
        default=None,
        description="真实企业 RBAC 角色：admin / hr / interviewer / approver / member",
    )
    user_id: str | None = Field(default=None, description="当前登录用户 UUID")
    username: str | None = Field(default=None, description="当前登录账号", examples=["hr_admin"])
    display_name: str | None = Field(default=None, description="用户姓名/展示名", examples=["系统管理员"])
    department: str | None = Field(default=None, description="所属部门", examples=["人力资源与管理中心"])
    blind_view: bool = Field(default=False, description="兼容字段（已移除人工盲筛，恒为 false）")
    exp: int | None = Field(default=None, description="JWT 过期时间戳（Unix 秒）", examples=[1796148000])


class UserItem(CamelModel):
    """系统账号信息（严禁返回密码哈希）。"""

    id: str
    username: str
    display_name: str
    department: str = ""
    role: Literal["admin", "hr", "interviewer", "approver", "member"]
    is_active: bool = True
    last_login_at: str | None = None
    created_at: str = ""


class CreateUserRequest(CamelModel):
    """新增企业账号请求体（仅系统管理员）。"""

    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=80)
    department: str = Field(default="综合业务部", max_length=80)
    role: Literal["admin", "hr", "interviewer", "approver", "member"] = "member"


class UpdateUserRequest(CamelModel):
    """编辑账号信息、角色或重置密码请求体（仅系统管理员）。"""

    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    department: str | None = Field(default=None, max_length=80)
    role: Literal["admin", "hr", "interviewer", "approver", "member"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


class JobMemberItem(CamelModel):
    """岗位协作可见成员（面试官 / 审批主管）。"""

    user_id: str
    username: str
    display_name: str
    department: str = ""
    role: Literal["admin", "hr", "interviewer", "approver", "member"]
    member_role: Literal["owner", "interviewer", "approver"] = "interviewer"


class UpdateJobMembersRequest(CamelModel):
    """更新岗位可见协作成员列表。"""

    user_ids: list[str] = Field(default_factory=list, description="被授权查看/参与该岗位的用户 UUID 列表")


class AdminLogoutResponse(CamelModel):
    """管理员退出登录并吊销 JWT 响应体。"""

    status: str = Field(default="ok", description="注销请求处理状态", examples=["ok"])
    revoked: bool = Field(
        ...,
        description="是否成功将有效 Token 写入吊销黑名单（若未传 Token 或 Token 本身已失效则为 `false`）",
        examples=[True],
    )


class DimensionWeights(CamelModel):
    """四维评估分数或四维权重明细（单位：分或百分比，取值 0~100）。"""

    skill: float = Field(ge=0, le=100, description="核心技能匹配度维度（0~100）", examples=[45])
    project: float = Field(ge=0, le=100, description="项目/业绩深度维度（0~100）", examples=[25])
    experience: float = Field(ge=0, le=100, description="工作年限与经历连贯性维度（0~100）", examples=[15])
    education: float = Field(ge=0, le=100, description="学历与专业背景维度（0~100）", examples=[15])


class JobWeightsInput(CamelModel):
    """岗位四维权重配置入参（硬约束：四项整数之和必须严格等于 100，且最多允许 1 项为 0）。"""

    skill: int = Field(ge=0, le=100, description="核心技能权重（整数百分比 0~100）", examples=[45])
    project: int = Field(ge=0, le=100, description="项目/业绩权重（整数百分比 0~100）", examples=[25])
    experience: int = Field(ge=0, le=100, description="工作经历权重（整数百分比 0~100）", examples=[15])
    education: int = Field(ge=0, le=100, description="学历背景权重（整数百分比 0~100）", examples=[15])

    @model_validator(mode="after")
    def validate_sum_and_zero_count(self) -> "JobWeightsInput":
        values = [self.skill, self.project, self.experience, self.education]
        if sum(values) != 100:
            raise ValueError(f"四维权重总和必须等于 100%，当前为 {sum(values)}%")
        if sum(1 for v in values if v == 0) > 1:
            raise ValueError("最多允许 1 个评估维度权重为 0%")
        return self


class JobProfile(CamelModel):
    """招聘岗位详情与评估规则档案。"""

    id: str = Field(..., description="岗位全局唯一 UUID", examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"])
    title: str = Field(..., description="岗位名称", examples=["高级 Python 后端与大模型智能体工程师"])
    status: str = Field(default="active", description="岗位生命周期状态（active / draft / archived）")
    department: str = Field(default="", description="所属部门名称", examples=["AI 平台研发部"])
    description: str = Field(default="", description="岗位职责与任职要求完整正文（JD）")
    capabilities: list[str] = Field(
        default_factory=list,
        description="岗位核心必备与加分能力标签列表",
        examples=[["Python", "FastAPI", "PostgreSQL", "LangGraph", "RAG", "Redis"]],
    )
    weights: DimensionWeights = Field(..., description="当前生效的四维评估权重配比（总和 100%）")
    hard_gates_summary: str = Field(
        default="",
        description="一票否决硬门槛规则摘要（未通过硬门槛的候选人总分强制封顶 <= 50 分）",
        examples=["本科及以上学历 · 具备 Python 后端与数据库开发经验 · 必持 Python / FastAPI 核心技能"],
    )
    redline_keywords: list[str] = Field(
        default_factory=list,
        description="岗位专属风险红线关键词（命中将在报告中强制标红预警）",
        examples=[["简历造假", "竞业限制未解除"]],
    )
    vector_degraded: bool = Field(
        default=False,
        description="岗位 JD 语义向量是否处于特征哈希降级态（`false` 表示正常使用 BGE-512 向量）",
        examples=[False],
    )


class CreateJobRequest(CamelModel):
    """新建招聘岗位请求体。"""

    title: str = Field(
        min_length=2,
        max_length=160,
        description="岗位名称（2~160 字符）",
        examples=["资深数据平台研发工程师"],
    )
    department: str = Field(default="", description="所属部门名称（可选）", examples=["大数据架构部"])
    description: str = Field(
        default="",
        description="完整岗位职责与任职要求（JD 原文，用于语义向量匹配与智能体评估）",
        examples=["负责分布式数仓与实时流计算平台建设，精通 Python/SQL/Spark/PostgreSQL。"],
    )
    capabilities: list[str] = Field(
        default_factory=list,
        description="岗位核心必备能力词条列表",
        examples=[["Python", "PostgreSQL", "Spark", "数据治理"]],
    )
    weights: JobWeightsInput = Field(
        default_factory=lambda: JobWeightsInput(skill=45, project=25, experience=15, education=15),
        description="四维评估权重配置（默认技能45 / 项目25 / 经历15 / 学历15，总和须等于 100）",
    )
    hard_gates_summary: str = Field(
        default="",
        description="一票否决硬门槛描述（为空表示关闭硬门槛封顶）",
        examples=["本科及以上学历 · 3 年以上数据平台开发经验"],
    )
    redline_keywords: list[str] = Field(
        default_factory=list,
        description="岗位级风险红线词列表",
        examples=[["简历造假", "竞业限制未解除"]],
    )


class UpdateJobRequest(CreateJobRequest):
    """编辑招聘岗位请求体（支持修改名称、部门、JD 正文、能力标签、四维权重、硬门槛与红线词）。"""


class ParseJdRequest(CamelModel):
    """AI 市场对标生成标准 JD 与岗位画像请求体（仅填岗位名称或简短需求均可触发）。"""

    title: str = Field(default="", max_length=160, description="岗位名称（可单独输入由 AI 对标市场自动补全标准 JD）", examples=["高级后端与系统架构工程师"])
    department: str = Field(default="", max_length=120, description="所属部门名称（可选）", examples=["技术研发部"])
    description: str = Field(
        default="",
        max_length=8000,
        description="原始需求或已有 JD 文本（可为空或简短要点，AI 将结合市场标准全量覆盖扩展）",
        examples=["负责高并发服务端架构设计与核心业务系统研发，精通主流后端语言，本科及以上学历。"],
    )

    @model_validator(mode="after")
    def validate_title_or_description(self) -> "ParseJdRequest":
        if len(self.title.strip()) < 2 and len(self.description.strip()) < 4:
            raise ValueError("请至少输入岗位名称（2 字以上）或一段岗位需求描述（4 字以上）")
        return self


class ParseJdResponse(CamelModel):
    """AI 市场对标生成的标准 JD 与结构化岗位配置草案。"""

    title: str = Field(..., description="提炼后的标准岗位名称", examples=["华东区 B2B SaaS 高级销售经理"])
    department: str = Field(default="", description="建议所属部门名称", examples=["市场与销售中心"])
    description: str = Field(
        default="",
        description="对标市场标准且完整覆盖用户输入需求的标准化岗位职责与任职要求（JD）",
    )
    capabilities: list[str] = Field(
        default_factory=list,
        description="自动抽取的核心能力与专业关键词标签",
        examples=[["B2B大客户销售", "SaaS直销", "政企招投标", "年度业绩达成"]],
    )
    weights: DimensionWeights = Field(..., description="按职能特征推荐的四维权重配比（总和 100%）")
    hard_gates_summary: str = Field(
        default="",
        description="识别出的一票否决硬门槛摘要",
        examples=["本科及以上学历 · 5年以上企业软件直销经验"],
    )
    redline_keywords: list[str] = Field(
        default_factory=list,
        description="建议的风险红线关键词",
        examples=[["竞业限制未解除", "虚假业绩"]],
    )


class CandidateSummary(CamelModel):
    """候选人评估卡片摘要（面向已登录企业成员直接返回真实姓名，送入大模型前已自动脱敏）。"""

    id: str = Field(..., description="候选人简历记录 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"])
    masked_name: str = Field(..., description="系统连续内部编号（格式 `CAND-001`，用于大模型脱敏评估与系统关联）", examples=["CAND-001"])
    real_name: str | None = Field(default=None, description="候选人真实姓名（从加密金库自动加载；未提取到时为 null）", examples=["林知远"])
    phone: str | None = Field(default=None, description="候选人联系电话（未提取到时为 null）", examples=["13800138000"])
    email: str | None = Field(default=None, description="候选人电子邮箱（未提取到时为 null）", examples=["linzhiyuan@example.com"])
    school_plaintext: str = Field(..., description="100% 明文保留的毕业院校与学历摘要", examples=["浙江大学 · 计算机科学与技术（硕士）"])
    ai_summary: str = Field(..., description="SummaryAgent 生成的高密度核心履历与匹配结论摘要", examples=["6年 Python/FastAPI 高并发后端经验，主导过 LangGraph 多智能体检索平台落地。"])
    matched_skills: list[str] = Field(
        default_factory=list,
        description="简历正文实际命中的岗位核心能力标签列表",
        examples=[["Python", "FastAPI", "PostgreSQL", "LangGraph"]],
    )
    ai_score: float = Field(..., description="AI 综合评估总分（0~100；未过硬门槛强制 <= 50）", examples=[89.5])
    override_score: float | None = Field(default=None, description="HR 管理员人工校准覆盖分（0~100；未校准时为 null，非空时优先生效）", examples=[None])
    tier: RecommendationTier = Field(..., description="推荐档位：`强烈推荐`（>=80）、`建议复核`（60~79 或存在越狱风险）、`不予推荐`（<60 或未过硬门槛）", examples=["强烈推荐"])
    status_badge: StatusBadgeKind | None = Field(
        default=None,
        description="状态微标：`calibrated`（人工已校准）、`model_divergence`（三模型分歧>12分）、`rule_changed`（权重变更需复核）、`prompt_injection`（越狱拦截）、`knockout_failed`（未过硬门槛）",
        examples=[None],
    )
    has_prompt_injection: bool = Field(default=False, description="是否检测到提示词越狱/隐形指令注入攻击（命中时锁定建议复核）", examples=[False])
    knockout_failed: bool = Field(default=False, description="是否触发岗位一票否决硬门槛（触发时总分封顶 50 分）", examples=[False])
    model_mode: Literal["1M", "3M"] = Field(
        default="1M",
        description="评估模型模式：`1M`（单主模型快速评估）或 `3M`（跨厂商三模型并发中位数仲裁）",
        examples=["1M"],
    )
    pipeline_stage: PipelineStage = Field(
        default="screened",
        description="候选人招聘流转阶段：`screened`（初筛待处理）、`interview_invited`（已约面）、`interview_passed`（面试通过）、`interview_rejected`（淘汰入人才库）、`offer_approval`（Offer审批中）、`offer_ready`（Offer待发）、`offer_sent`（Offer已发）",
        examples=["screened"],
    )
    has_interview_questions: bool = Field(
        default=False,
        description="是否已生成 5 道多维度 P0 级针对性面试题",
        examples=[True],
    )


class FunnelStats(CamelModel):
    """岗位筛选漏斗统计汇总指标。"""

    total_count: int = Field(..., ge=0, description="当前岗位有效入库候选人总数（不含已隔离异常文档）", examples=[24])
    average_score: float | None = Field(default=None, description="全部候选人生效总分算术平均值（保留 1 位小数，无候选人时为 null）", examples=[76.8])
    recommended_count: int = Field(..., ge=0, description="「强烈推荐」档位人数", examples=[6])
    review_count: int = Field(..., ge=0, description="「建议复核」档位人数", examples=[11])
    rejected_count: int = Field(..., ge=0, description="「不予推荐」档位人数", examples=[7])
    quarantined_count: int = Field(..., ge=0, description="异常文档隔离区待处理文档数量", examples=[2])


class EvidenceQuote(CamelModel):
    """代码级核验通过的简历原文引用锚点（用于双栏高亮定位）。"""

    id: str = Field(..., description="证据锚点唯一 ID", examples=["ev-1"])
    index: int = Field(..., description="引用序号（与 recommendReasons.evidenceIndex 对应）", examples=[1])
    text: str = Field(..., description="简历脱敏正文中逐字存在的原始子串证据", examples=["主导基于 FastAPI 与 pgvector 的千万级文档向量检索系统，P99 延迟降至 45ms"])
    cross_page_fallback: bool | None = Field(default=None, description="是否因跨页断行触发了容错匹配定位", examples=[False])


class RecommendReason(CamelModel):
    """结构化推荐/扣分理由条目（强绑定原文证据序号，杜绝大模型幻觉）。"""

    index: int = Field(..., description="理由序号（从 1 开始）", examples=[1])
    text: str = Field(..., description="维度评估理由说明", examples=["核心后端与向量检索架构能力高度匹配，具备高并发调优量化成果"])
    evidence_index: int = Field(..., description="关联的原文证据锚点序号（对应 EvidenceQuote.index）", examples=[1])
    cleared_by_verification: bool | None = Field(default=None, description="是否因代码级子串防伪核验未通过而被清零扣分", examples=[False])


class ResumeSection(CamelModel):
    """脱敏后的简历章节分段（供 80vw 双栏证据核验抽屉展示）。"""

    period: str = Field(..., description="经历时间区间（已参与时间轴区间并集工龄去重计算）", examples=["2022.03 - 2026.10"])
    org: str = Field(..., description="任职企业、院校或章节标题（已通过 6+1 隐私脱敏清洗）", examples=["某头部云计算科技有限公司 · AI 平台部"])
    description: str = Field(..., description="该章节完整脱敏正文内容", examples=["负责企业级智能体编排引擎与 RAG 检索服务研发..."])
    evidences: list[EvidenceQuote] = Field(default_factory=list, description="落在该章节内可点击高亮的原文证据列表")


class ModelDisagreement(CamelModel):
    """跨厂商异构三模型仲裁（3M Jury）单个模型的盲评打分记录。"""

    model: str = Field(..., description="参与盲评的模型槽位名称", examples=["teleai/Xing4.1-Preview"])
    score: float = Field(..., description="该模型独立给出的综合总分（0~100）", examples=[88.5])


class InterviewQuestionItem(CamelModel):
    """AI 针对候选人专业技能与项目经历生成的 P0 级多维度面试必问题。"""

    id: str = Field(..., description="问题编号（如 P0-1 ~ P0-5）", examples=["P0-1"])
    priority: Literal["P0", "P1"] = Field(default="P0", description="提问优先级，默认 P0 必问", examples=["P0"])
    dimension: InterviewQuestionDimension = Field(
        ...,
        description="考察维度：`core_skill` / `project_deep_dive` / `architecture_boundary` / `quantified_impact` / `gap_and_risk`",
        examples=["core_skill"],
    )
    dimension_label: str = Field(..., description="考察维度中文名称", examples=["专业技能与底层深度"])
    question: str = Field(..., description="紧扣简历具体技能与项目经历的深度面试提问", examples=["请拆解你在高并发 RAG 检索项目中解决 P99 延迟抖动的根因定位过程。"])
    target_evidence: str = Field(..., description="触发本问题的简历具体事实锚点", examples=["简历提及 FastAPI + pgvector 千万级检索 P99 降至 45ms"])
    follow_ups: list[str] = Field(
        default_factory=list,
        description="2 条递进追问（防候选人背模板）",
        examples=[["如果数据规模再增长 5 倍，HNSW 索引参数如何重调？", "当时放弃了哪两种备选方案？"]],
    )
    evaluation_rubric: str = Field(..., description="面试官判断参考（高分信号 vs 风险红旗）", examples=["高分信号：能清晰给出参数依据与压测曲线；风险红旗：仅停留在概念复述。"])


class InterviewFeedbackRecord(CamelModel):
    """面试官面后评价与结论记录。"""

    decision: Literal["pass", "reject"] = Field(..., description="面试结论：`pass`（面试通过）或 `reject`（面试不通过/淘汰入人才库）", examples=["pass"])
    score: int = Field(..., ge=1, le=100, description="面试综合评分（1~100）", examples=[88])
    interviewer_name: str = Field(..., description="面试官姓名或角色", examples=["技术一面官-陈工"])
    summary: str = Field(..., description="面试评价纪要（亮点、短板与录用/淘汰依据）", examples=["架构功底扎实，项目细节经得起深度追问，建议进入定薪录用环节。"])
    recorded_at: str = Field(..., description="面试评价录入时间", examples=["2026-12-02 14:30:00+08:00"])


class InterviewScheduleInfo(CamelModel):
    """腾讯会议个人版约面日程信息。"""

    provider: str = Field(default="tencent_meeting_personal", description="会议渠道标识", examples=["tencent_meeting_personal"])
    meeting_code: str = Field(default="", description="腾讯会议 9/10 位会议号", examples=["123-456-789"])
    join_url: str = Field(default="", description="腾讯会议入会链接", examples=["https://meeting.tencent.com/dm/demo123456"])
    passcode: str = Field(default="", description="腾讯会议入会密码（无则为空）", examples=["8866"])
    scheduled_at: str = Field(..., description="约定面试开始时间（如 `2026-12-03 15:00`）", examples=["2026-12-03 15:00"])
    duration_minutes: int = Field(default=45, description="预计面试时长（分钟）", examples=[45])
    interviewer_name: str = Field(default="面试官", description="面试官称呼", examples=["技术一面官"])


class ReviewTraceInfo(CamelModel):
    """批处理确定性规则深审轨迹摘要。"""

    triggered: bool = Field(default=False, description="是否触发了确定性规则深审")
    rules_hit: list[str] = Field(default_factory=list, description="命中的深审规则列表")
    score_before: float | None = Field(default=None, description="深审前初评总分")
    score_after: float | None = Field(default=None, description="深审后核定总分")
    tier_before: str | None = Field(default=None, description="深审前档位")
    tier_after: str | None = Field(default=None, description="深审后档位")
    final_model_mode: str | None = Field(default=None, description="深审后最终模型模式（1M / 3M）")


class CandidateDetail(CandidateSummary):
    """候选人完整评估详情（含四维得分、原文证据引用链、P0面试题、流程状态、乐观锁版本与管理员审计 Diff）。"""

    version: int = Field(default=1, ge=1, description="评估记录乐观锁版本号（提交人工改分时透传至 expectedVersion 防止并发覆盖）", examples=[1])
    education_plaintext: str = Field(..., description="明文保留的学历层次与毕业信息", examples=["硕士 · 计算机科学与技术"])
    dimension_scores: DimensionWeights = Field(..., description="四维分项实得分（技能/项目/经历/学历，各维度 0~100 分）")
    recommend_reasons: list[RecommendReason] = Field(default_factory=list, description="带原文证据锚点的推荐理由列表")
    risk_points: list[str] = Field(
        default_factory=list,
        description="识别出的风险警示条目（如红线词命中、硬门槛缺失、经历空窗或越狱攻击说明）",
        examples=[["未明确提及 Redis 集群运维经验"]],
    )
    sanitized_resume_sections: list[ResumeSection] = Field(default_factory=list, description="脱敏后的结构化简历正文分节（用于右侧原文溯源）")
    model_disagreements: list[ModelDisagreement] | None = Field(
        default=None,
        description="三模型并发仲裁各模型独立打分明细（仅 `modelMode == '3M'` 时返回，单模型模式为 null）",
    )
    payload_sanitized_diff: str | None = Field(
        default=None,
        description="送入大模型前脱敏/反事实净化前后 Diff 审计摘要",
        examples=[None],
    )
    contact_info: "UnmaskedPiiPayload | None" = Field(
        default=None,
        description="候选人实名与联系方式明细（已登录成员直接可见，永不包含身份证号）",
    )
    interview_questions: list[InterviewQuestionItem] = Field(
        default_factory=list,
        description="AI 基于候选人技能与项目生成的 5 道多维度 P0 级必问面试题",
    )
    interview_feedback: InterviewFeedbackRecord | None = Field(
        default=None,
        description="已录入的面试评价结论（未面试时为 null）",
    )
    interview_schedule: InterviewScheduleInfo | None = Field(
        default=None,
        description="最近一次腾讯会议约面日程信息（未约面时为 null）",
    )
    sent_email_types: list[str] = Field(
        default_factory=list,
        description="该候选人已成功/模拟发送过的邮件类型列表（用于前端提示防重复发信）",
        examples=[["interview_invite"]],
    )
    review_trace: ReviewTraceInfo | None = Field(
        default=None,
        description="批处理统一规则深审轨迹（未触发时 triggered=false 或为 null）",
    )


class QuarantineDocument(CamelModel):
    """异常文档隔离区记录（不占用 CAND-001 连续编号）。"""

    id: str = Field(..., description="隔离文档记录 UUID", examples=["c9e8d7f6-1122-4334-8556-77889900aabb"])
    masked_filename: str = Field(..., description="脱敏处理后的上传文件名", examples=["扫描简历_加密文档.pdf"])
    reason_code: Literal["encrypted_pdf", "not_a_resume", "parse_error"] = Field(
        ...,
        description="隔离原因编码：`encrypted_pdf`（加密/损坏 PDF）、`not_a_resume`（非简历文档）、`parse_error`（有效字符不足或 OCR 超时）",
        examples=["encrypted_pdf"],
    )
    reason_text: str = Field(..., description="面向 HR 的中文隔离原因说明", examples=["PDF 文件已加密或内部结构损坏，无法提取正文（已安全隔离）"])


class CandidateFeedResponse(CamelModel):
    """岗位工作台聚合看板响应体（岗位规则 + 漏斗统计 + 候选人排行 + 异常隔离区）。"""

    job: JobProfile = Field(..., description="当前岗位档案与生效权重规则")
    funnel: FunnelStats = Field(..., description="候选人各档位人数、均分与隔离数漏斗统计")
    candidates: list[CandidateSummary] = Field(default_factory=list, description="按生效总分降序排列的候选人评估列表")
    quarantined: list[QuarantineDocument] = Field(default_factory=list, description="当前岗位未解决的异常隔离文档列表")


class UnmaskedPiiPayload(CamelModel):
    """AES-GCM 金库按需解密后的候选人实名与联系信息（严禁包含身份证号 ID_CARD）。"""

    candidate_id: str = Field(..., description="候选人记录 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"])
    real_name: str = Field(..., description="解密后的候选人真实姓名（未提取到时为 `-`）", examples=["林知远"])
    phone: str = Field(..., description="解密后的联系电话（未提取到时为 `-`）", examples=["13800138000"])
    email: str = Field(..., description="解密后的电子邮箱（未提取到时为 `-`）", examples=["linzhiyuan@example.com"])
    wechat: str | None = Field(default=None, description="解密后的微信号（无则为 null）", examples=["linzy_dev"])
    qq: str | None = Field(default=None, description="解密后的 QQ 号（无则为 null）", examples=[None])
    homepage: str | None = Field(default=None, description="解密后的个人主页 / GitHub / 作品集链接（无则为 null）", examples=["https://github.com/example"])


CandidateDetail.model_rebuild()


class ScoreOverrideRequest(CamelModel):
    """HR 管理员人工改分与档位校准请求体。"""

    score: float = Field(ge=0, le=100, description="人工校准后的生效总分（支持 0~100，含合法 0 分）", examples=[85.0])
    tier: RecommendationTier = Field(..., description="人工校准后的推荐档位：`强烈推荐` / `建议复核` / `不予推荐`", examples=["强烈推荐"])
    reason: str = Field(
        ...,
        description="人工校准依据说明（去除首尾空格后不得少于 5 个有效字符，将永久写入只追加审计日志）",
        examples=["经业务主管补充电话核实，候选人具备实际高并发架构主导经验，予以上调至强烈推荐"],
    )
    high_risk_acknowledged: bool = Field(
        default=False,
        description="高风险责任二次确认标识：若候选人命中提示词注入或硬门槛失败，必须传 `true` 否则返回 HTTP 422",
        examples=[False],
    )
    expected_version: int | None = Field(
        default=None,
        description="可选乐观锁版本号：传入后若与数据库当前 `version` 不一致将返回 HTTP 409 `VERSION_CONFLICT` 防止并发覆盖",
        examples=[1],
    )

    @model_validator(mode="after")
    def validate_reason(self) -> "ScoreOverrideRequest":
        if len(self.reason.strip()) < 5:
            raise ValueError("人工校准理由不得少于 5 个有效字符")
        return self


class RecalculateWeightsRequest(CamelModel):
    """调整岗位四维权重并实时重算候选人分数请求体。"""

    weights: JobWeightsInput = Field(..., description="新的四维权重配比（总和必须等于 100%）")
    preserve_overrides: bool = Field(
        default=True,
        description="是否保留已有人工校准分：`true` 保留原校准分并标记 `rule_changed`；`false` 清空人工校准分改用新 AI 分并记入审计日志",
        examples=[True],
    )


class BatchQueueItem(CamelModel):
    """批处理队列中单份简历的实时进度条目。"""

    item_id: str = Field(..., description="队列子条目 UUID", examples=["11223344-5566-4778-99aa-bbccddeeff00"])
    display_code: str = Field(..., description="队列展示代号（如 `BATCH-01`、`RESCREEN-01`）", examples=["BATCH-01"])
    original_filename: str | None = Field(
        default=None,
        description="原始上传文件名",
        examples=["高级后端工程师_林知远.pdf"],
    )
    stage: BatchMicroStage = Field(
        ...,
        description="当前微阶段：`uploading` -> `ocr_parsing` -> `pii_masking` -> `scoring` -> `completed` / `person_conflict` / `prompt_injection_locked` / `timeout_failed`",
        examples=["scoring"],
    )
    progress: int = Field(ge=0, le=100, description="当前处理进度百分比（0~100）", examples=[75])
    conflict_target_candidate_id: str | None = Field(
        default=None,
        description="当 `stage == 'person_conflict'` 时，指向同岗位已存在的冲突候选人 UUID",
        examples=[None],
    )
    error_message: str | None = Field(default=None, description="异常/冲突/隔离时的中文提示信息", examples=[None])


class BatchStatusResponse(CamelModel):
    """简历批处理任务状态响应体。"""

    batch_id: str = Field(..., description="批处理主任务 UUID（用于后续进度轮询与冲突处置）", examples=["99887766-5544-4332-8110-aabbccddeeff"])
    items: list[BatchQueueItem] = Field(default_factory=list, description="该批次下全部简历文件的微阶段处理明细")


class BatchTriggerResponse(CamelModel):
    """异步任务触发响应体（隔离区重筛与三模型仲裁共用）。"""

    batch_id: str = Field(..., description="新创建的后台任务批次 UUID", examples=["99887766-5544-4332-8110-aabbccddeeff"])


class ArbitrateCandidatesRequest(CamelModel):
    """跨厂商异构三模型并发中位数仲裁请求体。"""

    candidate_ids: list[str] = Field(
        default_factory=list,
        description="需要发起三模型盲评仲裁的候选人 UUID 列表（至少包含 1 个有效 UUID，为空返回 HTTP 422 `EMPTY_SELECTION`）",
        examples=[["a1b2c3d4-5678-4012-9abc-def012345678"]],
    )


class ResolveConflictRequest(CamelModel):
    """同岗位重复候选人身份冲突决断请求体。"""

    decision: Literal["overwrite_reassess", "keep_existing_skip"] = Field(
        ...,
        description="冲突处置决策：`overwrite_reassess`（用新简历覆盖并重新评分）或 `keep_existing_skip`（保留既有记录并跳过本次上传）",
        examples=["overwrite_reassess"],
    )


class SafetyPreviewRequest(CamelModel):
    """隐私脱敏与风险红线双轨规则实时沙盒预览请求体。"""

    sample_text: str = Field(
        min_length=1,
        description="用于沙盒测试的示例简历文本片段",
        examples=["张三，毕业于浙江大学计算机系，手机号 13812345678，曾参与星辰保密项目，签署过竞业限制协议。"],
    )
    redline_words: list[str] = Field(
        default_factory=list,
        description="待验证的风险红线关键词列表（禁止包含白名单高校或通用技术栈词条）",
        examples=[["竞业限制协议"]],
    )
    custom_mask_words: list[str] = Field(
        default_factory=list,
        description="待验证的自定义隐私屏蔽词列表（禁止包含白名单高校或通用技术栈词条）",
        examples=[["星辰保密项目"]],
    )


class SafetyPreviewResult(CamelModel):
    """隐私脱敏与风险红线沙盒预览输出结果。"""

    annotated_text: str = Field(
        ...,
        description="执行 6+1 隐私脱敏与自定义屏蔽词替换后的文本（高校与学历 100% 明文保留）",
        examples=["<PERSON_1>，毕业于浙江大学计算机系，手机号 <PHONE_1>，曾参与[已屏蔽]，签署过竞业限制协议。"],
    )
    matched_redlines: list[str] = Field(
        default_factory=list,
        description="文本中实际命中的风险红线词清单",
        examples=[["竞业限制协议"]],
    )
    masked_tokens_count: int = Field(default=0, ge=0, description="本次共触发脱敏/屏蔽替换的敏感词条总次数", examples=[3])


class SafetyRuleItem(CamelModel):
    """已持久化的全局自定义安全规则条目。"""

    id: str = Field(..., description="安全规则记录 UUID", examples=["22334455-6677-4889-9aab-ccddeeff0011"])
    rule_track: Literal["privacy_mask", "risk_redline"] = Field(
        ...,
        description="规则轨道：`privacy_mask`（自定义隐私屏蔽词，送模前替换为 `[已屏蔽]`）或 `risk_redline`（风险红线预警词）",
        examples=["risk_redline"],
    )
    keyword: str = Field(..., description="规则匹配关键词", examples=["竞业限制未解除"])
    enabled: bool = Field(default=True, description="规则当前是否启用", examples=[True])
    note: str = Field(default="", description="规则创建备注说明", examples=["法务合规红线：存在未解除竞业限制需重点核实"])
    created_at: str = Field(..., description="规则创建时间（ISO 8601 / PostgreSQL 时间戳字符串）", examples=["2026-12-01 10:00:00+00"])


class CreateSafetyRuleRequest(CamelModel):
    """新增全局隐私屏蔽或风险红线规则请求体。"""

    rule_track: Literal["privacy_mask", "risk_redline"] = Field(
        ...,
        description="规则所属轨道：`privacy_mask`（自定义屏蔽词）或 `risk_redline`（风险红线词）",
        examples=["risk_redline"],
    )
    keyword: str = Field(
        min_length=1,
        max_length=120,
        description="规则关键词（1~120 字符；严禁填写白名单高校或通用技术栈名词，同一轨道内不区分大小写唯一）",
        examples=["竞业限制未解除"],
    )
    note: str = Field(default="", max_length=255, description="规则说明备注（可选，最长 255 字符）", examples=["入职背调高风险项"])


class PiiAuditLogItem(CamelModel):
    """受 PostgreSQL 触发器保护的只追加不可篡改审计日志条目。"""

    id: int = Field(..., description="审计日志自增主键 ID", examples=[101])
    job_id: str = Field(..., description="关联岗位 UUID", examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"])
    candidate_code: str | None = Field(default=None, description="关联候选人匿名代号（批量操作时可为 null）", examples=["CAND-001"])
    action: str = Field(
        ...,
        description="审计动作类型：如 `unlock_pii`（按需解敏）、`score_override`（人工改分）、`score_override_reset`（重算清空校准分）、`export_unmasked_excel`（解敏导出）、`force_rescreen`（隔离区强制重筛）",
        examples=["unlock_pii"],
    )
    role_mode: str = Field(..., description="执行动作时的角色视角（如 `hr_admin`）", examples=["hr_admin"])
    operator_name: str | None = Field(default=None, description="真实经办人姓名与账号（审计到人）")
    view_epoch: int = Field(..., description="执行动作时前端携带的视角代次号 `X-View-Epoch`", examples=[2])
    reason: str = Field(..., description="操作原因或人工校准说明", examples=["HR 管理员抽屉内按需解敏查看"])
    created_at: str = Field(..., description="审计落库时间戳（只追加不可 UPDATE/DELETE）", examples=["2026-12-01 10:15:30+00"])


class ExportExcelRequest(CamelModel):
    """导出候选人评估排名 Excel 报表请求体。"""

    candidate_ids: list[str] = Field(
        min_length=1,
        description="待导出的候选人 UUID 列表（至少勾选 1 位）",
        examples=[["a1b2c3d4-5678-4012-9abc-def012345678"]],
    )
    include_unmasked_pii: bool = Field(
        default=True,
        description="是否导出包含真实姓名/手机/邮箱的完整名单（默认 `true`，所有有岗位权限的登录成员可用，永不导出身份证号；传 `false` 可导出脱敏简表）",
        examples=[True],
    )


class EvalGateMetric(CamelModel):
    """单项量化评测门控实测指标（GATE-1 ~ GATE-9）。"""

    label: str = Field(..., description="门控指标中文名称", examples=["JSON Schema 结构化契约合规率"])
    value: float = Field(..., description="实测数值", examples=[100.0])
    threshold: str = Field(..., description="门控达标阈值条件", examples=[">= 98.0%"])
    unit: str = Field(default="%", description="数值单位（如 `%`、`ρ`、`分`、`ms`）", examples=["%"])
    passed: bool = Field(..., description="该项门控是否达标通过", examples=[True])


class EvalRunSnapshot(CamelModel):
    """单版本提示词/流水线九项量化门控评测快照。"""

    id: str = Field(..., description="评测运行记录 UUID", examples=["33445566-7788-4990-aabb-ccddeeff1122"])
    prompt_version: str = Field(..., description="被测架构/提示词版本标识（如 `V1`、`V2`、`V3`）", examples=["V3"])
    dataset_name: str = Field(..., description="评测基准数据集名称", examples=["golden-dataset.jsonl"])
    providers: list[str] = Field(
        default_factory=list,
        description="参与评测的模型提供商/模型列表",
        examples=[["teleai/Xing4.1-Preview", "dashscope/qwen3.8-omni-flash"]],
    )
    gate_results: dict[str, EvalGateMetric] = Field(
        default_factory=dict,
        description="九项量化门控实测明细映射（Key 为 `GATE-1` ~ `GATE-9`）",
    )
    failed_samples: list[dict[str, str]] = Field(
        default_factory=list,
        description="未通过用例的诊断明细列表（全部通过时为空数组）",
    )
    overall_passed: bool = Field(..., description="九项量化门控是否全部达标通过", examples=[True])
    created_at: str = Field(..., description="评测快照落库时间", examples=["2026-12-01 10:20:00+00"])


# =============================================================================
# 招聘全生命周期闭环扩展 Schema（P0 面试题 / QQ 邮箱通知 / 人才库 / 电子 Offer）
# =============================================================================


class GenerateInterviewQuestionsResponse(CamelModel):
    """AI 深度生成 5 道多维度 P0 级面试题响应体。"""

    candidate_id: str = Field(..., description="候选人记录 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"])
    generated_by: Literal["llm", "deterministic"] = Field(..., description="本次生成来源：`llm`（真实云端大模型）或 `deterministic`（离线锚定兜底）", examples=["llm"])
    questions: list[InterviewQuestionItem] = Field(default_factory=list, description="5 道多维度 P0 级面试必问题列表")


class SubmitInterviewFeedbackRequest(CamelModel):
    """录入面试官面后评价与流转结论请求体。"""

    decision: Literal["pass", "reject"] = Field(..., description="面试结论：`pass`（面试通过，可进入录用定薪）或 `reject`（面试淘汰，自动沉淀至企业人才库）", examples=["pass"])
    score: int = Field(..., ge=1, le=100, description="面试评分（1~100）", examples=[88])
    interviewer_name: str = Field(default="面试官", min_length=1, max_length=64, description="面试官姓名或角色", examples=["技术一面官-陈工"])
    summary: str = Field(..., min_length=5, max_length=2000, description="面试评价纪要（至少 5 个字符，阐述亮点、疑点核验结果与结论理由）", examples=["候选人对 FastAPI 异步机制与向量检索调优回答深入，项目真实性核验通过。"])
    talent_tags: list[str] = Field(default_factory=list, description="当淘汰入库时可选附加的人才库沉淀标签", examples=[["架构功底好", "暂不匹配当前预算"]])


class BatchInterviewInviteRequest(CamelModel):
    """HR 人工手动批量发送腾讯会议（个人版）约面邮件请求体。"""

    candidate_ids: list[str] = Field(min_length=1, description="勾选发送约面邮件的候选人 UUID 列表", examples=[["a1b2c3d4-5678-4012-9abc-def012345678"]])
    scheduled_at: str = Field(..., min_length=8, max_length=64, description="约面开始时间（如 `2026-12-03 15:00`）", examples=["2026-12-03 15:00"])
    duration_minutes: int = Field(default=45, ge=15, le=240, description="预计面试时长（15~240 分钟）", examples=[45])
    interviewer_name: str = Field(default="业务面试官", min_length=1, max_length=64, description="面试官称呼", examples=["技术一面官-王总"])
    raw_invite_text: str = Field(default="", max_length=2000, description="可选：直接粘贴腾讯会议个人版客户端复制出的整段邀请文案，系统自动提取会议号、入会链接与密码", examples=["陈工邀请您参加腾讯会议\n点击链接入会：https://meeting.tencent.com/dm/demo8888\n#腾讯会议：123-456-789\n会议密码：6688"])
    meeting_link: str = Field(default="", max_length=500, description="可选：手动填写的腾讯会议入会链接", examples=["https://meeting.tencent.com/dm/demo8888"])
    meeting_code: str = Field(default="", max_length=40, description="可选：手动填写的腾讯会议号", examples=["123-456-789"])
    meeting_password: str = Field(default="", max_length=32, description="可选：腾讯会议入会密码", examples=["6688"])
    custom_note: str = Field(default="", max_length=1000, description="可选：附加给候选人的面试准备提示", examples=["请提前准备过往核心项目架构图并确保网络通畅"])
    force_resend: bool = Field(default=False, description="若已发过约面邮件是否强制重新发送（默认 false 幂等跳过防重发）", examples=[False])


class BatchRejectEmailRequest(CamelModel):
    """HR 人工手动批量发送婉拒摘要邮件请求体（自动沉淀候选人至企业人才库防吃灰）。"""

    candidate_ids: list[str] = Field(min_length=1, description="勾选发送婉拒邮件的候选人 UUID 列表", examples=[["a1b2c3d4-5678-4012-9abc-def012345678"]])
    stage: Literal["screening", "interview"] = Field(default="screening", description="淘汰阶段：`screening`（初筛婉拒）或 `interview`（面试婉拒）", examples=["screening"])
    summary_note: str = Field(default="", max_length=1000, description="可选自定义礼貌反馈摘要（为空时自动基于评估结果生成得体客观摘要）", examples=["本次岗位更侧重超大规模分布式集群实战，您的工程潜力我们已记入人才库"])
    keep_in_talent_pool: bool = Field(default=True, description="是否同步沉淀进入企业人才库供后续新岗位跨岗激活（默认 true）", examples=[True])
    talent_tags: list[str] = Field(default_factory=list, description="沉淀进人才库时的自定义标签", examples=[["潜质不错", "后续中级岗优先"]])
    force_resend: bool = Field(default=False, description="是否忽略幂等保护强制重发（默认 false）", examples=[False])


class BatchInterviewPassRequest(CamelModel):
    """HR 人工手动批量发送面试通过结果通知邮件请求体。"""

    candidate_ids: list[str] = Field(min_length=1, description="勾选发送面试通过通知的候选人 UUID 列表", examples=[["a1b2c3d4-5678-4012-9abc-def012345678"]])
    feedback_note: str = Field(default="", max_length=1000, description="可选：附加给候选人的正向面试评语与后续定薪提示", examples=["面试团队非常认可您的系统架构经验，HR 将于 2 个工作日内与您沟通定薪细节"])
    force_resend: bool = Field(default=False, description="是否忽略幂等保护强制重发（默认 false）", examples=[False])


class BatchEmailItemResult(CamelModel):
    """批量邮件发送单条候选人执行回执。"""

    candidate_id: str = Field(..., description="候选人 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"])
    candidate_code: str = Field(..., description="候选人系统编号", examples=["CAND-001"])
    real_name: str | None = Field(default=None, description="候选人真实姓名", examples=["林知远"])
    recipient_masked: str = Field(..., description="脱敏后的收件人邮箱", examples=["li***@qq.com"])
    status: Literal["sent", "simulated_sent", "skipped_duplicate", "skipped_no_email", "failed"] = Field(
        ...,
        description="执行状态：`sent`（QQ SMTP 真发）、`simulated_sent`（沙盒预演落库）、`skipped_duplicate`（幂等防重跳过）、`skipped_no_email`（简历无邮箱跳过）、`failed`（发信失败）",
        examples=["simulated_sent"],
    )
    outbox_id: str | None = Field(default=None, description="落库的发件记录 UUID（跳过时为 null）", examples=["55667788-1122-4334-8556-aabbccddeeff"])
    message: str = Field(default="", description="中文结果说明", examples=["已通过安全沙盒渲染并写入发件记录箱（可预览）"])


class BatchEmailSendResponse(CamelModel):
    """人工手动批量发送邮件汇总结果。"""

    delivery_mode: Literal["smtp_qq", "simulated"] = Field(..., description="本次发信模式：`smtp_qq`（QQ 邮箱真发）或 `simulated`（沙盒预演）", examples=["simulated"])
    total_requested: int = Field(..., ge=0, description="本次请求发送的候选人总数", examples=[2])
    sent_count: int = Field(..., ge=0, description="成功投递/沙盒预演落库条数", examples=[2])
    skipped_count: int = Field(..., ge=0, description="因幂等重复或无邮箱跳过的条数", examples=[0])
    failed_count: int = Field(..., ge=0, description="发送失败条数", examples=[0])
    results: list[BatchEmailItemResult] = Field(default_factory=list, description="逐条发送回执明细")


class EmailOutboxItem(CamelModel):
    """发件记录箱单条记录（脱敏展示，支持前端预览完整渲染邮件）。"""

    id: str = Field(..., description="发件记录 UUID", examples=["55667788-1122-4334-8556-aabbccddeeff"])
    job_id: str = Field(..., description="所属岗位 UUID", examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"])
    resume_id: str | None = Field(default=None, description="关联候选人 UUID（催办审批邮件时可为 null）")
    candidate_code: str | None = Field(default=None, description="候选人系统编号", examples=["CAND-001"])
    real_name: str | None = Field(default=None, description="候选人真实姓名", examples=["林知远"])
    email_type: Literal["interview_invite", "screening_reject", "interview_pass", "interview_reject", "offer_letter", "approval_remind"] = Field(
        ...,
        description="邮件业务类型",
        examples=["interview_invite"],
    )
    recipient_masked: str = Field(..., description="脱敏后的收件人邮箱", examples=["li***@qq.com"])
    subject: str = Field(..., description="邮件主题", examples=["【面试邀请】高级 Python 后端工程师 — 智筛 HireJudge 招聘团队（腾讯会议）"])
    body_html: str = Field(..., description="渲染后的完整 HTML 邮件内容（供发件箱安全预览）")
    meeting_info: dict[str, object] | None = Field(default=None, description="约面邮件附带的腾讯会议信息")
    attachment_name: str | None = Field(default=None, description="附带的文件名（如 `.ics` 日历或 `.docx` 电子 Offer）", examples=["interview_CAND-001.ics"])
    delivery_mode: Literal["smtp_qq", "simulated"] = Field(..., description="投递通道模式", examples=["simulated"])
    status: Literal["sent", "simulated_sent", "failed"] = Field(..., description="投递状态", examples=["simulated_sent"])
    error_message: str | None = Field(default=None, description="发送失败错误原因")
    operator_username: str = Field(..., description="人工触发发送的 HR 管理员账号", examples=["hr_admin"])
    created_at: str = Field(..., description="发送时间戳", examples=["2026-12-02 12:30:00+00"])


class TalentPoolItem(CamelModel):
    """企业人才库沉淀档案条目（消除淘汰简历吃灰）。"""

    id: str = Field(..., description="人才库记录 UUID", examples=["66778899-1122-4334-8556-aabbccddeeff"])
    resume_id: str = Field(..., description="原简历记录 UUID", examples=["a1b2c3d4-5678-4012-9abc-def012345678"])
    source_job_id: str = Field(..., description="原投递岗位 UUID", examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"])
    source_job_title: str = Field(default="", description="原投递岗位名称", examples=["高级 Python 后端工程师"])
    candidate_code: str = Field(..., description="原岗位系统编号", examples=["CAND-003"])
    real_name: str | None = Field(default=None, description="候选人真实姓名", examples=["林知远"])
    school_plaintext: str = Field(..., description="院校与学历明文", examples=["上海交通大学 · 软件工程（本科）"])
    matched_skills: list[str] = Field(default_factory=list, description="已识别的核心能力标签", examples=[["Python", "FastAPI", "Redis"]])
    ai_summary: str = Field(..., description="AI 履历核心画像摘要")
    last_score: float = Field(..., description="历史评估得分", examples=[74.5])
    eliminated_stage: Literal["screening", "interview", "manual"] = Field(..., description="沉淀来源阶段：`screening` / `interview` / `manual`", examples=["screening"])
    elimination_reason: str = Field(default="", description="淘汰/沉淀原因摘要")
    tags: list[str] = Field(default_factory=list, description="人才库沉淀标签", examples=[["技术底座扎实", "适合中级后端岗"]])
    status: Literal["active", "revived"] = Field(..., description="人才库状态：`active`（待激活）或 `revived`（已复捞至新岗位）", examples=["active"])
    revived_to_job_id: str | None = Field(default=None, description="已复捞进入的目标岗位 UUID")
    created_at: str = Field(..., description="沉淀入库时间")


class TalentPoolRecommendItem(TalentPoolItem):
    """跨岗位 pgvector 语义向量召回推荐条目。"""

    similarity_score: float = Field(..., ge=0, le=100, description="与目标新岗位的语义向量匹配度（0~100 分，基于 pgvector BGE-512 余弦相似度）", examples=[86.4])
    recommend_reason: str = Field(..., description="跨岗推荐理由（含命中新岗位能力交集）", examples=["与新岗位语义匹配度 86.4%，命中能力：Python、FastAPI、Redis"])


class ReviveTalentRequest(CamelModel):
    """从企业人才库一键复捞候选人至目标新岗位请求体。"""

    target_job_id: str = Field(..., description="复捞进入的目标岗位 UUID", examples=["8e9b4a03-3d29-4a7b-8c4d-2345678901bc"])


class ReviveTalentResponse(CamelModel):
    """一键复捞人才至新岗位结果响应体。"""

    entry_id: str = Field(..., description="原人才库记录 UUID")
    target_job_id: str = Field(..., description="目标岗位 UUID")
    new_candidate_id: str = Field(..., description="在新岗位新建档的候选人简历 UUID")
    new_candidate_code: str = Field(..., description="在新岗位分配的匿名代号（如 CAND-004）", examples=["CAND-004"])
    ai_score: float = Field(..., description="针对目标新岗位重新计算后的 AI 综合得分", examples=[84.2])
    tier: RecommendationTier = Field(..., description="针对目标新岗位的新推荐档位", examples=["强烈推荐"])


class OfferApprovalStepItem(CamelModel):
    """Offer 二级审批流单个审批节点状态。"""

    id: str = Field(..., description="审批节点 UUID")
    step_order: int = Field(..., description="审批顺序（1=用人部门负责人，2=HRBP/薪酬负责人）", examples=[1])
    approver_role: str = Field(..., description="审批角色名称", examples=["用人部门负责人"])
    approver_name: str = Field(..., description="审批人姓名", examples=["张总监"])
    approver_email_masked: str = Field(..., description="脱敏后的审批人邮箱", examples=["zh***@qq.com"])
    status: Literal["waiting", "pending", "approved", "rejected"] = Field(..., description="节点状态：`waiting`（等待前序）、`pending`（当前待审）、`approved`（已通过）、`rejected`（已驳回）", examples=["pending"])
    comment: str = Field(default="", description="审批意见")
    acted_at: str | None = Field(default=None, description="审批处理时间戳")


class CreateOfferRequest(CamelModel):
    """录用定薪并自动套模板发起二级审批请求体。"""

    job_title: str = Field(default="", max_length=160, description="录用岗位名称（为空自动取当前岗位标题）", examples=["高级 Python 后端与大模型智能体工程师"])
    department: str = Field(default="", max_length=120, description="录用所属部门", examples=["AI 平台研发部"])
    job_level: str = Field(default="P6", min_length=1, max_length=40, description="定级职级（如 P6 / P7 / 高级经理）", examples=["P7"])
    base_salary_monthly: int = Field(..., ge=1000, le=500000, description="税前基本月薪（人民币元）", examples=[32000])
    bonus_months: float = Field(default=2.0, ge=0, le=24, description="目标年终奖月数（用于自动估算年总包）", examples=[3.0])
    probation_months: int = Field(default=3, ge=0, le=6, description="试用期月数（0~6 个月）", examples=[3])
    probation_salary_ratio: int = Field(default=100, ge=80, le=100, description="试用期薪资发放比例（80%~100%）", examples=[100])
    expected_onboard_date: str = Field(..., min_length=8, max_length=20, description="期望入职日期（YYYY-MM-DD）", examples=["2026-12-15"])
    work_location: str = Field(default="上海 · 张江研发中心", min_length=1, max_length=120, description="工作地点", examples=["上海 · 张江研发中心"])
    remarks: str = Field(default="", max_length=1000, description="补充薪酬约定（如签字费/餐补/股票期权说明）", examples=["包含每月 800 元餐补与年度体检福利"])
    manager_approver_name: str = Field(default="用人部门负责人", min_length=1, max_length=64, description="第 1 级审批人姓名（用人部门负责人）", examples=["王架构总监"])
    manager_approver_email: str = Field(default="manager@qq.com", max_length=160, description="第 1 级审批人通知邮箱（用于催审批）", examples=["manager@qq.com"])
    hrbp_approver_name: str = Field(default="薪酬 HRBP 负责人", min_length=1, max_length=64, description="第 2 级审批人姓名（HRBP / 薪酬负责人）", examples=["李薪酬BP"])
    hrbp_approver_email: str = Field(default="hrbp@qq.com", max_length=160, description="第 2 级审批人通知邮箱（用于催审批）", examples=["hrbp@qq.com"])


class OfferActionRequest(CamelModel):
    """Offer 审批同意或驳回请求体。"""

    comment: str = Field(default="", max_length=500, description="审批意见（驳回时建议必填驳回原因与改薪建议）", examples=["同意按 P7 32k*15 薪录用，尽快推进发 Offer"])


class OfferRecordItem(CamelModel):
    """录用定薪审批与电子 Offer 完整档案。"""

    id: str = Field(..., description="Offer 记录 UUID")
    offer_number: str = Field(..., description="唯一电子 Offer 编号", examples=["HJ-OFFER-2026-0001"])
    job_id: str = Field(..., description="所属岗位 UUID")
    resume_id: str = Field(..., description="候选人简历 UUID")
    candidate_code: str = Field(..., description="候选人系统编号", examples=["CAND-001"])
    real_name: str | None = Field(default=None, description="候选人真实姓名", examples=["林知远"])
    job_title: str = Field(..., description="录用岗位名称")
    department: str = Field(..., description="录用所属部门")
    job_level: str = Field(..., description="定级职级", examples=["P7"])
    base_salary_monthly: int = Field(..., description="税前基本月薪（元）", examples=[32000])
    bonus_months: float = Field(..., description="目标年终月数", examples=[3.0])
    annual_package_estimate: int = Field(..., description="自动计算的税前预估年总包（元）", examples=[480000])
    probation_months: int = Field(..., description="试用期月数", examples=[3])
    probation_salary_ratio: int = Field(..., description="试用期薪资比例（%）", examples=[100])
    expected_onboard_date: str = Field(..., description="期望入职日期", examples=["2026-12-15"])
    work_location: str = Field(..., description="工作地点")
    remarks: str = Field(default="", description="补充条款说明")
    status: Literal["pending_approval", "approved", "rejected", "sent"] = Field(..., description="Offer 流转状态：`pending_approval`（审批中）、`approved`（已签发待发送）、`rejected`（已驳回）、`sent`（已发送 Offer 邮件）", examples=["pending_approval"])
    has_docx: bool = Field(default=False, description="服务端是否已生成可下载的 `.docx` 电子 Offer 文件", examples=[True])
    rendered_html: str = Field(default="", description="同步生成的电子 Offer HTML 预览文本")
    remind_count: int = Field(default=0, description="累计一键催审批次数", examples=[0])
    last_reminded_at: str | None = Field(default=None, description="最近一次催审批时间戳")
    approval_steps: list[OfferApprovalStepItem] = Field(default_factory=list, description="二级审批链节点进度明细")
    created_at: str = Field(..., description="发起定薪审批时间戳")


class OfferSendEmailResponse(CamelModel):
    """手动发送正式电子 Offer 邮件回执。"""

    offer_id: str = Field(..., description="Offer 记录 UUID")
    offer_number: str = Field(..., description="Offer 编号", examples=["HJ-OFFER-2026-0001"])
    recipient_masked: str = Field(..., description="脱敏后的候选人收件邮箱", examples=["li***@qq.com"])
    delivery_mode: Literal["smtp_qq", "simulated"] = Field(..., description="投递模式", examples=["simulated"])
    status: Literal["sent", "simulated_sent", "failed"] = Field(..., description="投递状态", examples=["simulated_sent"])
    attachment_name: str = Field(..., description="附带的正式电子 Offer `.docx` 文件名", examples=["HJ-OFFER-2026-0001.docx"])
    outbox_id: str | None = Field(default=None, description="落库的发件箱记录 UUID")
    message: str = Field(..., description="中文投递说明")


class CopilotChatRequest(CamelModel):
    """招聘智能体问答副驾驶（SSE 流式对话）请求体。"""

    session_id: str | None = Field(
        default=None,
        max_length=64,
        description="可选会话 ID（首次为空由服务端生成，用于保留 Redis 近 6 轮按角色分区的短期上下文）",
        examples=["cp_8a9b0c1d2e3f"],
    )
    message: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="面试官或 HR 管理员输入的自然语言问题",
        examples=["对比当前岗位前 3 名高分候选人的核心优势、岗位 Gap 与约面优先级"],
    )
    scope: Literal["candidate", "job", "global"] = Field(
        default="job",
        description="前端当前所处上下文域：`candidate`（核验抽屉单人深挖）、`job`（工作台当前岗位）、`global`（跨岗全局）",
        examples=["job"],
    )
    job_id: str | None = Field(
        default=None,
        description="当前选中的招聘岗位 UUID",
        examples=["7d8a3f92-2c18-4f6a-9a3b-1234567890ab"],
    )
    candidate_id: str | None = Field(
        default=None,
        description="若正在查看单人核验抽屉，传入当前候选人 UUID 以锁定单人证据深挖上下文",
        examples=["a1b2c3d4-5678-4012-9abc-def012345678"],
    )
    selected_candidate_ids: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="工作台列表勾选的候选人 UUID 列表（最多 5 人，供一键横向 PK 对比或生成发信确认卡）",
    )


class CopilotSessionClearResponse(CamelModel):
    """清空招聘智能体短期会话记忆响应体。"""

    session_id: str = Field(..., description="已清空的会话 ID", examples=["cp_8a9b0c1d2e3f"])
    cleared: bool = Field(default=True, description="是否清理完成", examples=[True])


