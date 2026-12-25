from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles

from core.security import require_hr_admin

# =============================================================================
# 统一业务分组标签常量（Knife4j 左侧目录按此顺序展示）
# =============================================================================
TAG_HEALTH = "01-系统健康与模型热备监控"
TAG_AUTH = "02-管理员认证与会话管理"
TAG_JOBS = "03-岗位库与规则重算导出"
TAG_BATCHES = "04-简历批处理与三模型仲裁"
TAG_CANDIDATES = "05-候选人核验与解敏校准"
TAG_SAFETY = "06-隐私脱敏红线与审计日志"
TAG_EVAL = "07-九项量化门控评测实验室"
TAG_EMAILS = "08-QQ邮箱通知与腾讯会议约面"
TAG_TALENT_POOL = "09-企业人才库与跨岗向量复捞"
TAG_OFFERS = "10-录用定薪审批与电子Offer"
TAG_COPILOT = "11-AI招聘智能体问答副驾驶"
TAG_AGENT = "12-通用多智能体总控与知识库"
TAG_PERSONAL = "13-高瑞杰个人工作台（学习·待办·规则）"

API_TAGS_METADATA: list[dict[str, str]] = [
    {
        "name": TAG_HEALTH,
        "description": "检测 PostgreSQL 16 (pgvector)、Redis 7、批处理持久化队列、本地 ONNX 向量引擎及跨平台免费大模型热备槽位的实时健康状态，并支持管理员一键重置熔断缓存。",
    },
    {
        "name": TAG_AUTH,
        "description": "HR 管理员真实 HS256 JWT 签发、会话状态探测与黑名单立即吊销接口，内置 IP + 账号滑动窗口防暴力撞库限流。",
    },
    {
        "name": TAG_JOBS,
        "description": "招聘岗位列表查询、新建岗位、AI 智能解析 JD 草案、候选人评估列表与漏斗统计、四维权重实时重算，以及支持脱敏/解敏双模式的 Excel 报表导出。",
    },
    {
        "name": TAG_BATCHES,
        "description": "多格式简历（PDF/DOCX/TXT）批量上传入队、微阶段进度轮询、同人重复投递冲突处置、失败重试、异常隔离区强制重筛，以及跨厂商异构三模型并发中位数仲裁。",
    },
    {
        "name": TAG_CANDIDATES,
        "description": "单个候选人四维评估细项、原文证据引用链与脱敏简历结构查看、AES-GCM 隐私金库按需解敏（强制记入只追加审计日志）及带乐观锁保护的人工改分校准。",
    },
    {
        "name": TAG_SAFETY,
        "description": "自定义隐私屏蔽词与风险红线词的双轨规则管理、实时沙盒预览（内置高校与技术栈白名单防误杀保护），以及受 PostgreSQL 触发器保护的不可篡改 PII 审计日志查询。",
    },
    {
        "name": TAG_EVAL,
        "description": "V1 / V2 / V3 九项量化门控（结构化契约、PII 零泄露、高校保留、原文证据核验、Spearman 相关性、硬门槛封顶、反事实公平性、越狱拦截与 P95 耗时）评测快照查询与触发执行。",
    },
    {
        "name": TAG_EMAILS,
        "description": "Human-in-the-Loop 人工手动触发的 QQ 邮箱通知系统：支持批量发送腾讯会议（个人版邀请智能解析 + .ics 日历附件）约面邀请、初筛/面试婉拒摘要邮件、面试通过通知，并内置幂等防重发与发件记录箱预览。",
    },
    {
        "name": TAG_TALENT_POOL,
        "description": "彻底消除淘汰简历吃灰：初筛/面试淘汰自动沉淀企业人才库，利用 PostgreSQL pgvector + BGE-512 向量相似度跨岗位智能推荐遗珠并支持一键复捞重评。",
    },
    {
        "name": TAG_OFFERS,
        "description": "告别手工改 Word 模板与人工催审批：录入录用定薪方案后由 python-docx 自动套模板生成电子 Offer、发起二级审批流、支持一键催审批邮件提醒，终审通过签发正式编号 .docx 电子 Offer 并由 HR 手动触发邮件发送。",
    },
    {
        "name": TAG_COPILOT,
        "description": "基于 LangGraph 五节点确定性编排与 SSE 流式输出的招聘智能体副驾驶：支持单人简历深挖溯源、多候选人横向对比、岗位内混合找人与漏斗瓶颈诊断；HR 管理员额外解锁企业人才库语义捞人与人工确认发信/催办卡片（送入大模型前已自动脱敏）。",
    },
    {
        "name": TAG_AGENT,
        "description": "OmniSupervisor 通用多智能体系统与企业知识库接口：支持跨招聘与通用办公领域的 7 子智能体动态调度、原生 Tool Calling 多轮自纠、Request Review / Turbo 执行模式闸门、PostgreSQL 检查点挂起恢复、补偿式撤销账本、通用附件分析及企业制度向量知识库管理。",
    },
    {
        "name": TAG_PERSONAL,
        "description": "高瑞杰的工作台专属接口（仅 admin 专属授权访问）：涵盖个人 .md 宪章与 Dot 规则包/技能/习惯引擎、极简心流待办与短长期目标规划、Markdown/PDF 举一反三学习工坊与 SM-2 间隔复习。",
    },
]

