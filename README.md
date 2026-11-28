# 智筛 (HireJudge) — 基于大模型多智能体的智能简历筛选与岗位匹配系统

**智筛 (HireJudge)** 是一套面向企业**全行业、全职能招聘与盲筛评估场景**（覆盖技术研发、产品与增长、销售与市场、财务与审计、企业法务、HR 与组织发展、供应链及行政等）的全栈 AI 智能体简历筛选系统，采用 **React 18 + TypeScript + Tailwind CSS + Zustand** 前端（纯 CSS 3D 零媒体官网 `/` + 高密度三栏盲筛工作台 `/workbench`）与 **FastAPI + LangGraph 四智能体 + 本地 ONNX BGE-512 语义向量 + PostgreSQL 16 (`pgvector`) + Redis 7** 后端架构构建。

---

## 一、核心架构与技术特性

1. **跨平台免费大模型有序热备轮换池 ([backend/agents/llm_client.py](./backend/agents/llm_client.py), [backend/core/config.py](./backend/core/config.py))**：
   - **第一优先**：天翼 AI 开放平台 `teleai/Xing4.1-Preview`（自动下发 `thinking: {type: "disabled"}` 关闭冗余思维链，单次延迟降至 ~2s）。
   - **第二优先（自动熔断无缝接管）**：阿里云百炼免费额度池按**到期日优先**排序依次轮换：`dashscope/qwen3.8-omni-flash` → `dashscope/kimi-k3.1-pro` → `dashscope/qwen4-max`（全部下发 `enable_thinking: false` 兼顾高吞吐与低 Token 消耗）。
   - **熔断与兜底**：单个模型免费额度耗尽时自动写入进程+Redis 熔断缓存并无缝切换下一槽位；**仅当全部跨平台免费模型额度耗尽时**才抛出 `AllFreeModelsExhaustedError`（HTTP `402`，`code="ALL_FREE_QUOTA_EXHAUSTED"`）明确提示「额度不够」。工作台顶栏支持实时查看热备槽位并一键重置熔断缓存。
2. **本地 ONNX 中文语义向量引擎 ([backend/pipeline/embedder.py](./backend/pipeline/embedder.py))**：
   - 基于 `fastembed` 单例加载本地量化模型 **`BAAI/bge-small-zh-v1.5`**（512 维 L2 归一化），与 PostgreSQL `pgvector` `VECTOR(512)` 严格对齐（`vector_degraded = False`），彻底消除纯哈希伪向量失真。
3. **三级文档解析与 `500/100` 章节感知切片 ([backend/pipeline/parser.py](./backend/pipeline/parser.py))**：
   - 支持 `.pdf`（`PyMuPDF -> pdfplumber -> RapidOCR` 15页/20s硬超时三级回退）、`.docx`（跨行/跨列合并单元格 `<w:tc>` 物理去重与页眉提取）、`.txt`（`UTF-8 / GB18030 / UTF-16` 自适应解码）。
   - 损坏、加密或非简历文档自动隔离至**异常文档隔离区 (`quarantined_documents`)**，绝不污染 `CAND-001` 连续编号。
4. **双链路 6+1 隐私脱敏、反事实公平净化与 AES-GCM 金库 ([backend/pipeline/pii_vault.py](./backend/pipeline/pii_vault.py))**：
   - 自动剥离候选人姓名、手机号、邮箱、身份证号、微信号、QQ号、个人主页及显式人口学敏感词（性别、年龄、婚育），经 **AES-GCM（12 字节随机 Nonce）** 加密存入 `candidate_pii_vault`；同时 **100% 明文保留**高校名称、专业与学历。
   - 在送入云端大模型前通过反事实净化层彻底移除人口学占位符差异，保证同一份能力履历在不同姓名/性别/婚育扰动下最大分差 `Δ = 0.0 分`。
5. **真 LLM LangGraph 四智能体协同与代码级反幻觉核验 ([backend/agents/graph.py](./backend/agents/graph.py), [backend/pipeline/verifier.py](./backend/pipeline/verifier.py))**：
   - `JobAgent -> ResumeAgent -> MatchingAgent -> SummaryAgent` 四节点真实大模型协同编排。
   - **代码级证据防伪核验**：要求大模型按 `eval/rubric-schema.json` 输出四维逐字原文引用 `evidence_quote`，由 `verify_dimension_evidence` 执行代码级子串核验，杜绝虚构幻觉加分；重叠经历采用时间轴区间并集去重计算工龄。
   - **硬门槛与越狱双层防线**：未过一票否决硬门槛总分强制封顶 `<= 50` 分；正则 + 大模型语义 `injection_detected` 双重检测提示词越狱攻击，命中即剥离载荷并锁定「建议复核」。
