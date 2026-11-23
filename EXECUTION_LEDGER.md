# 智筛 (HireJudge) 全栈 TDD 连续开发与验收执行台账

| 任务编号 | 任务名称 | 核心交付物 | TDD 测试文件 | 状态 |
| :---: | :--- | :--- | :--- | :---: |
| **Task 1** | Docker PostgreSQL 16 (`pgvector`) + Redis 7 + FastAPI/Vite 基线 | `docker-compose.yml` (`5433:5432`), `backend/db/schema.sql` (11 张表), `backend/api/jobs.py` | `tests/test_health_and_contracts.py` (`3 passed`) | **已完成 (GREEN)** |
| **Task 2** | 三级文档解析器 (`PyMuPDF -> pdfplumber -> RapidOCR`) 与 `500/100` 章节切片引擎 | `backend/pipeline/parser.py` | `tests/test_parser.py` (`5 passed`) | **已完成 (GREEN)** |
| **Task 3** | 双链路 6+1 PII 脱敏引擎、白名单护盾、人口学偏见清洗与 AES-GCM 隐私金库 | `backend/pipeline/pii_vault.py`, `backend/api/safety.py` | `tests/test_pii_vault.py` (`4 passed`) | **已完成 (GREEN)** |
| **Task 4** | 确定性证据核验器（`<4` 字符/伪造归零、`NONE <= 20`）、工龄区间并集、硬门槛 `<=50` 与三模型中位数仲裁 | `backend/pipeline/verifier.py`, `backend/pipeline/scoring.py` | `tests/test_verifier_and_scoring.py` (`6 passed`) | **已完成 (GREEN)** |
| **Task 5** | 512 维特征向量嵌入 (`embedder.py`) 与 LangGraph 四智能体状态图 (`Job -> Resume -> Matching -> Summary`) | `backend/pipeline/embedder.py`, `backend/agents/llm_client.py`, `job_agent.py`, `resume_agent.py`, `matching_agent.py`, `summary_agent.py`, `graph.py` | `tests/test_agents_and_graph.py` (`3 passed`) | **已完成 (GREEN)** |
| **Task 6** | 异步批处理流水线、隔离区不占号、`CAND-001` 连续编号与同人冲突决断 | `backend/pipeline/batch_runner.py` | `tests/test_batch_and_api_flow.py` (`2 passed`) | **已完成 (GREEN)** |
| **Task 7** | FastAPI 全量路由接线 (`/batches`, `/jobs/parse-jd`, `/safety-rules`, `/audit-logs`, `/eval/runs`) | `backend/api/batches.py`, `backend/api/jobs.py`, `backend/api/safety.py`, `backend/api/eval.py` | `tests/test_batch_and_api_flow.py` (`2 passed`) | **已完成 (GREEN)** |
| **Task 8** | 前端三大管理模态面板 (`JobCreateDialog`, 三标签页 `SafetySandboxDialog`, `EvalLabDialog`) | `frontend/src/components/workbench/JobCreateDialog.tsx`, `SafetySandboxDialog.tsx`, `EvalLabDialog.tsx` | `tsc -b && vite build` (`0 errors`) | **已完成 (GREEN)** |
| **Task 9** | Stage 7 `promptfoo` 九项量化门控评测套件 (`V1 -> V2 -> V3`) 与 `eval-report.md` | `eval/rubric-schema.json`, `eval/golden-dataset.jsonl`, `eval/promptfooconfig.yaml`, `eval/run_gates.py`, `backend/pipeline/eval_runner.py`, `eval-report.md` | `tests/test_eval_gates.py` (`1 passed`) | **已完成 (GREEN)** |
| **Task 10** | 前后端双守护进程联调与全链路端到端验收 (`127.0.0.1:8000` + `127.0.0.1:5173`) | FastAPI Daemon + Vite Daemon + PostgreSQL 16 + Redis 7 | 全量 `24 passed` + 实时 HTTP 端到端健康与业务探测 | **已完成 (GREEN)** |