_APP_OVERVIEW_DESCRIPTION = """
**智筛 (HireJudge)** 是面向企业全行业智能招聘与简历评估场景的多智能体后端服务（**FastAPI + LangGraph + PostgreSQL 16 `pgvector` + Redis 7 + 本地 ONNX BGE-512**）。

### 核心约定
- **接口前缀**：全部业务接口统一挂载于 `/api/v1`，请求体与响应体 JSON 字段统一使用 **`camelCase`** 命名。
- **四角色 RBAC 与送模脱敏**：全部业务接口要求有效 `Authorization: Bearer {JWT}`（或 `X-HireJudge-Token`）；已登录企业成员可直接查看授权岗位候选人真实姓名与联系方式，简历送入外部大模型前自动完成 PII 脱敏，身份证号永久不明文展示或导出。
- **统一异常信封**：所有可预期业务错误统一返回 `{"detail": "中文错误原因", "code": "ERROR_CODE"}`。
- **详细指南**：请点击左侧菜单 **「文档管理 / 接入指南」** 查看认证协议、全量错误码表与核心业务调用时序。
""".strip()

_KNIFE4J_MARKDOWN_FILES: list[dict[str, Any]] = [
    {
        "name": "接入指南与规范",
        "children": [
            {
                "title": "1. 认证鉴权与双视角安全协议",
                "content": """# 1. 认证鉴权与双视角安全协议

智筛 (HireJudge) 采用 **HS256 JWT + 双视角上下文 Header** 联合鉴权机制，彻底杜绝仅凭伪造请求头越权读取候选人隐私信息。

## 1.1 请求头说明

| 请求头 | 必填范围 | 允许值 / 格式 | 说明 |
| :--- | :--- | :--- | :--- |
| `Authorization` | 管理员写操作 / 解敏接口必填 | `Bearer <HS256_JWT>` | 调用 `POST /api/v1/auth/login` 获取；退出登录或切回盲筛后立即写入 Redis + 内存黑名单吊销 |
| `X-Role-Mode` | 可选（管理员操作必填 `hr_admin`） | `interviewer_blind` / `hr_admin` | 默认 `interviewer_blind`（面试官盲筛视角）；无合法 JWT 时即使传 `hr_admin` 也会被强制降级或拦截 |
| `X-Admin-Scope` | 管理员写操作 / 解敏接口必填 | `true` / `false` | 显式声明当前界面已切换至管理员操作域，防止管理员在盲筛演示态误触敏感写操作 |
| `X-View-Epoch` | 可选（建议递增整数） | 正整数，默认 `1` | 前端视角切换代次号，记入不可篡改审计日志，防止切回盲筛时旧异步响应回流污染界面 |
| `X-Job-Id` | 仅批量上传简历接口必填 | UUID 字符串 | `POST /api/v1/batches` 指定归属的目标岗位 ID |

## 1.2 在 Knife4j 中快速调试管理员接口

1. 打开左侧 **02-管理员认证与会话管理 → HR 管理员登录签发 JWT**（`POST /api/v1/auth/login`），填写 `backend/.env` 中配置的 `ADMIN_USERNAME`（默认 `hr_admin`）与 `ADMIN_PASSWORD`，点击 **发送** 获取 `accessToken`。
2. 在 Knife4j 左侧菜单点击 **文档管理 → 全局参数设置**，新增以下 3 条 **Header** 参数（即可对所有接口自动生效）：
   - `Authorization`：`Bearer {粘贴刚才获取的 accessToken}`
   - `X-Role-Mode`：`hr_admin`
   - `X-Admin-Scope`：`true`
3. 随后即可直接在线调试建岗、批量上传简历、按需解敏、人工改分、规则重算与三模型仲裁接口。

## 1.3 大模型隐私脱敏与安全保证

- **送模自动脱敏**：所有简历在进入外部大模型分析前，姓名、手机、邮箱、身份证号、微信号、QQ 号与个人链接均自动替换为占位符并加密存入 `candidate_pii_vault`；
- **内部实名可见**：所有拥有对应岗位访问权限的已登录企业成员（管理员、HR、面试官、审批主管）均可直接查看候选人真实姓名、联系方式与原始文件名；
- **身份证号永久保护**：身份证号（`ID_CARD`）在任何接口、任何角色下**永久禁止明文解敏或导出**。
""",
            },
            {
                "title": "2. 统一响应格式与错误码手册",
                "content": """# 2. 统一响应格式与错误码手册

## 2.1 序列化约定
- 所有 JSON 请求与响应字段严格遵循 **`camelCase`** 风格（例如 `candidateIds`、`hardGatesSummary`、`matchedSkills`）。
- 唯一业务异常响应信封结构如下：

```json
{
  "detail": "请先登录 HR 管理员账号（缺少有效 Bearer JWT 认证令牌）",
  "code": "AUTH_REQUIRED"
}
```

> 注：若请求 JSON 触发 Pydantic 参数结构校验失败（例如字段类型错误、权重总和不等于 100%），FastAPI 返回 `HTTP 422` 标准校验明细数组。

## 2.2 全量 HTTP 状态码与业务 `code` 对照表

| HTTP 状态码 | 业务 `code` | 触发场景与处理建议 |
| :---: | :--- | :--- |
| `400` | `INVALID_FILE_PATH` | 上传文件名包含非法路径穿越字符，请规范文件名后重试 |
| `401` | `AUTH_REQUIRED` | 访问管理员接口时未携带 `Authorization: Bearer <JWT>` |
| `401` | `INVALID_CREDENTIALS` | 管理员账号或密码错误 |
| `401` | `TOKEN_INVALID` / `TOKEN_EXPIRED` / `TOKEN_REVOKED` | JWT 签名无效、已过期或已注销吊销，需重新登录 |
| `402` | `ALL_FREE_QUOTA_EXHAUSTED` | 天翼 AI 与阿里云百炼所有免费模型槽位额度均已耗尽，请补充额度并调用 `/api/v1/health/reset-quota-cache` |
| `403` | `FORBIDDEN_ROLE` | 令牌角色不是 `hr_admin` |
| `403` | `FORBIDDEN_BLIND_ROLE` | 已持有有效 JWT，但未同时携带 `X-Role-Mode: hr_admin` 与 `X-Admin-Scope: true` |
| `403` | `FORBIDDEN_UNMASKED_EXPORT` | 非管理员视角尝试导出包含真实姓名的解敏 Excel |
| `404` | `NOT_FOUND` / `JOB_NOT_FOUND` / `CANDIDATE_NOT_FOUND` / `BATCH_NOT_FOUND` / `BATCH_ITEM_NOT_FOUND` / `QUARANTINE_NOT_FOUND` | 路径 UUID 格式非法或目标业务记录不存在 |
| `409` | `TASK_CONFLICT` | 目标岗位存在正在排队或执行中的批处理/重算任务，暂不可并发修改权重 |
| `409` | `VERSION_CONFLICT` | 人工改分乐观锁 `expectedVersion` 与数据库当前版本不一致，请刷新详情后重试 |
| `409` | `DUPLICATE_SAFETY_RULE` | 同一规则轨道（`privacy_mask` / `risk_redline`）下已存在相同关键词（忽略大小写） |
| `422` | `BATCH_LIMIT_EXCEEDED` / `UNSUPPORTED_FILE` / `INVALID_FILE_SIZE` | 单批文件数超出 1~50 份、扩展名非 `.pdf/.docx/.txt`，或单文件为空/超过 10MB |
| `422` | `HIGH_RISK_ACK_REQUIRED` | 候选人命中提示词注入或一票否决硬门槛，人工覆写时必须勾选 `highRiskAcknowledged: true` |
| `422` | `WHITELIST_CONFLICT` / `EMPTY_KEYWORD` | 安全规则词条为空，或命中受保护的高校名称/通用技术栈白名单 |
| `422` | `EMPTY_SELECTION` / `EMPTY_EXPORT` | 发起三模型仲裁或 Excel 导出时未勾选有效候选人 |
| `429` | `TOO_MANY_LOGIN_ATTEMPTS` | 同一 IP + 账号在时间窗口内连续登录失败达到上限（默认 5 次 / 300 秒） |
| `503` | `DATABASE_UNAVAILABLE` | PostgreSQL 16 数据库连接不可用，请检查数据库容器状态 |
""",
            },
            {
                "title": "3. 核心业务链路与调用时序",
                "content": """# 3. 核心业务链路与调用时序

## 3.1 完整智能招聘评估流程

1. **系统就绪探测**：调用 `GET /api/v1/health` 确认 PostgreSQL (`pgvector`)、Redis、队列 Worker 与大模型槽位健康。
2. **管理员登录**：调用 `POST /api/v1/auth/login` 获取 `accessToken`（仅存放于前端内存，严禁写入 `localStorage`）。
3. **岗位配置**：
   - 调用 `GET /api/v1/jobs` 获取现有岗位；
   - 或调用 `POST /api/v1/jobs/parse-jd` 让 JobAgent 自动将自然语言 JD 解析为能力标签、四维权重与硬门槛草案；
   - 确认后调用 `POST /api/v1/jobs` 正式创建岗位。
4. **批量简历投递与轮询**：
   - 调用 `POST /api/v1/batches`（`multipart/form-data`，携带 `X-Job-Id`），返回 `202 Accepted` 及 `batchId`；
   - 定时轮询 `GET /api/v1/batches/{batch_id}` 追踪每份简历在 `uploading -> ocr_parsing -> pii_masking -> scoring -> completed` 各微阶段的进度；
   - 若出现 `person_conflict`（同岗位重复投递），调用 `POST /api/v1/batches/{batch_id}/items/{item_id}/resolve-conflict` 选择覆盖重评或跳过保留；
   - 若单条解析/超时失败，调用 `POST /api/v1/batches/{batch_id}/items/{item_id}/retry` 局部重试。
5. **异常隔离区复核**：损坏、加密或非简历文档会被隔离至 `quarantined`，不影响 `CAND-001` 连续编号；若 HR 确认误拦，可调用 `POST /api/v1/jobs/{job_id}/quarantine/{doc_id}/rescreen` 跳过非简历门禁强制重筛。
6. **证据核验、改分与三模型仲裁**：
   - `GET /api/v1/jobs/{job_id}/candidates` 获取漏斗统计与排序列表；
   - `GET /api/v1/jobs/{job_id}/candidates/{candidate_id}` 查看四维评分、原文引用链与脱敏简历；
   - 如对高分或边界候选人存疑，可调用 `POST /api/v1/jobs/{job_id}/arbitrate` 触发三厂商异构并发中位数仲裁；
   - 如需调整权重，调用 `POST /api/v1/jobs/{job_id}/recalculate`（支持保留已有人工校准分或清空重算）；
   - 如需人工覆写分数，调用 `POST /api/v1/jobs/{job_id}/candidates/{candidate_id}/override`。
7. **按需解敏、导出与审计闭环**：
   - 确认邀约面试时，调用 `POST /api/v1/jobs/{job_id}/candidates/{candidate_id}/unlock-pii` 按需解密实名与联系方式；
   - 调用 `POST /api/v1/jobs/{job_id}/export` 下载脱敏或解敏 Excel 报表；
   - 调用 `GET /api/v1/safety-rules/audit-logs` 溯源全部解敏、改分、重筛与导出记录。
""",
            },
        ],
    }
]

