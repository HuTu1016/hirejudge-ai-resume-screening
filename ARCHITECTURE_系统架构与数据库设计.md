---
name: 智筛（HireJudge）— 智能简历筛选与岗位匹配系统架构脊梁
type: architecture-spine
purpose: build-substrate
altitude: system
paradigm: 前后端分离分层架构 + 管道过滤器（Pipes-and-Filters）确定性引擎 + LangGraph 四节点状态图
scope: 智筛（HireJudge）全栈系统（Vite/React 18 SPA 前端、Python 3.11+/FastAPI 后端、PostgreSQL+pgvector 11表持久化与 Redis 缓存加速、阿里云百炼异构三模型与 promptfoo 评测）
status: final
created: '2026-11-22'
updated: '2026-11-22'
binds:
  - FR-1
  - FR-2
  - FR-3
  - FR-4
  - FR-5
  - FR-6
  - FR-7
  - FR-8
  - FR-9
  - FR-10
  - FR-11
  - FR-12
  - FR-13
  - FR-14
  - FR-15
  - FR-16
  - GATE-1..GATE-9
sources:
  - E:/个人开发者Tools/docs/prd.md (v2.0)
  - E:/个人开发者Tools/_bmad-output/planning-artifacts/prds/prd-hirejudge-2026-11-15/addendum.md
  - E:/个人开发者Tools/docs/EXPERIENCE.md
  - E:/个人开发者Tools/docs/DESIGN.md
companions:
  - E:/谷佳雯毕设/backend/db/schema.sql
  - E:/谷佳雯毕设/docker-compose.yml
  - E:/谷佳雯毕设/backend/.env.example
---

# Architecture Spine — 智筛（HireJudge）系统架构与数据库设计

## Design Paradigm

采用 **前后端分离分层架构（Layered B/S）** 叠加 **管道过滤器（Pipes-and-Filters）确定性风控流水线** 与 **LangGraph 有向状态图**：

- **表现层（`frontend/`）**：纯客户端 SPA 工作台，无 SSR 状态；所有特权 UI 与敏感态通过纯内存 Zustand Store 与 React `key` 物理隔离。
- **接口与鉴权层（`backend/api/`）**：FastAPI 异步路由与 Pydantic v2 `to_camel` 序列化网关；统一拦截 `X-Role-Mode`、`X-View-Epoch` 与 `X-Admin-Scope`。
- **确定性风控管道层（`backend/pipeline/`）**：不依赖任何 LLM 的纯确定性模块（三级文档解析 → Presidio 双链路脱敏 → 词边界与逐字原文核验 → 四维加权与 Knockout 封顶 → 防注入 Excel 导出）。
- **智能体协同层（`backend/agents/`）**：LangGraph 4 节点状态图（`JobAgent` / `ResumeAgent` / `MatchingAgent` / `SummaryAgent`），仅负责语义拆解、定性判断与逐字引用摘录，严禁越权心算总分。
- **持久化与缓存层（`backend/db/`）**：PostgreSQL 16 + `pgvector` 为唯一持久化真相源（11 张物理表），Redis 为 Write-Through 热缓存加速层（无 Redis 自动回退 PostgreSQL）。

```mermaid
flowchart TD
    UI["frontend/ (React 18 + Vite 5 + Zustand + TanStack Query)"] -->|REST JSON + X-Role-Mode / X-View-Epoch| API["backend/api/ (FastAPI + Pydantic to_camel)"]
    API --> AUTH["backend/core/security.py (角色边界与审计拦截)"]
    API --> PIPE["backend/pipeline/ (三级解析 / Presidio AES-GCM / 确定性算分与核验)"]
    API --> CACHE["backend/db/cache.py (Redis Write-Through / PG Fallback)"]
    PIPE --> AGENTS["backend/agents/ (LangGraph 4节点 + 阿里云百炼三模型)"]
    PIPE --> DB["backend/db/ (PostgreSQL 16 + pgvector 11表)"]
    API --> DB
    CACHE -.->|热缓存命中/失效| REDIS[("Redis 7")]
    DB --> PG[("PostgreSQL 16 + pgvector")]
```

---

## Invariants & Rules

