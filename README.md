# 智筛 (HireJudge) — 基于大模型多智能体的智能简历筛选与岗位匹配系统

**智筛 (HireJudge)** 是一套面向企业招聘与盲筛评估场景的全栈 AI 智能体简历筛选系统，采用 **React 18 + TypeScript + Tailwind CSS** 高密度三栏工作台前端与 **FastAPI + LangGraph 四智能体 + PostgreSQL 16 (`pgvector`) + Redis 7** 后端架构构建。

---

## 一、核心架构与技术特性

1. **三级文档解析与 `500/100` 章节感知切片 ([backend/pipeline/parser.py](./backend/pipeline/parser.py))**：
   - 支持 `.pdf`（`PyMuPDF -> pdfplumber -> RapidOCR` 15页/20s硬超时三级回退）、`.docx`（跨行/跨列合并单元格 `<w:tc>` 物理去重与页眉提取）、`.txt`（`UTF-8 / GB18030 / UTF-16` 自适应解码）。
   - 无效、加密或乱码文件自动移入**异常文档隔离区 (`quarantined_documents`)**，绝不占用 `CAND-001` 连续编号。
2. **双链路 6+1 隐私脱敏与 AES-GCM 物理隔离金库 ([backend/pipeline/pii_vault.py](./backend/pipeline/pii_vault.py))**：
   - 自动剥离候选人姓名、手机号、邮箱、身份证号、微信号、QQ号、个人主页及人口学显式偏见词（性别、年龄、婚育状况），使用 **AES-GCM（12字节随机 Nonce）** 加密存入 `candidate_pii_vault`。
   - **100% 明文保留**毕业院校、所学专业、最高学历及通用技术官方文档链接。
   - 严格区分候选人主身份 (`is_primary_contact=True`) 与简历正文中的导师/证明人姓名 (`is_primary_contact=False`)。
3. **LangGraph 四智能体协同与确定性证据核验 ([backend/agents/graph.py](./backend/agents/graph.py), [backend/pipeline/verifier.py](./backend/pipeline/verifier.py))**：
   - `JobAgent -> ResumeAgent -> MatchingAgent -> SummaryAgent` 四节点状态图编排。
   - **反幻觉证据核验**：AI 输出的每一条证据引用必须在脱敏原文中真实存在且有效字符 `>=4`，伪造引用自动归零并标红；重叠工作经历采用时间轴区间并集（Interval Union）去重计算工龄。
   - **硬门槛与防越狱安全锁**：触发一票否决硬门槛总分强制封顶 `<=50` 分；检测到提示词越狱注入指令时自动剥离载荷并将高分候选人强制锁定为「建议复核」。
4. **三模型盲评中位数仲裁与不可篡改合规审计 ([backend/pipeline/scoring.py](./backend/pipeline/scoring.py), [backend/db/schema.sql](./backend/db/schema.sql))**：
   - 支持 `qwen-plus` / `deepseek-v3` / `glm-5` 三模型交叉盲评中位数仲裁，极差 `>12` 分自动挂载分歧预警徽章。
   - 按需解锁联系方式、人工校准改分、解敏导出 Excel 均写入 PostgreSQL 内核级触发器保护的只追加不可篡改审计表 (`pii_audit_logs`)。

---

## 二、目录结构

```text
├── backend/                  # FastAPI + LangGraph + asyncpg + pgvector 后端工程
│   ├── agents/               # JobAgent / ResumeAgent / MatchingAgent / SummaryAgent / LangGraph
│   ├── api/                  # REST API 路由 (/jobs, /batches, /candidates, /safety-rules, /eval)
│   ├── core/                 # 配置、AES-GCM 加解密、RBAC 盲筛/管理员双视角权限守卫
│   ├── db/                   # PostgreSQL 16 + pgvector 11张表 DDL schema.sql 与 Redis 缓存层
│   ├── pipeline/             # 三级文档解析、6+1 PII 金库、确定性证据核验、计分与批处理引擎
│   └── tests/                # 40项全栈单元、契约与深度边缘场景自动化测试套件 (pytest)
├── frontend/                 # React 18 + TypeScript + Vite + Tailwind CSS + Zustand 三栏工作台
│   └── src/
│       ├── api/              # 前后端类型安全 API 客户端 (携带 X-Role-Mode / X-View-Epoch)
│       ├── components/       # 三栏工作台、80vw 双栏证据核验抽屉、灵动岛队列与三大管理模态面板
│       └── stores/           # 纯内存状态树与 <200ms 切回盲筛四层敏感数据销毁协议
├── eval/                     # Stage 7 promptfoo 九项量化门控评测套件与黄金基准数据集
├── docker-compose.yml        # PostgreSQL 16 (pgvector) + Redis 7 容器编排
├── PRD_智筛HireJudge_v2.0.md # 产品需求文档 (v2.0)
├── ARCHITECTURE_系统架构与数据库设计.md
└── TEST_CASES_智筛HireJudge_全量测试用例与验证结果.md
```

---

## 三、快速启动指南

### 1. 启动 PostgreSQL 16 (`pgvector`) 与 Redis 7 容器
```bash
docker compose up -d
```

### 2. 启动 FastAPI 后端 (`127.0.0.1:8000`)
```bash
cd backend
cp .env.example .env
uv sync
uv run uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. 启动 React 18 前端工作台 (`127.0.0.1:5173`)
```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

### 4. 运行全量自动化测试套件与九项门控评测
```bash
cd backend
uv run pytest -v
uv run python ../eval/run_gates.py
```