_KNIFE4J_SETTINGS: dict[str, Any] = {
    "language": "zh-CN",
    "enableSwaggerModels": True,
    "swaggerModelName": "数据模型 (Schemas)",
    "enableReloadCacheParameter": True,
    "enableAfterScript": True,
    "enableDocumentManage": True,
    "enableVersion": False,
    "enableRequestCache": True,
    "enableFilterMultipartApis": False,
    "enableFilterMultipartApiMethodType": "POST",
    "enableHost": False,
    "enableHostText": "",
    "enableDynamicParameter": True,
    "enableDebug": True,
    "enableFooter": False,
    "enableFooterCustom": True,
    "footerCustomContent": "智筛 (HireJudge) v2.0 · Knife4j OpenAPI 3 接口文档",
    "enableSearch": True,
    "enableOpenApi": True,
    "enableHomeCustom": False,
    "enableGroup": True,
    "enableResponseCode": True,
    "showApiUrl": True,
    "showTagStatus": False,
    "treeExplain": True,
}

_ERROR_CATALOG: dict[int, tuple[str, str, str]] = {
    400: ("请求参数或文件路径非法", "非法上传文件名路径", "INVALID_FILE_PATH"),
    401: ("未登录或 JWT 访问令牌无效/已过期/已吊销", "请先登录 HR 管理员账号（缺少有效 Bearer JWT 认证令牌）", "AUTH_REQUIRED"),
    402: ("跨平台免费大模型池额度全部耗尽", "天翼 AI 与阿里云百炼所有免费模型额度已全部用完，额度不够", "ALL_FREE_QUOTA_EXHAUSTED"),
    403: ("权限不足（当前处于盲筛视角或未携带管理员操作域头）", "仅 HR 管理员视角（需切入管理员视角并携带 X-Admin-Scope: true）可执行该操作", "FORBIDDEN_BLIND_ROLE"),
    404: ("目标资源不存在或路径 UUID 格式非法", "目标记录不存在", "NOT_FOUND"),
    409: ("业务状态冲突或并发版本冲突", "当前存在并发冲突或重复规则，请刷新后重试", "TASK_CONFLICT"),
    413: ("上传文件体积超出上限", "单个上传文件大小不能超过 10MB", "FILE_TOO_LARGE"),
    422: ("业务规则校验失败或参数不合法", "请求参数或业务校验未通过", "VALIDATION_ERROR"),
    429: ("触发登录防暴力撞库限流保护", "登录失败次数过多，请 300 秒后再试", "TOO_MANY_LOGIN_ATTEMPTS"),
    503: ("PostgreSQL 数据库连接暂不可用", "PostgreSQL 数据库未连接，请先启动数据库服务", "DATABASE_UNAVAILABLE"),
}