### AD-1 — 双链路隐私物理隔离与盲筛零泄露 [ADOPTED]
- **Binds:** `FR-1`, `FR-7`, `FR-9`, `FR-15`, `SM-1`
- **Prevents:** 原始 PII 误发外部大模型/向量库、盲筛接口返回明文、或前端切回盲筛后明文残留 DOM/存储。
- **Rule:**
  1. `resumes` 主表与 `resume_chunks` 向量表仅允许存储 `100%` 脱敏占位符全文与半掩码展示字段；6+1 身份 PII 明文仅允许经 `AES-GCM`（12 字节随机 Nonce + 16/32 字节 UTF-8 校验密钥）加密写入 `candidate_pii_vault`。
  2. 外部大模型 API 与嵌入模型入口函数仅接受 `sanitized_full_text`，严禁传入原始未脱敏文本或密文串。
  3. 前端切回 `interviewer_blind` 必须在 `< 200ms` 内执行四层物理销毁（中止 `AbortController`、递增 `viewEpoch`、释放 Blob URL 并清理敏感 Query 缓存、通过 `candidateId + role + viewEpoch` 复合 React `key` 强制卸载敏感 DOM 且仅留双白名单 `sessionStorage` 键）。

### AD-2 — 严禁大模型心算总分与逐字原文硬核验 [ADOPTED]
- **Binds:** `FR-10`, `FR-11`, `FR-12`, `GATE-1`, `GATE-2`
- **Prevents:** 大模型算术幻觉、虚构匹配技能、短词子串误杀（如 `"api"` 命中 `"capital"`）或总分与四维展示分不一致。
- **Rule:**
  1. LLM 仅输出结构化 JSON（`rubric-schema.json`）中的分项定性分与逐字引用 `evidence_quote`；最终 `ai_score` 100% 由 `backend/pipeline/scoring.py` 确定性加权计算。
  2. 后端对每条 `evidence_quote` 执行归一化（折叠空白、去标点、有效长度 `≥ 4`）原文子串校验，未命中强制清零并标记 `clearedByVerification = true`；`"NONE"` 强制钳位 `≤ 20.0`。
  3. 技能匹配统一使用符号安全词边界正则 `(?<![A-Za-z0-9_+#])` + 版本后缀映射 + 同义词表；可量化 Knockout 硬门槛 100% 由确定性代码裁决，未通过钳位 `ai_score ≤ 50.0` 且锁定 `不予推荐`。

### AD-3 — 异构三模型各维中位数共识与限流降级 [ADOPTED]
- **Binds:** `FR-12`, `GATE-4`, `GATE-5`
- **Prevents:** 单模型漂移、按总分取中位数导致与四维展示分不守恒、或单一第三方模型限流拖垮仲裁。
- **Rule:**
  1. 三模型模式并发调用 `qwen-plus`、`deepseek-v3`、`glm-5.2`，各自独立完成证据核验后，分别取四维中位数再按岗位权重确定性加权得出 `ai_score`。
  2. 极差 `> 12` 或存在 `强烈推荐` vs `不予推荐` 跨两档冲突时，置 `status_badge = 'model_divergence'`。
  3. 单次 LLM 调用硬超时 `10s`，最多 2 次指数退避（总上限 `30s`）；单模型配额受限时自动启用 `DASH_FALLBACK_MODEL` 替补；仍仅 2 模型成功时取两模型各维均值降级并标 `jury_status = 'partial'`。

### AD-4 — 前后端单向命名序列化契约（PostgreSQL `snake_case` ↔ JSON `camelCase`） [ADOPTED]
- **Binds:** `all`（全部 16 个 RESTful API 端点）
- **Prevents:** 前端 TypeScript（`camelCase`）与后端 Python/PostgreSQL（`snake_case`）字段名漂移引发联调静默失败。
- **Rule:**
  1. PostgreSQL 列名与 Python 内部变量严格使用 `snake_case`；
  2. 所有 FastAPI 请求/响应 Pydantic 模型必须继承统一基类 `CamelModel`（`model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)`），输出 JSON 100% 匹配 `frontend/src/types/hirejudge.ts`。

### AD-5 — 数据库自动生成生效分与乐观锁并发保护 [ADOPTED]
- **Binds:** `FR-4`, `FR-13`, `FR-14`
- **Prevents:** `override_score = 0` 被 falsy 逻辑吞掉、排序分与人工覆写不同步、或并发改分覆盖彼此草稿。
- **Rule:**
  1. `screenings.effective_score` 定义为 PostgreSQL 存储生成列 `GENERATED ALWAYS AS (COALESCE(override_score, ai_score)) STORED`，榜单排序索引直接建在 `(job_id, effective_score DESC, ai_score DESC)` 上；
  2. 所有前后端判空必须显式判断 `is not None` / `!== null && !== undefined`，合法接受 `0` 分；
  3. 人工校准接口基于 `screenings.version` 乐观锁更新，冲突时返回 `HTTP 409`，前端保留表单草稿不清空。