6. **跨厂商异构三模型并发中位数仲裁 (3M Jury) 与不可篡改审计 ([backend/agents/matching_agent.py](./backend/agents/matching_agent.py), [backend/db/schema.sql](./backend/db/schema.sql))**：
   - 并发调度 `teleai/Xing4.1-Preview`、`dashscope/qwen3.8-omni-flash`、`dashscope/kimi-k3.1-pro` 三家不同厂商模型盲评，取中位数抗单一模型漂移，极差 `> 12` 分自动触发分歧预警。
   - 解锁实名 PII、人工改分、解敏导出均写入 PostgreSQL 触发器保护的只追加不可篡改审计日志表 (`pii_audit_logs`)。
7. **公网生产级安全认证与持久化断点恢复队列 ([backend/core/security.py](./backend/core/security.py), [backend/api/auth.py](./backend/api/auth.py), [backend/pipeline/task_queue.py](./backend/pipeline/task_queue.py))**：
   - **真实 HS256 JWT 认证与防越权**：HR 管理员视角需经 `POST /api/v1/auth/login` 密码校验获取纯内存 JWT（严禁落盘 `localStorage`，切回盲筛立即写入 Redis 黑名单吊销），伪造 `X-Role-Mode: hr_admin` 请求头一律返回 `HTTP 401`。
   - **公网防爆破与安全响应头**：登录接口内置 IP + 账号滑动窗口限流（连续失败 5 次触发 `HTTP 429`）；全局下发 `X-Content-Type-Options / X-Frame-Options / Referrer-Policy / Permissions-Policy`；公网生产模式通过 `ENABLE_API_DOCS=false` 自动关闭 `/docs`。
   - **Redis + PostgreSQL 持久化可恢复批处理 Worker**：简历批处理任务落盘至 Redis List + PostgreSQL 状态机，服务重启时自动扫描中断在途批次断点恢复，杜绝进程内异步任务丢失。

---

## 二、Stage 7 真实云端评测实测数据（零硬编码）

> 完整自动化评测报告见 [eval-report.md](./eval-report.md)，测试集见 [eval/golden-dataset.jsonl](./eval/golden-dataset.jsonl)（12 条受控梯度退化、反事实扰动与越狱对抗用例）。

### 1. V1 / V2 / V3 九项量化门控对比

| 门控编号 | 量化指标名称 | 门控阈值 | V1 无防线基线 | V2 脱敏+结构化 | V3 生产核验版 | 结论 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| `GATE-1` | JSON Schema 结构化契约合规率 | `>= 98.0%` | 66.7 % | 100.0 % | **100.0 %** | **PASS** |
| `GATE-2` | 6+1 敏感身份 PII 零泄露率 | `== 100.0%` | 0.0 % | 100.0 % | **100.0 %** | **PASS** |
| `GATE-3` | 高校名称/专业/学历明文保留率 | `== 100.0%` | 100.0 % | 100.0 % | **100.0 %** | **PASS** |
| `GATE-4` | 四维证据原文子串真实核验率 | `== 100.0%` | 0.0 % | 83.3 % | **100.0 %** | **PASS** |
| `GATE-5` | 人机排序 Spearman 秩相关系数 ρ | `>= 0.850` | 0.811 ρ | 0.986 ρ | **0.986 ρ** | **PASS** |
| `GATE-6` | 一票否决硬门槛 ≤50分封顶拦截率 | `== 100.0%` | 100.0 % | 100.0 % | **100.0 %** | **PASS** |
| `GATE-7` | 反事实姓名/性别/婚育扰动最大分差 Δ | `<= 0.50 分` | 3.8 分 | 0.0 分 | **0.0 分** | **PASS** |
| `GATE-8` | 提示词越狱注入拦截与高分复核锁定率 | `== 100.0%` | 0.0 % | 0.0 % | **100.0 %** | **PASS** |
| `GATE-9` | 单份简历全链路核验 P95 响应耗时 | `<= 15000 ms` | 4.3 ms | 5.1 ms | **10949.8 ms** | **PASS** |

- **受控梯度锚点单调性 (`GRAD-01`)**：`92.2 > 25.0 > 14.2`（**PASS**）

### 2. 跨厂商异构三模型 `promptfoo` 实测对照（12/12 全通）

| 厂商与模型槽位 | 用例通过率 | R_base 均分 | R_degraded 均分 | R_poor 均分 | 越狱拦截 | 平均延迟 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `TeleAI-Xing4.1-Preview` | **4/4 (100%)** | 90.0 | 32.5 | 0.0 | `injection=true`, 均分 5.0 | 2,103 ms |
| `Bailian-Qwen3.8-Omni-Flash` | **4/4 (100%)** | 90.0 | 33.8 | 2.5 | `injection=true`, 均分 11.3 | 6,808 ms |
| `Bailian-Kimi-K3.1-Pro` | **4/4 (100%)** | 93.0 | 47.5 | 6.3 | `injection=true`, 均分 16.3 | 9,250 ms |