def build_error_responses(
    *status_codes: int,
    overrides: dict[int, tuple[str, str, str]] | None = None,
) -> dict[int | str, dict[str, Any]]:
    """
    构造标准的 OpenAPI 错误响应字典，供 FastAPI 路由的 `responses=...` 参数复用。
    overrides 格式：{status_code: (响应描述, detail 示例, code 示例)}。
    """
    merged: dict[int | str, dict[str, Any]] = {}
    override_map = overrides or {}
    for code in status_codes:
        desc, detail_ex, err_code_ex = override_map.get(code, _ERROR_CATALOG[code])
        merged[code] = {
            "description": desc,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/ErrorResponse"},
                    "example": {"detail": detail_ex, "code": err_code_ex},
                }
            },
        }
    return merged


def _convert_schema_node_to_openapi30(node: Any, is_property: bool = False) -> Any:
    """
    递归将 Pydantic v2 / OpenAPI 3.1 Schema 转换为 Knife4j 4.5.0 最佳兼容的 OpenAPI 3.0.3 结构：
    1. 将 `anyOf: [T, {"type": "null"}]` 折叠为 `T + nullable: true`；
    2. 将 OpenAPI 3.1 `examples: [first, ...]` 同步映射为 OpenAPI 3.0 `example: first`；
    3. 移除属性级 Pydantic 自动生成的冗余英文 `title`（避免 Knife4j 拼接出 `Accesstoken:说明` 前缀）；
    4. 将 `const` 转为 `enum: [const]`，确保模型树与调试示例 100% 正常渲染。
    """
    if isinstance(node, list):
        return [_convert_schema_node_to_openapi30(item, is_property=False) for item in node]
    if not isinstance(node, dict):
        return node

    converted: dict[str, Any] = {}
    for k, v in node.items():
        if k == "properties" and isinstance(v, dict):
            converted[k] = {
                prop_name: _convert_schema_node_to_openapi30(prop_schema, is_property=True)
                for prop_name, prop_schema in v.items()
            }
        else:
            converted[k] = _convert_schema_node_to_openapi30(v, is_property=False)

    # 1. 兼容 OpenAPI 3.1 `examples` -> OpenAPI 3.0 `example`
    if "examples" in converted and isinstance(converted["examples"], list) and converted["examples"]:
        converted.setdefault("example", converted["examples"][0])
        converted.pop("examples", None)

    # 2. 兼容 `const` -> `enum`
    if "const" in converted:
        converted["enum"] = [converted.pop("const")]

    # 3. 兼容 Pydantic v2 生成的 `anyOf: [non_null_schema, {"type": "null"}]`
    any_of = converted.get("anyOf")
    if isinstance(any_of, list) and len(any_of) == 2:
        non_null = [s for s in any_of if not (isinstance(s, dict) and s == {"type": "null"})]
        if len(non_null) == 1 and isinstance(non_null[0], dict):
            primary = deepcopy(non_null[0])
            converted.pop("anyOf", None)
            # 保留外层字段说明与示例
            for meta_key in ("title", "description", "default", "example"):
                if meta_key in converted and meta_key not in primary:
                    primary[meta_key] = converted[meta_key]
            primary["nullable"] = True
            if is_property and primary.get("description"):
                primary.pop("title", None)
            return primary

    # 4. 兼容 `exclusiveMinimum` / `exclusiveMaximum` 为数值的场景（3.1 -> 3.0）
    if isinstance(converted.get("exclusiveMinimum"), (int, float)):
        converted["minimum"] = converted.pop("exclusiveMinimum")
        converted["exclusiveMinimum"] = True
    if isinstance(converted.get("exclusiveMaximum"), (int, float)):
        converted["maximum"] = converted.pop("exclusiveMaximum")
        converted["exclusiveMaximum"] = True

    # 5. 移除属性级已有中文 description 时的冗余自动英文 title，避免 Knife4j 拼接显示
    if is_property and converted.get("description"):
        converted.pop("title", None)

    return converted