### AD-6 — 审计日志只增不改与反级联删除护栏 [ADOPTED]
- **Binds:** `FR-2`, `FR-9`, `FR-14`, `FR-15`, `SM-1`
- **Prevents:** 归档/删除岗位或简历时误删合规审计证据，或通过 SQL 篡改历史解敏/改分记录。
- **Rule:** `pii_audit_logs` 刻意不建立 `ON DELETE CASCADE` 外键，仅存冗余 `job_id` 与 `candidate_code`，并挂载数据库触发器 `trg_pii_audit_logs_immutable` 物理拒绝任何 `UPDATE` / `DELETE` 操作。

### AD-7 — 双层去重、异常单份隔离与连续候选人编号 [ADOPTED]
- **Binds:** `FR-5`, `FR-6`, `SM-3`
- **Prevents:** 单份损坏/加密 PDF 拖垮整批上传、并发重复上传产生脏数据、或无效文件占用 `CAND-001` 类连续编号造成断号。
- **Rule:**
  1. 批处理使用全局 `asyncio.Semaphore(BATCH_CONCURRENCY)` 控流，单文件独立 `try/except` 隔离；加密/损坏/非简历/OCR 不足 `<50` 有效字符文档统一落入 `quarantined_documents` 表，不写入 `resumes`。
  2. 仅有效非重复简历在入库事务中调用 `next_candidate_code(job_id)` 原子获取连续编号。
  3. `resumes` 通过 `UNIQUE(job_id, content_hash)` 拦截完全重复提交；命中 `candidate_identity_hash` 但 `content_hash` 不同时置队列状态为 `person_conflict` 交由 HR 裁决。

### AD-8 — PostgreSQL 真相源 + Redis Write-Through 优雅降级 [ADOPTED]
- **Binds:** `FR-2`, `FR-4`, `FR-5`, `NFR-4`
- **Prevents:** Redis 宕机导致任务进度丢失，或无 Redis 的单机演示环境无法启动。
- **Rule:**
  1. `jobs` 结构化配置与 `batch_task_items` 进度变更均同步落库 PostgreSQL 并 Write-Through 刷新 Redis（`hirejudge:job:<jobId>:profile` TTL `3600s`；`hirejudge:batch:<batchId>:status` TTL `1800s`）；
  2. `CacheClient` 在 `REDIS_URL` 不可达时自动无感降级为 PostgreSQL 直查，不抛 `500` 异常。

### AD-9 — FastAPI `lifespan` 后台非阻塞模型预热 [ADOPTED]
- **Binds:** `GATE-9`, `NFR-2`
- **Prevents:** 首份简历冷启动加载本地 `BAAI/bge-small-zh-v1.5` 与 `RapidOCR` 导致超时，或同步加载阻塞端口监听。
- **Rule:** 在 FastAPI `lifespan` 启动阶段通过 `asyncio.create_task` 将模型加载调度至后台线程池执行，服务即刻响应 `/health` 与列表接口。

### AD-10 — 零 Mock 原则与防公式注入导出 [ADOPTED]
- **Binds:** `FR-15`, `§7.3`
- **Prevents:** 后端断连时前端伪造假候选人误导评审，或 Excel 导出触发客户端 CSV/公式注入攻击。
- **Rule:** 前端任何接口错误均展示真实断连/重试态，严禁静态 Mock 候选人回退；后端 Excel 导出对所有 `= / + / - / @ / \t / \r` 开头单元格强制前置单引号 `'` 转义，且永久禁止批量导出 18 位身份证号。

---

## Consistency Conventions

| 关注维度 | 强约束规范 |
| :--- | :--- |
| **命名规范** | DB 表/列与 Python 代码 `snake_case`；API JSON 与 TypeScript `camelCase`；前端组件 `PascalCase.tsx`；自定义 Hook `use-*.ts` |
| **主键与时间格式** | 业务表主键统一 `UUID`（`gen_random_uuid()`），审计表主键 `BIGSERIAL`；时间戳统一 `TIMESTAMPTZ`（ISO-8601 UTC/东八区序列化） |
| **错误信封与状态码** | 统一 `{"detail": "中文可读说明", "code": "ERROR_CODE"}`：`403` 越权、`404` 岗位/候选人不存在、`409` 并发修改/任务互斥、`422` 权重/白名单/格式校验失败 |
| **鉴权与视角防串扰** | 请求必带 `X-Role-Mode` 与 `X-View-Epoch`；管理员写/解敏接口必带 `X-Admin-Scope: true` |
| **UI 样式与图标** | 100% 消费 `tokens.css` Tier 2 语义变量，零 `#hex`/`rgba` 硬编码，纯 `lucide-react`（`strokeWidth={1.75}`），零系统 Emoji |