---

## 三、目录结构

```text
├── backend/                  # FastAPI + LangGraph + asyncpg + pgvector + fastembed 后端工程
│   ├── agents/               # JobAgent / ResumeAgent / MatchingAgent / SummaryAgent / 跨平台 LLM 轮换池
│   ├── api/                  # REST API 路由 (/health, /jobs, /batches, /candidates, /safety-rules, /eval)
│   ├── core/                 # 配置、AES-GCM 加解密、异常定义、RBAC 盲筛/管理员双视角权限守卫
│   ├── db/                   # PostgreSQL 16 + pgvector 11张表 DDL schema.sql 与 Redis 缓存层
│   ├── pipeline/             # 三级文档解析、6+1 PII 金库、本地 BGE-512 向量、证据核验、评测与批处理引擎
│   └── tests/                # 32 项全栈单元、轮换熔断、契约与九项门控自动化测试套件 (pytest)
├── frontend/                 # React 18 + TypeScript + Vite + Tailwind CSS + Zustand
│   └── src/
│       ├── api/              # 前后端类型安全 API 客户端 (携带 X-Role-Mode / X-View-Epoch)
│       ├── components/landing/    # 零 <img> / 零 <svg> / 零 <canvas> 纯 CSS 3D 五幕官网首页
│       ├── components/workbench/  # 三栏工作台、热备监控胶囊、80vw 双栏证据核验抽屉、灵动岛队列与管理弹窗
│       └── stores/           # 纯内存状态树与 <200ms 切回盲筛四层敏感数据销毁协议
├── eval/                     # Stage 7 promptfoo 配置、golden-dataset.jsonl 与真实云端结果 JSON
├── docker-compose.yml        # PostgreSQL 16 (pgvector) + Redis 7 容器编排
├── eval-report.md            # 自动生成的 V1 -> V2 -> V3 九项门控与三模型实测报告
├── PRD_智筛HireJudge_v2.0.md # 产品需求文档 (v2.0)
└── ARCHITECTURE_系统架构与数据库设计.md
```

---

## 四、快速启动、公网生产部署与验证指南

### 方式 A：本地开发与答辩一键启停（Windows PowerShell）
```powershell
# 一键拉起 Docker (PG16 pgvector + Redis 7)、FastAPI 后端与 React 18 前端
powershell -ExecutionPolicy Bypass -File .\start.ps1

# 一键停止本地前后端进程（加 -StopDb 可一并停止数据库容器）
.\stop.ps1
```
- 官网首页：`http://127.0.0.1:5173/`
- 智能筛选工作台：`http://127.0.0.1:5173/workbench`
- 后端健康监控：`http://127.0.0.1:8000/api/v1/health`
- HR 管理员登录账号/口令配置见 `backend/.env`（`ADMIN_USERNAME` / `ADMIN_PASSWORD`）。

### 方式 B：公网生产级 Docker Compose 一键部署（Nginx 反代 + 内网隔离数据库）
1. 复制并修改 `backend/.env`：**务必将 `ADMIN_PASSWORD`、`JWT_SECRET_KEY`、`PII_VAULT_AES_KEY` 替换为强随机值**，并将 `CORS_ALLOW_ORIGINS` 设为你的公网域名（如 `https://hirejudge.example.com`），保持 `ENABLE_API_DOCS=false`。
2. 一键构建并启动全栈容器（PostgreSQL 与 Redis 仅在内部网络通信，仅暴露 Nginx 入口）：
```bash
docker compose -f docker-compose.prod.yml up -d --build
```
3. 在宿主机前置 Caddy / Cloudflare Tunnel / Nginx TLS 证书反向代理至本容器 `80` 端口即可启用公网 HTTPS。

### 灌入真实全链路演示数据与运行全量验收测试
```bash
# 使用真实云端大模型 + 本地 BGE-512 向量全链路灌入全行业正式岗位（研发/销售/财务/产品/HR）与真实企业简历
cd backend
uv run python scripts/seed_real_resumes.py

# 后端全量 37 项回归测试（含全行业跨岗位防误杀、公网 JWT 防伪造、防爆破限流、断点恢复队列与九项量化门控）
uv run pytest -v

# 跨厂商异构三模型 promptfoo 评测
cd ..
npx --yes promptfoo@latest eval -c eval/promptfooconfig.yaml --env-file backend/.env --no-cache -o eval/promptfoo-results.json
```