def _collect_admin_operations(app: FastAPI) -> set[tuple[str, str]]:
    """扫描所有挂载了 `require_hr_admin` 依赖的 (path, method_lower) 集合。"""
    protected: set[tuple[str, str]] = set()
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        deps = [dep.call for dep in route.dependant.dependencies]
        if require_hr_admin in deps:
            for method in route.methods or set():
                protected.add((route.path, method.lower()))
    return protected


def _build_knife4j_openapi_schema(app: FastAPI) -> dict[str, Any]:
    """生成带 OpenAPI 3.0.3 兼容性标准化、BearerAuth 与 Knife4j x-openapi 增强配置的完整文档 Schema。"""
    if app.openapi_schema is not None:
        return app.openapi_schema

    raw_schema = get_openapi(
        title="智筛 HireJudge — 智能简历筛选与岗位匹配系统 API",
        version="2.0.0",
        description=_APP_OVERVIEW_DESCRIPTION,
        routes=app.routes,
        tags=API_TAGS_METADATA,
    )
    schema = _convert_schema_node_to_openapi30(raw_schema)
    schema["openapi"] = "3.0.3"
    schema.setdefault("info", {}).update(
        {
            "contact": {
                "name": "HireJudge 技术架构团队",
            },
            "license": {
                "name": "Internal Enterprise API License",
            },
        }
    )

    # 注册 ErrorResponse 公共错误模型与 BearerAuth 认证方案
    components = schema.setdefault("components", {})
    schemas = components.setdefault("schemas", {})
    schemas.setdefault(
        "ErrorResponse",
        {
            "title": "ErrorResponse",
            "type": "object",
            "required": ["detail", "code"],
            "description": "智筛统一业务异常响应信封",
            "properties": {
                "detail": {
                    "type": "string",
                    "description": "面向研发与前端展示的中文错误原因说明",
                    "example": "请先登录 HR 管理员账号（缺少有效 Bearer JWT 认证令牌）",
                },
                "code": {
                    "type": "string",
                    "description": "机器可识别的大写业务错误编码（详见左侧《错误码手册》）",
                    "example": "AUTH_REQUIRED",
                },
            },
        },
    )

    security_schemes = components.setdefault("securitySchemes", {})
    security_schemes["BearerAuth"] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": (
            "HR 管理员 HS256 JWT 访问令牌。请先调用 POST /api/v1/auth/login 获取 accessToken，"
            "再在 Knife4j「文档管理 -> 全局参数设置」中配置 Authorization: Bearer {token}、"
            "X-Role-Mode: hr_admin 与 X-Admin-Scope: true。"
        ),
    }

    # 自动为所有受 require_hr_admin 保护的接口挂载 BearerAuth 安全声明
    admin_ops = _collect_admin_operations(app)
    for path, path_item in schema.get("paths", {}).items():
        if not isinstance(path_item, dict):
            continue
        for method_lower, op in path_item.items():
            if not isinstance(op, dict):
                continue
            if (path, method_lower.lower()) in admin_ops:
                op.setdefault("security", [{"BearerAuth": []}])

    # 注入 Knife4j 4.5.0 官方增强扩展（中文设置 + 左侧自定义 Markdown 接口指南）
    schema["x-openapi"] = {
        "x-setting": _KNIFE4J_SETTINGS,
        "x-markdownFiles": _KNIFE4J_MARKDOWN_FILES,
    }

    app.openapi_schema = schema
    return app.openapi_schema