---

## Stack

| 组件 / 层次 | 锁定版本 / 选型 |
| :--- | :--- |
| **前端核心** | React `18.3.1` + TypeScript `5.6.3` + Vite `5.4.11` |
| **前端样式与组件** | Tailwind CSS `3.4.15` + Radix UI (`dialog`/`popover`/`tooltip`) + `lucide-react` `0.460.0` |
| **前端状态与列表** | Zustand `5.1.0`（禁 `persist`）+ TanStack Query `5.107.1` + `@tanstack/react-virtual` `3.14.26` |
| **后端运行时与框架** | Python `3.11+` + FastAPI + Uvicorn + Pydantic v2 |
| **智能体与大模型** | LangGraph（4 节点）+ 阿里云百炼 OpenAI 兼容端点（`qwen-plus` / `deepseek-v3` / `glm-5.2`） |
| **解析、脱敏与向量** | `PyMuPDF` + `pdfplumber` + `RapidOCR` + `python-docx`；Microsoft Presidio + `cryptography` (AES-GCM)；`BAAI/bge-small-zh-v1.5` (512d) |
| **存储与缓存** | PostgreSQL `16` + `pgvector` (`pgvector/pgvector:pg16`) + Redis `7` (`redis:7-alpine`) |
| **自动化回归评测** | `promptfoo` + `pytest` + `scipy.stats.spearmanr` |

---

## Structural Seed

### 1. 11 表实体关系图（ER Diagram — 可直接用于毕业论文数据库设计章节）

```mermaid
erDiagram
    jobs ||--o{ resumes : "1:N 拥有脱敏简历"
    jobs ||--o{ screenings : "1:N 产生评估记录"
    jobs ||--o{ background_tasks : "1:N 发起异步任务"
    jobs ||--o{ quarantined_documents : "1:N 隔离异常文档"

    resumes ||--o{ candidate_pii_vault : "1:N 物理隔离AES-GCM金库"
    resumes ||--o{ resume_chunks : "1:N 切分512维向量片段"
    resumes ||--|| screenings : "1:1 对应评估与人工覆写"

    background_tasks ||--o{ batch_task_items : "1:N 追踪单文件微阶段"
    resumes |o--o{ batch_task_items : "冲突目标/结果关联"

    jobs {
        uuid id PK
        varchar title
        jsonb structured_criteria
        jsonb hard_filters
        jsonb scoring_weights
        jsonb redline_keywords
        boolean vector_degraded
        varchar status
        int next_candidate_seq
    }

    resumes {
        uuid id PK
        uuid job_id FK
        varchar candidate_code UK
        char content_hash UK
        char candidate_identity_hash
        varchar school_plaintext
        text sanitized_full_text
        jsonb sanitized_sections
        jsonb extracted_data
        numeric total_years
    }

    candidate_pii_vault {
        uuid id PK
        uuid resume_id FK
        varchar placeholder UK
        varchar entity_type
        boolean is_primary_contact
        bytea nonce
        bytea ciphertext
        char value_hash
    }

    resume_chunks {
        uuid id PK
        uuid resume_id FK
        int chunk_index UK
        int page_number
        varchar section_type
        text chunk_text
        int char_start
        int char_end
        vector embedding
    }

    screenings {
        uuid id PK
        uuid resume_id FK
        uuid job_id FK
        varchar model_mode
        boolean knockout_failed
        boolean has_prompt_injection
        numeric ai_score
        numeric override_score
        numeric effective_score
        varchar tier
        varchar status_badge
        jsonb dimension_scores
        jsonb model_disagreements
        int version
    }

    background_tasks {
        uuid id PK
        uuid job_id FK
        varchar task_type
        varchar status
        int total_items
        int done_items
    }

    batch_task_items {
        uuid id PK
        uuid batch_id FK
        uuid job_id FK
        varchar display_code
        varchar stage
        int progress
        uuid conflict_target_candidate_id FK
        uuid result_resume_id FK
    }

    quarantined_documents {
        uuid id PK
        uuid job_id FK
        varchar masked_filename
        varchar reason_code
        text reason_text
        boolean resolved
    }

    privacy_mask_rules {
        uuid id PK
        varchar rule_track
        varchar keyword UK
        boolean enabled
    }

    pii_audit_logs {
        bigserial id PK
        uuid job_id
        varchar candidate_code
        varchar action
        varchar role_mode
        text reason
        jsonb details
    }

    eval_runs {
        uuid id PK
        varchar prompt_version
        jsonb gate_results
        boolean overall_passed
    }
```