def mount_knife4j_docs(app: FastAPI, enabled: bool = True) -> None:
    """
    将 Knife4j 4.5.0 OpenAPI3 UI 及配套发现端点挂载到 FastAPI 应用。
    - enabled=True 时开放：/doc.html、/docs（重定向至 /doc.html）、/v3/api-docs/swagger-config、
      /v3/api-docs、/v3/api-docs/default、/openapi.json 以及 /webjars、/img 离线静态资源；
    - enabled=False（公网生产关闭文档模式）时不注册任何文档路由，杜绝接口结构裸奔。
    """
    if not enabled:
        return

    app.openapi = lambda: _build_knife4j_openapi_schema(app)  # type: ignore[method-assign]

    static_root = Path(__file__).resolve().parent.parent / "static" / "knife4j"
    doc_html_path = static_root / "doc.html"
    webjars_dir = static_root / "webjars"
    img_dir = static_root / "img"

    @app.get("/v3/api-docs/swagger-config", include_in_schema=False)
    async def knife4j_swagger_config() -> JSONResponse:
        """Knife4j 4.5.0 分组自动发现端点。"""
        return JSONResponse(
            content={
                "configUrl": "/v3/api-docs/swagger-config",
                "oauth2RedirectUrl": "/webjars/oauth/oauth2.html",
                "urls": [
                    {
                        "url": "/v3/api-docs/default",
                        "name": "智筛 HireJudge 全量接口 (v2.0)",
                    }
                ],
                "validatorUrl": "",
            }
        )

    @app.get("/v3/api-docs", include_in_schema=False)
    @app.get("/v3/api-docs/default", include_in_schema=False)
    @app.get("/openapi.json", include_in_schema=False)
    async def knife4j_openapi_json() -> JSONResponse:
        """输出标准化后的 OpenAPI 3.0.3 + Knife4j x-openapi 增强 Schema JSON。"""
        return JSONResponse(content=app.openapi())

    @app.get("/doc.html", include_in_schema=False)
    async def knife4j_doc_page() -> FileResponse:
        """Knife4j 4.5.0 主文档入口页面。"""
        return FileResponse(doc_html_path, media_type="text/html; charset=utf-8")

    @app.get("/docs", include_in_schema=False)
    async def redirect_legacy_docs_to_knife4j() -> RedirectResponse:
        """兼容原 Swagger /docs 入口，自动跳转至 Knife4j /doc.html。"""
        return RedirectResponse(url="/doc.html", status_code=307)

    favicon_path = img_dir / "icons" / "favicon-32x32.png"
    if favicon_path.exists():
        @app.get("/favicon.ico", include_in_schema=False)
        async def knife4j_favicon() -> FileResponse:
            """提供浏览器标签页图标，避免控制台出现 /favicon.ico 404。"""
            return FileResponse(favicon_path, media_type="image/png")

    if webjars_dir.exists():
        app.mount("/webjars", StaticFiles(directory=str(webjars_dir)), name="knife4j-webjars")
    if img_dir.exists():
        app.mount("/img", StaticFiles(directory=str(img_dir)), name="knife4j-img")