### 2. 推荐统一工程目录树（`E:\谷佳雯毕设\`）

```text
E:\谷佳雯毕设\
├── docker-compose.yml            # 一键启动 PostgreSQL 16 (pgvector) + Redis 7
├── PRD_智筛HireJudge_v2.0.md      # 单一需求与前后端接口契约基准
├── ARCHITECTURE_系统架构与数据库设计.md
├── frontend/                     # 已完工 Vite + React 18 + Tailwind + shadcn/ui 工作台
│   └── src/
├── backend/                      # 下一步搭建的 FastAPI + LangGraph 后端工程
│   ├── .env.example
│   ├── pyproject.toml
│   ├── main.py                   # FastAPI 入口 + lifespan 异步预热 + 全局中间件
│   ├── core/                     # config.py / security.py / exceptions.py
│   ├── db/
│   │   ├── schema.sql            # 已就绪 11 表物理建表与索引/触发器脚本
│   │   ├── session.py            # asyncpg / SQLAlchemy 2.0 异步会话
│   │   └── cache.py              # Redis Write-Through + 无感降级 PG 适配器
│   ├── schemas/                  # Pydantic v2 CamelModel 请求/响应契约
│   ├── api/                      # jobs.py / candidates.py / batches.py / safety.py / eval.py
│   ├── pipeline/                 # parser.py / pii_vault.py / scoring.py / verifier.py / exporter.py
│   ├── agents/                   # graph.py / job_agent.py / resume_agent.py / matching_agent.py / summary_agent.py
│   └── tests/                    # pytest 确定性单元测试（TDD）
└── eval/                         # 阶段 7 promptfoo 评测配置、rubric-schema.json 与黄金测试集
```

---

## Capability → Architecture Map

| 能力域 / FR | 落地模块位置 | 受控不变量 |
| :--- | :--- | :--- |
| 双视角切换与 `<200ms` 销毁 (`FR-1`) | `frontend/src/stores/workbench-store.ts` + `backend/core/security.py` | `AD-1`, `AD-4` |
| 岗位库、JD 拆解与重算 (`FR-2~4`) | `backend/api/jobs.py` + `agents/job_agent.py` + `db/cache.py` | `AD-4`, `AD-6`, `AD-8` |
| 批量上传、三级解析与隔离 (`FR-5~6`) | `frontend/src/utils/file-precheck.ts` + `backend/pipeline/parser.py` + `api/batches.py` | `AD-7`, `AD-8`, `AD-9` |
| 6+1 PII 脱敏、沙盒与解敏 (`FR-7~9`) | `backend/pipeline/pii_vault.py` + `api/safety.py` + `candidate_pii_vault` / `pii_audit_logs` | `AD-1`, `AD-6` |
| 确定性算分、防幻觉与三模型 (`FR-10~12`) | `backend/pipeline/scoring.py` + `verifier.py` + `agents/matching_agent.py` | `AD-2`, `AD-3`, `AD-5` |
| 看板、核验抽屉、覆写与导出 (`FR-13~15`) | `frontend/src/components/workbench/*` + `backend/api/candidates.py` + `pipeline/exporter.py` | `AD-4`, `AD-5`, `AD-10` |
| 评测实验室与 9 项门控 (`FR-16`, `GATE-1~9`) | `eval/` + `eval_runs` 表 + `backend/api/eval.py` | `AD-2`, `AD-3` |

---

## Deferred

- **多租户与企业 SSO / RBAC 登录体系**：MVP 明确以顶栏双视角状态机 + `X-Role-Mode`/`X-Admin-Scope` 满足毕业设计与中小团队演示，生产多租户留待后续挂载 OAuth2/JWT 令牌中间件。
- **独立对象存储（MinIO / OSS）**：当前原始上传文件保存在后端受控本地目录（`stored_file_path`），隔离或重筛完成后可按策略清理，暂不引入外部对象存储运维成本。
- **跨节点分布式消息队列（Celery / RabbitMQ）**：当前单机并发批处理通过进程内 `asyncio.Semaphore` + PostgreSQL `background_tasks` + Redis 进度缓存即可完整闭环且无额外部署复杂度。
