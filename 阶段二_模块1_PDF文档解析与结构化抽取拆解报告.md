# 模块1：PDF文档解析与结构化抽取 深度源码拆解报告

> 本报告面向毕业设计《基于大模型智能体的智能简历筛选与岗位匹配系统》第二阶段定点源码拆解任务（M1），聚焦 **HireLens**、**Multi-agent-ai-recruitment-platform** 与 **HiringLensAI** 三个参考工程在文档解析、文本清洗、动态/Pydantic 结构化抽取、批量流水线异常隔离及 RAG 文本分块方面的真实实现机制、数据契约与缺陷边界，并给出面向中英文混合简历系统的融合设计方案。

---

## 1. 源码文件清单与职责矩阵

### 1.1 必读核心源码清单

| 所属工程 | 文件路径 | 行号范围 | 核心符号 / 类 / 函数 | 模块职责 |
| :--- | :--- | :--- | :--- | :--- |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\parsers\pdf_parser.py` | L1-L62 | `parse_pdf(file_bytes: bytes) -> str` | PDF 两阶段回退解析（`pdfplumber` → `PyMuPDF/fitz`）、扫描件最小字符阈值拦截与文本清洗入口 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\parsers\docx_parser.py` | L1-L74 | `parse_docx(file_bytes: bytes) -> str` | DOCX 两阶段回退解析（`python-docx` 段落+表格 → `mammoth`）、损坏包异常转换与空文档拦截 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\parsers\text_cleaner.py` | L1-L26 | `clean_text(text: str) -> str` | 正则去空字节、换行符标准化、多余空行与水平空白折叠 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\services\llm\extractor.py` | L1-L100 | `_slugify_field_key`、`_normalize_field`、`build_extraction_prompt`、`extract_fields` | 基于数据库配置字段动态构造抽取 Prompt、强 `null` 防幻觉约束与缺失字段后置补全 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\services\llm\client.py` | L1-L100 | `call_gemini(prompt: str, max_tokens: int = 1500) -> dict` | Gemini SDK 异步封装、原生 `application/json` 模式、代码围栏剥离及 503 瞬态线性退避重试 |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\services\resume_batch_processor.py` | L1-L107 | `ResumeBatchProcessor`、`process_folder` | 文件夹级 PDF 简历同步串行批处理流水线（依次驱动 6 个 Agent，无异常隔离与任务队列） |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\tools\pdf_reader.py` | L1-L18 | `read_pdf(file_path: str) -> str` | 基于 `PyMuPDF(fitz)` 的单层 PDF 文本读取工具 |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\parsers\resume_parser.py` | L1-L98 | `ResumeParser`、`parse`、`extract_name`、`extract_email`、`extract_phone`、`extract_skills` | 纯正则与硬编码 21 词子串匹配的简历解析器，输出部分填充的 `CandidateProfile` |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\schemas\candidate.py` | L1-L28 | `Education`、`Experience`、`Project`、`CandidateProfile` | 候选人结构化信息 Pydantic 模型定义 |
| **HiringLensAI** | `E:\个人开发者Tools\grad-project-targets\HiringLensAI\src\resume\loader.py` | L1-L14 | `load_resume(path)` | 基于 `PyPDFLoader` 的按页加载器，注入 `file_name`、`candidate`、`page_number` 元数据 |
| **HiringLensAI** | `E:\个人开发者Tools\grad-project-targets\HiringLensAI\src\resume\chunker.py` | L1-L45 | `detect_section_type`、`chunk_documents` | 基于 `RecursiveCharacterTextSplitter(1000, 200)` 的分块器与英文关键词章节分类 |

### 1.2 直接关联上下游与契约文件（辅助核验）

| 所属工程 | 文件路径 | 行号范围 | 核心符号 | 关联作用 |
| :--- | :--- | :--- | :--- | :--- |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\parsers\__init__.py` | L1-L7 | `parse_pdf`、`parse_docx`、`clean_text` | 解析包统一导出声明 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\core\config.py` | L1-L79 | `Settings`、`settings` | 配置 `GEMINI_API_KEY`、`MAX_FILE_SIZE_MB=10`、`GEMINI_EMBEDDING_MODEL` |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\api\resumes.py` | L1-L405 | `upload_resume`、`rag_evidence_endpoint` | 串接文件大小/后缀校验 → 解析 → Hash 去重 → 存储 → `extract_fields` → 评分入库 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\api\configs.py` | L1-L152 | `_rescan_status`、`rescan_resumes`、`get_rescan_status` | 动态抽取字段配置 CRUD 与后台重解析状态内存字典 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\services\tasks\reparse.py` | L1-L162 | `batch_reparse` | 后台批量重解析任务（含单份 `try/except` 隔离与进度回调） |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\services\llm\embedder.py` | L1-L111 | `detect_sections`、`chunk_resume`、`_split_into_windows` | HireLens 自带按章节正则切块再滑窗分块（`1200 / 200`）实现 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\db\schema.sql` | L1-L105 | `extraction_configs`、`resumes`、`resume_chunks` | PostgreSQL + pgvector 核心建表 DDL 与默认字段种子数据 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\db\configs.py` | L1-L123 | `DEFAULT_FIELDS`、`seed_default_config` | 默认 9 个动态抽取字段定义与数据库初始化操作 |
| **HireLens** | `E:\个人开发者Tools\grad-project-targets\HireLens\backend\db\resumes.py` | L1-L164 | `generate_content_hash`、`check_duplicate`、`save_resume` | 基于邮箱或归一化文本 + `job_id` 的 SHA-256 跨格式去重 |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\agents\base_agent.py` | L1-L43 | `BaseAgent`、`execute` | 所有 Agent 基类：日志计时及捕获异常后原样 `raise error` |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\agents\resume_agent.py` | L1-L26 | `ResumeAgent`、`_execute` | 实际调用 `load_document` 与 `ResumeParser().parse()`，未启用 `self.llm` |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\agents\job_agent.py` | L1-L22 | `JobAgent`、`_execute` | 对照实现：使用 `self.llm.with_structured_output(JobProfile)` 做 Pydantic 抽取 |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\tools\file_loader.py` | L1-L16 | `load_document` | 仅分流 `.pdf` 与 `.txt`，其余后缀抛出 `ValueError` |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\graph\state.py` | L1-L62 | `RecruitmentState` | LangGraph 共享状态 Pydantic 模型 |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\workflows\recruitment_workflow.py` | L1-L41 | `RecruitmentWorkflow.run` | API 层实际调用的批量工作流（同步遍历 `*.pdf`，同样无异常隔离） |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\api\routes.py` | L1-L30 | `analyze` | `POST /analyze` 路由，保存文件后同步运行 `RecruitmentWorkflow` |
| **Multi-agent** | `E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\utils\file_manager.py` | L1-L40 | `FileManager.save_resumes` | 将上传简历写入固定路径 `uploads/resumes` 并清空旧文件 |
| **HiringLensAI** | `E:\个人开发者Tools\grad-project-targets\HiringLensAI\src\scoring\ranker.py` | L1-L95 | `rank_candidates` | 串联 `load_resume` → `chunk_documents`（默认参数）→ `create_vectorstore` → `evaluate_candidate` |
| **HiringLensAI** | `E:\个人开发者Tools\grad-project-targets\HiringLensAI\src\scoring\candidate_evaluator.py` | L1-L203 | `evaluate_candidate` | 消费分块注入的 `section_type`、`page_number`、`chunk_index`、`total_chunks` 拼装证据上下文 |

---

## 2. 核心实现机制与关键代码逻辑逐条拆解

### 2.1 HireLens 两阶段文档解析与回退策略

HireLens 将解析层与 LLM 彻底解耦（`parsers/__init__.py` L1），通过内存字节流 `io.BytesIO(file_bytes)` 处理上传文件，避免临时磁盘文件 I/O，并在 `/resumes/upload`（`api/resumes.py` L74-L96）前置拦截文件大小（默认上限 `MAX_FILE_SIZE_MB = 10`，即 `10 * 1024 * 1024` 字节）与扩展名（仅允许 `pdf` / `docx`）。

#### 1) PDF 解析两阶段回退：`pdfplumber` → `PyMuPDF(fitz)`

源码位于 `HireLens/backend/parsers/pdf_parser.py` L19-L62 的 `parse_pdf(file_bytes: bytes) -> str`：

```
输入 file_bytes
  │
  ▼ [Layer 1: pdfplumber] (L35-L40)
  ├─ try: 逐页 page.extract_text() or ""，"\n".join(pages).strip()
  └─ except Exception as e: 仅记录 logger.warning，text 保持 ""，继续向下
  │
  ▼ [回退判定条件] (L44)
  ├─ len(text) < 100 ──(是)──► [Layer 2: fitz] (L45-L53)
  │                             ├─ try: fitz.open(stream=file_bytes, filetype="pdf")
  │                             │       text = "\n".join([page.get_text() for page in doc])
  │                             │       doc.close()
  │                             └─ except Exception as e: 记录 error，直接 raise ValueError(...)
  └─ len(text) >= 100 ─(否)──► 跳过 Layer 2
  │
  ▼ [扫描件 / 空文档最小字符阈值] (L56-L60)
  ├─ len(text.strip()) < 50 ──► raise ValueError("PDF appears to be image-only (scanned). OCR is not supported in this version.")
  └─ len(text.strip()) >= 50 ─► return clean_text(text) (L62)
```

**关键阈值与边界行为拆解**：
- **第一阶段异常吞吐**：L39 捕获通用 `Exception`，不向上抛出，确保诸如加密压缩异常、字体编码解析崩溃或 `pdfplumber` 内部流错误时自动降级到 `fitz`。
- **回退阈值 `100` 字符（L44）**：只要 `len(text) < 100` 即触发 `fitz` 二次解析。但此处存在**文本覆盖风险**：若 `pdfplumber` 实际已提取出 80 个字符（如极简简历或部分页失败），而 `fitz` 提取出 0 个字符或更少空白字符，`text` 会被 `fitz` 结果无条件覆盖（L47），不会取 `max(text_plumber, text_fitz)`。
- **句柄释放隐患**：L46-L48 未使用 `with` 上下文或 `try...finally` 关闭 `doc`，若 `page.get_text()` 中途抛异常，`doc.close()` 不会被调用。
- **最小字符数阈值 `50` 字符（L56）**：经 `text.strip()` 后仍不足 50 字符则判定为扫描版（纯图片）PDF 并抛出 `ValueError`，在 API 层（`api/resumes.py` L95-L96）统一映射为 **HTTP 422**。

#### 2) DOCX 解析两阶段回退：`python-docx` → `mammoth`

源码位于 `HireLens/backend/parsers/docx_parser.py` L21-L74 的 `parse_docx(file_bytes: bytes) -> str`：

- **第一阶段（L37-L52）**：使用 `docx.Document(io.BytesIO(file_bytes))` 优先读取结构化内容：
  1. 收集所有非空段落 `[p.text for p in doc.paragraphs if p.text.strip()]`（L39）；
  2. 遍历所有表格 `doc.tables -> table.rows -> row.cells`，收集非空单元格 `cell.text`（L42-L46）以适配大量采用隐藏表格排版的简历模板；
  3. 异常捕获（L49-L52）：显式捕获 `(BadZipFile, PackageNotFoundError)`（来自 `zipfile` 与 `docx.opc.exceptions`）及兜底 `Exception`，记录 warning 后交由第二阶段接管。
- **回退条件与第二阶段（L55-L66）**：
  - 当 `len(text) < 100`（L55）时回退至 `mammoth.extract_raw_text(io.BytesIO(file_bytes))` 并取 `result.value`（L57-L58），用于处理文本框、复杂嵌套对象或非标准 XML 结构。
  - 若 `mammoth` 抛出 `BadZipFile`（如用户将 `.doc` 二进制文件或损坏文件直接改后缀为 `.docx`），在 L59-L62 抛出明确引导的 `ValueError("Invalid or corrupted DOCX file...")`；其他异常在 L63-L66 抛出通用 `ValueError`。
- **最小字符数阈值（L69-L72）**：`if len(text.strip()) < 50:` 抛出 `ValueError("DOCX appears to be empty or contains only images.")`，否则执行 `clean_text(text)`（L74）。
- **隐藏缺陷**：L42-L46 直接迭代 `row.cells` 未做单元格对象地址/去重校验。在 `python-docx` 中，**横向或纵向合并单元格在 `row.cells` 中会返回相同的底层 `_Cell` 对象多次**，导致表格型中文简历的个人信息或工作经历出现整段重复抽取。

---

### 2.2 HireLens `text_cleaner.py` 文本清洗正则与空白规范化

`HireLens/backend/parsers/text_cleaner.py` L11-L26 的 `clean_text(text: str) -> str` 严格按以下 4 条正则与 1 步首尾修剪顺序执行：

| 执行顺序 | 行号 | 正则 / 方法表达式 | 替换目标 | 语义目的 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | L22 | `re.sub(r"\x00", "", text)` | `""` | 剔除 PDF/Word 流中的空字节（Null Bytes），防止 PostgreSQL `TEXT` 字段写入报错 |
| 2 | L23 | `re.sub(r"\r\n|\r", "\n", text)` | `"\n"` | 统一 CRLF / CR 换行符为 LF (`\n`) |
| 3 | L24 | `re.sub(r"\n{3,}", "\n\n", text)` | `"\n\n"` | 将 3 个及以上连续换行折叠为 2 个（保留段落空行分隔） |
| 4 | L25 | `re.sub(r"[ \t]{2,}", " ", text)` | `" "` | 将 2 个及以上连续空格或制表符折叠为单个空格 |
| 5 | L26 | `text.strip()` | — | 移除整篇文本首尾空白 |

**正则顺序与中英文适配漏洞分析**：
1. **L24 与 L25 顺序倒置导致空行清理失效**：若页面中存在仅含空格的“伪空行”（例如 `"\n   \n   \n   \n"`），在 L24 时因各行夹杂空格无法匹配 `\n{3,}`；到 L25 时被折叠为 `"\n \n \n \n"`，多空行依然残留。
2. **Unicode 特殊空白与控制字符遗漏**：未处理全角空格 `\u3000`、不间断空格 `\xa0`、零宽空格/BOM `\u200b`/`\ufeff`，以及简历图标字体常用的 Unicode 私有区字符（如 `\ue000-\uf8ff`，电话/邮箱图标常被 `pdfplumber` 提取为乱码方框字符）。
3. **单个 `\t` 保留与英文断词/中文硬断行未处理**：`{2,}` 不会替换单个 `\t`；同时 PDF 按行框提取造成的英文跨行连字符（`develop-\nment`）和中文行尾硬换行（同一句子在换行处被截断）均未做拼接修复。

---

### 2.3 HireLens 动态 Schema 抽取、Prompt 构造与 JSON 解析容错

#### 1) 字段规范化与动态 Prompt 构造（`extractor.py`）

源码位于 `HireLens/backend/services/llm/extractor.py` L14-L100：
- **Key 清洗逻辑（`_slugify_field_key` L14-L17）**：
  ```python
  key = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower())
  return key.strip("_") or "field"
  ```
  - **关键中文缺陷**：正则仅保留 `[a-zA-Z0-9]`。若前端配置了纯中文自定义字段名且未传入英文 `key`，所有中文字符都会被替换为 `_` 并被 `strip("_")` 清空，最终全部退化为 `"field"`，导致多字段键名冲突覆盖。
- **字段形状归一化（`_normalize_field` L20-L35）**：兼容输入字典中 `key` / `name` / `label` 三种键名，默认 `type="string"`、`required=False`。
- **动态规格拼装（`build_extraction_prompt` L38-L49）**：遍历标准化字段拼接为 `- "{key}": {label} ({description or type})`，并直接将 `raw_text` 全文嵌入 `RESUME TEXT:` 下方。注意 `extract_fields`（L86-L87）先调用了一次 `[_normalize_field(f) for f in fields]`，而 `build_extraction_prompt` 内部 L45 又重复执行了一次 `_normalize_field`，存在轻度幂等冗余。
- **后置结构化完备性校验（`extract_fields` L90-L98）**：
  在 `await call_gemini(prompt, max_tokens=1500)` 返回后，遍历 `normalized_fields`，若某字段 `key` 未出现在 `result` 中，强制填充 `result[field["key"]] = None`；若该字段配置了 `required=True`，则打印 `logger.warning`。
  - **缺失校验**：未校检模型是否额外返回了未定义 Key（`_parse_error` 除外），未清洗模型可能违规输出的 `""` / `"N/A"`，未对 `integer` / `array` 做强制类型校验或转换，也未主动检查 `result.get("_parse_error")` 以拦截非简历文档。

#### 2) Gemini 客户端 JSON 容错与瞬态重试（`client.py`）

源码位于 `HireLens/backend/services/llm/client.py` L27-L100 的 `call_gemini(prompt: str, max_tokens: int = 1500) -> dict`：
- **模型与推理配置（L49-L57）**：固定使用 `model="gemini-3.1-flash-lite-preview"`，设定 `temperature=0.2`、`max_output_tokens=max_tokens`（默认 `1500`）与 `response_mime_type="application/json"`（利用底层原生受控 JSON 输出能力）。
- **Markdown 代码围栏兜底容错（L59-L71）**：
  1. `text = response.text.strip()`；
  2. 若 `text.startswith("```")`，使用 `text.split("```")` 切分；当切片数 `>= 3` 时取 `parts[1]`，依次剥离 `"json\n"` 或 `"json"` 前缀；
  3. 执行 `json.loads(text.strip())`。
- **异常分级与重试机制（L47, L73-L99）**：
  - **JSON 解析异常（L73-L76）**：捕获 `json.JSONDecodeError` 后**不进入重试循环**，直接 `raise ValueError(f"Gemini returned non-JSON response: {text[:200]}...")`。这意味着一旦简历过长或字段过多触发 `max_tokens=1500` 截断导致 JSON 不闭合，系统会立即报错失败。
  - **瞬态服务异常（L77-L98）**：最多执行 3 次尝试（`for attempt in range(1, 4):`）。仅当异常消息包含 `"503"`、`"UNAVAILABLE"`（转大写匹配）、`"high demand"` 或 `"deadline exceeded"`（转小写匹配）时判定为 `is_transient`。
  - **线性退避公式（L88）**：
    $$\text{backoff\_seconds} = 1.5 \times \text{attempt} \quad (\text{attempt} \in \{1, 2\})$$
    即第 1 次失败等待 `1.5s`，第 2 次失败等待 `3.0s`，第 3 次失败则直接抛出 `RuntimeError(f"Gemini API error: {e}")`。
  - **重传盲区**：未将 HTTP `429` / `RESOURCE_EXHAUSTED`（限流）纳入 `is_transient` 重试列表；在 `api/resumes.py`（L137-L144）中也仅将 `503` / `UNAVAILABLE` / `high demand` 转为 HTTP 503，其余 `RuntimeError` 直接透传为 500。

---

### 2.4 Multi-agent 平台批处理流水线、PDF 读取与“空壳 Schema”对比分析

#### 1) 批处理队列与单份异常隔离机制缺失

对照源码 `Multi-agent-ai-recruitment-platform/app/services/resume_batch_processor.py`（L10-L107）、`app/workflows/recruitment_workflow.py`（L13-L41）、`app/agents/base_agent.py`（L16-L40）与 `app/utils/file_manager.py`（L23-L40）：
- **无真正的任务队列与异步调度**：`ResumeBatchProcessor.process_folder`（L19-L107）以及 FastAPI `/analyze` 路由实际调用的 `RecruitmentWorkflow.run`（`routes.py` L10-L30）均采用**同步阻塞式单线程 `for` 循环**直接遍历 `Path(resume_folder).glob("*.pdf")`。
  - 文件格式受限于 `*.pdf`，尽管 `app/tools/file_loader.py`（L11-L13）写了 `.txt` 分支，批处理入口直接将其过滤掉，且完全不支持 `.docx`。
  - `FileManager.save_resumes`（`file_manager.py` L25-L31）将所有上传文件全部写入单一共享目录 `uploads/resumes` 并在每次调用时暴力清空旧文件，高并发场景下不同请求的批次会相互覆盖删除。
  - `ResumeBatchProcessor.process_folder` L39 在每份简历循环内重复执行 `self.job_agent.execute(state)` 解析同一份 `job_file`，造成 `N` 次无意义的重复 LLM 调用。
- **零单份异常隔离（单份失败阻断整批）**：
  - `BaseAgent.execute`（`base_agent.py` L22-L39）虽然写了 `try...except Exception as error:`，但其处理逻辑仅是 `print(error)` 后立刻 `raise error` 原样抛回。
  - `process_folder` 循环体（L27-L105）与 `RecruitmentWorkflow.run`（L22-L35）外围**没有任何 `try...except` 捕获**。一旦某一份 PDF 加密、损坏、编码异常或任一 Agent 触发限流/结构化校验失败，整个循环立即崩溃终止，已跑完的简历报告全部丢失。
  - **显性代码缺陷**：`resume_batch_processor.py` L83 访问 `state.explanation.weakneeses`（存在拼写错误 `weakneeses`），在运行至报告打印阶段时会直接抛出 `AttributeError`。
- **对比 HireLens 的后台批处理参考实现（`services/tasks/reparse.py` L27-L162 & `api/configs.py` L21, L86-L142）**：
  - HireLens 在配置重扫接口 `/configs/{config_id}/rescan` 使用 FastAPI `BackgroundTasks` 异步触发 `batch_reparse`；
  - `batch_reparse` 在 `for row in rows:` 循环内部（L85-L130）采用单份级 `try...except Exception as e:` 隔离失败简历，记录 `{"resume_id": resume_id, "status": f"error: {e}"}` 并更新 `processed / success / failed` 进度（仍需改进的地方在于状态仅存于单机内存字典 `_rescan_status`，进程重启即丢失，且循环为串行 `await` 无并发信号量控制）。

#### 2) `pdf_reader.py` 与 `resume_parser.py` 的结构化抽取落差

- **单层 PDF 读取（`app/tools/pdf_reader.py` L4-L18）**：
  - 仅调用 `fitz.open(file_path)`，循环执行 `text += page.get_text()`（L13-L14）。**页间连换行符 `\n` 都未添加**，上一页末尾词会直接与下一页首词粘连；无 `try...finally` 保证关闭文档句柄；无任何扫描件最小字符拦截或文本清洗。
- **Pydantic Schema 与实际解析器的严重割裂（`resume_agent.py` + `resume_parser.py` + `candidate.py`）**：
  - `app/schemas/candidate.py`（L4-L28）定义了完整的 4 个 Pydantic 模型：`Education`、`Experience`、`Project` 与 `CandidateProfile`（含 `skills`、`education`、`experience`、`projects`、`certifications`）。
  - 同仓库的 `JobAgent`（`app/agents/job_agent.py` L11, L19）已采用 LangChain `self.llm.with_structured_output(JobProfile)` 调用 LLM 提取岗位结构；但 `ResumeAgent`（`app/agents/resume_agent.py` L7-L26）虽然继承 `BaseAgent` 并持有 `self.llm = get_llm()`（`ChatGroq`，`app/config/llm.py` L19-L23），却**完全没有调用 LLM**，而是转交给了纯规则类 `ResumeParser`（`app/parsers/resume_parser.py` L6-L98）：
    1. `extract_name`（L45-L70）：机械取第一非空行 `lines[0]`（L56），仅尝试剥离 `"name:"`、`"candidate:"`、`"candidate name:"`（且遍历 `prefixes` 时未在匹配后 `break`）。中文简历第一行常为“个人简历”或应聘岗位标题，直接导致姓名抽取错误。
    2. `extract_email`（L72-L79）：通用邮箱正则，只返回第一个匹配。
    3. `extract_phone`（L81-L88）：正则 `r"(\+?\d[\d\s\-]{8,15})"` 过于宽泛，极易误命中日期数字串、身份证号或长数字编号，且无法匹配带括号区号如 `(010) 8888-9999`。
    4. `extract_skills`（L90-L98）：硬编码 21 个小写英文技能词（`SKILLS` L8-L30），直接执行 `if skill in text` 子串匹配——存在严重**子串误命中**（例如 `"rag"` 会匹配 `"average"` / `"storage"`，`"java"` 会匹配 `"javascript"`，`"css"` 会匹配 `"success"` / `"access"`），同时漏掉列表外技能（如 Go、C++、Docker 以外的 K8s 等）及中文技能表述。
    5. **结构化嵌套字段全部空置（L39-L42）**：`education=[]`、`experience=[]`、`projects=[]`、`certifications=[]` 被直接硬编码为空列表，`CandidateProfile` 仅作为空壳 Pydantic 返回值。

---

### 2.5 HiringLensAI `loader.py` 与 `chunker.py` 文本分块参数与边界问题

源码位于 `HiringLensAI/src/resume/loader.py`（L1-L14）与 `HiringLensAI/src/resume/chunker.py`（L1-L45），下游由 `src/scoring/ranker.py`（L47-L61）串联写入内存向量库 Chroma，再由 `src/scoring/candidate_evaluator.py`（L72-L96）读取元数据拼接 Prompt 证据头。

#### 1) 加载器与分块核心参数

| 参数 / 元数据字段 | 源码位置 | 真实取值 / 计算逻辑 | 说明与影响 |
| :--- | :--- | :--- | :--- |
| 文档加载器 | `loader.py` L6-L7 | `PyPDFLoader(path).load()` | 仅支持 `.pdf`；底层按 PDF 物理分页产出 `list[Document]`，1 页 1 对象 |
| `chunk_size` | `chunker.py` L23-L25 | 默认 `1000`（字符数） | `ranker.py` L53 未覆盖，实际沿用 `1000` |
| `chunk_overlap` | `chunker.py` L23-L26 | 默认 `200`（字符数，20% 重叠） | `ranker.py` L53 未覆盖，实际沿用 `200` |
| 分割器类型 | `chunker.py` L24 | `RecursiveCharacterTextSplitter` | 沿用 LangChain 默认分隔符优先级 `["\n\n", "\n", " ", ""]` |
| `file_name` / `candidate` | `loader.py` L10-L11、`chunker.py` L35-L36 | `os.path.basename(path)` | 直接将文件名当成候选人标识，缺乏真实姓名归一化 |
| `page_number` | `loader.py` L13、`chunker.py` L43 | `page_idx + 1` | 将 0-based 页码转换为 1-based |
| `chunk_index` / `total_chunks` | `chunker.py` L37-L38 | `idx` / `len(chunks)` | 供证据溯源头部展示 `Chunk {idx+1}/{total_chunks}` |
| `char_count` / `word_count` | `chunker.py` L39-L40 | `len(content)` / `len(content.split())` | 基于空格统计词数 |
| `section_type` | `chunker.py` L5-L20, L41 | `detect_section_type(chunk.page_content)` | 分为 7 类：`experience` / `education` / `skills` / `projects` / `summary` / `certifications` / `general` |

#### 2) 分块与元数据边界问题深度剖析

1. **跨页强制硬切断**：`PyPDFLoader` 按页输出 `Document` 后未合并整篇文本即送入 `split_documents(documents)`（`chunker.py` L28）。跨页的工作经历或项目描述会在第一页末尾与第二页开头被物理割裂，甚至在页间丢失重叠上下文（overlap 无法跨越两个独立的 `Document` 对象）。
2. **`detect_section_type` 顺序抢占与伪阳性误判**：L8-L19 采用固定 `if` 顺序的子串匹配（`experience` 排最前）。只要任何块的正文中出现 `"experience"`、`"internship"`、`"degree"`、`"skills"`、`"projects"`、`"summary"` 等常见普通英文单词，即使该块属于工作经历正文中“负责设计学院（college）课程系统”或项目描述中“积累了丰富的研发经验（experience）”，也会被错误归类或覆盖。中文标题全部落入 `"general"`。
3. **章节串味（Section Bleed）**：`RecursiveCharacterTextSplitter` 完全不感知章节标题边界，导致单个 1000 字符 chunk 常横跨两个章节，但整个 chunk 仅分配一个单一 `section_type`。
4. **中文 Token 膨胀与分词统计失真**：
   - `chunk_size=1000` 对英文约合 `180~250` tokens，但对纯中文（无空格且每汉字约 `1~1.5` tokens）对应 `1000~1500` tokens，极易超过小上下文 Embedding 模型（如常见 512 tokens 限制的 BGE/MiniLM）上限而被静默截断；
   - `word_count = len(chunk.page_content.split())`（L40）对中文几乎全篇无空格的文本会将一整段当成 1~2 个词，指标完全失效；
   - 默认分隔符列表不含中文句号 `。`、分号 `；`、`！`、`？`，中文长段落会在句子中央强行截断。
5. **扫描件静默穿透**：`PyPDFLoader` 面对图片扫描版 PDF 返回空白字符串 `""`，`split_documents` 产出 `0` 个 chunk 后继续进入 `Chroma.from_documents` 或空评估流程，既不抛出解析失败异常也不触发 OCR。
6. **横向对比 HireLens 自带分块器的缺陷（`HireLens/backend/services/llm/embedder.py` L40-L111）**：
   - HireLens 的 `detect_sections`（L40-L73）采用先正则找所有标题位置、再按章节切片的思路避免了章节串味；但 L71 直接赋值 `sections[name] = content`，**同一份简历若正文多处命中同一类型关键词（如正文中多次出现 `"experience"`），字典键值对会直接覆盖丢弃前一段正文**！
   - 其滑窗函数 `_split_into_windows`（L97-L111，默认 `max_chars=1200, overlap_chars=200`）在 `while start < len(text):` 循环中未对 `end >= len(text)` 做 `break` 退出，导致尾部不足 `overlap_chars` 的文本或最后一段末尾被多生成一个冗余残片 chunk。

---

## 3. 提取的 Prompt 模板原文与数据契约（Schema / API / DDL）

### 3.1 HireLens 动态抽取 Prompt 模板原文

来源：`E:\个人开发者Tools\grad-project-targets\HireLens\backend\services\llm\extractor.py` L46-L72。

**动态字段规格插值格式（L46-L49）**：
```python
field_spec = "\n".join(
    f'- "{f["key"]}": {f["label"]} ({f.get("description") or f.get("type", "string")})'
    for f in normalized_fields
)
```

**Prompt 完整原文（L51-L72）**：
```text
You are a resume parser. Your only job is to extract data from resume text into a strict JSON schema. You do not infer, embellish, or guess.

FIELDS TO EXTRACT:
{field_spec}

EXTRACTION RULES — follow exactly, no exceptions:
1. Return ONLY a valid JSON object. No explanation, no markdown, no commentary, no trailing text.
2. If a field cannot be determined verbatim from the resume text, return null. Do NOT return "N/A", "unknown", "not specified", or empty string "". Only null.
3. For "years_of_experience":
   a. If explicit date ranges exist, calculate total months across all roles (excluding overlaps) and convert to a rounded integer of years.
   b. If dates are partial (e.g., "2019–present"), treat "present" as the current date.
   c. If no dates exist anywhere in the resume, return null. Do NOT estimate from seniority titles.
   d. Internships and part-time roles: include if durations are explicitly stated.
4. For array fields (e.g., skills): return a JSON array of strings. Never return a comma-separated string. Deduplicate entries. Preserve exact casing as written in the resume.
5. For string fields: extract verbatim. Do not paraphrase, normalise, or standardise (e.g., do not map "Sr. SWE" to "Senior Software Engineer").
6. Do not add keys that are not in the FIELDS list above. Do not omit any key from the FIELDS list — all keys must appear even if their value is null.
7. If the input text is not a resume (e.g., gibberish, a job description, an image placeholder), return a JSON object with all keys set to null and include a single extra key: {"_parse_error": "not a resume"}.

RESUME TEXT:
{raw_text}

JSON OUTPUT:
```

> **提示词工程细节注记**：Rule 3b 要求将 `"present"` 视为当前日期，但 Prompt 模板中**并未注入当前系统日期变量**（例如 `Current Date: 2026-11-14`），因此模型只能依赖自身训练截断日期或随机猜测当前年份；且 Rule 3 写死了 `"years_of_experience"` 字段名，若用户自定义字段 key 不叫 `"years_of_experience"` 则该规则失效。

---

### 3.2 结构化数据契约（Pydantic Schema & 默认字段配置）

#### 1) Multi-agent 平台候选人 Pydantic Schema

来源：`E:\个人开发者Tools\grad-project-targets\Multi-agent-ai-recruitment-platform\app\schemas\candidate.py` L4-L28：
```python
class Education(BaseModel):
    degree: str = Field(description="Degree obtained")
    institution: str = Field(description="College or university")
    year: str = Field(description="Graduation year")

class Experience(BaseModel):
    company: str
    role: str
    duration: str

class Project(BaseModel):
    title: str
    technologies: List[str]
    description: str

class CandidateProfile(BaseModel):
    name: str
    email: str
    phone: str

    skills: List[str]   
    education: List[Education]
    experience: List[Experience]
    projects: List[Project]
    certifications: List[str]
```

#### 2) HireLens 默认抽取配置契约（JSON Schema 描述数组）

来源：`E:\个人开发者Tools\grad-project-targets\HireLens\backend\db\configs.py` L14-L24 与 `schema.sql` L93-L103：
```python
DEFAULT_FIELDS = [
    {"key": "name", "label": "Full Name", "required": True, "type": "string"},
    {"key": "email", "label": "Email Address", "required": True, "type": "string"},
    {"key": "phone", "label": "Phone Number", "required": False, "type": "string"},
    {"key": "years_of_experience", "label": "Years of Experience", "required": True, "type": "integer"},
    {"key": "primary_skills", "label": "Primary Skills", "required": True, "type": "array"},
    {"key": "last_job_title", "label": "Last Job Title", "required": True, "type": "string"},
    {"key": "last_company", "label": "Last Company", "required": False, "type": "string"},
    {"key": "education", "label": "Highest Education", "required": False, "type": "string"},
    {"key": "location", "label": "Current Location", "required": False, "type": "string"},
]
```

---

### 3.3 数据库 DDL 契约与跨格式去重规则

#### 1) PostgreSQL + pgvector 建表 DDL

来源：`E:\个人开发者Tools\grad-project-targets\HireLens\backend\db\schema.sql` L6-L87：
```sql
CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "vector";

CREATE TABLE IF NOT EXISTS extraction_configs (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  name        TEXT        NOT NULL,
  fields      JSONB       NOT NULL,
  is_default  BOOLEAN     NOT NULL DEFAULT false,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS resumes (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  file_name       TEXT        NOT NULL,
  file_url        TEXT        NOT NULL,
  file_size       INTEGER     NOT NULL,
  file_type       TEXT        NOT NULL CHECK (file_type IN ('pdf', 'docx')),
  raw_text        TEXT        NOT NULL,
  content_hash    TEXT        NOT NULL,
  extracted_data  JSONB,
  config_id       UUID        REFERENCES extraction_configs(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_resumes_content_hash ON resumes (content_hash);
CREATE INDEX IF NOT EXISTS idx_resumes_config_id    ON resumes (config_id);

CREATE TABLE IF NOT EXISTS resume_chunks (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  resume_id   UUID        NOT NULL REFERENCES resumes(id) ON DELETE CASCADE,
  chunk_text  TEXT        NOT NULL,
  chunk_type  TEXT        NOT NULL CHECK (chunk_type IN ('experience','education','skills','projects','summary','other')),
  embedding   vector(768),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chunks_resume_id ON resume_chunks (resume_id);
```

#### 2) 跨格式防重复解析哈希公式（`db/resumes.py` L17-L34）

```python
email_match = re.search(r'[\w\.-]+@[\w\.-]+\.\w+', raw_text)
if email_match:
    identifier = email_match.group(0).lower()
else:
    identifier = " ".join(raw_text.lower().split())

content = f"{identifier}:{job_id}"
return hashlib.sha256(content.encode()).hexdigest()
```
- **实现特征**：同一候选人即使分别投递同一岗位的 PDF 与 DOCX 简历，只要能正则提取到相同邮箱即生成一致 `content_hash`，触发唯一索引 `idx_resumes_content_hash` 或前置查询返回 HTTP 409。
- **代码与注释偏差提示**：`db/resumes.py` L22 的 docstring 声称无邮箱时截取“前 30 个字母字符（first 30 alpha characters）”，但 L31 实际代码使用的是全篇文本空白折叠归一化 `" ".join(raw_text.lower().split())`（已修复原始思路但未更新注释）。

---

### 3.4 API 接口契约对比

| 接口工程 | 端点与方法 | 请求契约 | 状态码与关键返回值 | 来源位置 |
| :--- | :--- | :--- | :--- | :--- |
| **HireLens** | `POST /resumes/upload` | `multipart/form-data`: `file`, `job_id`, `config_id?` | `201`: `{resume, screening, extracted_data}`；`400` 非支持后缀；`409` 重复简历；`413` 超 10MB；`422` 无法解析或扫描版；`503` Gemini 繁忙 | `HireLens/backend/api/resumes.py` L52-L206 |
| **HireLens** | `POST /configs/{config_id}/rescan` | 路径参数 `config_id` | 异步触发 `batch_reparse`，返回 `{message, config_id}`；配合 `GET /configs/{config_id}/rescan-status` 轮询进度 | `HireLens/backend/api/configs.py` L86-L141 |
| **Multi-agent** | `POST /analyze` | `multipart/form-data`: `job: UploadFile`, `resumes: list[UploadFile]` | 同步阻塞运行全部 PDF 简历并直接返回响应 JSON，无 422/部分失败返回体 | `Multi-agent/.../app/api/routes.py` L10-L30 |

---

## 4. 靶标局限性与毕设融合改进设计

### 4.1 三套靶标工程核心缺陷汇总

| 维度 | 原靶标缺陷定位 | 对毕设系统的直接风险 |
| :--- | :--- | :--- |
| **多格式与扫描件解析** | 1. 三套系统均不支持扫描版 PDF / 图片简历（HireLens 直接抛 422 拒收，HiringLensAI 与 Multi-agent 静默返回空文本/乱码）；<br>2. HireLens `pdfplumber` 不足 100 字符回退 `fitz` 时直接覆盖结果而非取优，`docx_parser` 遍历 `row.cells` 导致 Word 合并表格文本重复；<br>3. Multi-agent `pdf_reader` 页间拼接缺少 `\n` 导致跨页单词粘连，且只读 `.pdf`；HiringLensAI `PyPDFLoader` 对双栏中文简历极易错行乱序。 | 国内校招/社招大量导出图片版 PDF（如 Boss直聘/拉勾部分模板、设计类简历）或表格型 DOCX 简历无法入库或内容重复错乱，直接拉低整体可用率与解析准确率。 |
| **中文与中英混合文本清洗** | HireLens `text_cleaner.py` 仅处理基础 `\x00/\r/\n/空格`，未清理 `\u3000` 全角空格、`\xa0`、零宽字符 `\u200b`、私有区图标字符，且 `\n{3,}` 在 `[ \t]{2,}` 之前执行导致伪空行残留；英文跨行断词与中文硬换行未修复。 | 提取出的简历文本掺杂图标乱码与多余断行，消耗无谓 Token 且干扰 LLM 断句与向量切分。 |
| **结构化抽取准确性与容错** | 1. Multi-agent `ResumeParser` 完全依赖硬编码规则，嵌套字段全部置空且技能子串匹配误命中（`"rag"` 命中 `"average"`）；<br>2. HireLens `extractor.py` 的 `_slugify_field_key` 将纯中文字段全部清洗成 `"field"` 造成 Key 冲突；Prompt 要求 `"present"` 算到当前日期却未注入 `current_date`；`client.py` 对 `max_tokens=1500` 截断或 JSON 格式错误不重试，且不重试 `429` 限流错误。 | 中文自定义配置失效、长简历 JSON 截断崩溃、工作年限算不准、批量并发调用触发大模型限流即整单报废。 |
| **批量队列与异常隔离** | Multi-agent `ResumeBatchProcessor` 与 `RecruitmentWorkflow` 均为内存同步阻塞 `for` 循环，无任务队列、无 `try/except` 隔离，单份 PDF 损坏即阻断整批；`FileManager` 全局覆盖同一目录造成并发写冲突；循环内重复解析同一 JD。 | 毕业设计演示“一次性上传 20~50 份简历进行批量初筛”时，只要其中混入 1 份扫描件或损坏文件就会全盘崩溃、前功尽弃。 |
| **RAG 分块与中文适配** | HiringLensAI `chunker.py` 按固定 1000 字符跨页截断、纯英文章节匹配、空格算 `word_count` 失真；HireLens `embedder.py` 按 `sections[name]` 字典赋值会覆盖同类章节且滑窗缺少 `break` 产生尾部残片。 | 中文文本按 1000 字符切分超出常见 Embedding 模型 512 Token 上限导致后半段丢失；跨章节混合导致按“工作经历/项目经验”检索时召回大量噪声。 |

---

### 4.2 面向中英文混合简历的融合架构与避坑设计

针对毕业设计《基于大模型智能体的智能简历筛选与岗位匹配系统》，建议采用 **“四级流水线解析 + 双轨结构化抽取 + 语义章节分块 + 异步隔离批处理队列”** 融合设计：

#### 1) 解析与清洗引擎升级（解决扫描件、双栏错序、Word 合并单元格与中文杂讯）
- **文件解析路由（取 HireLens 两阶段回退思想 + OCR 第三阶段兜底 + 表格去重）**：
  - **PDF 三级回退**：
    - Stage 1：`PyMuPDF(fitz)` 优先以区块顺序（`page.get_text("blocks")` 按阅读顺序及双栏坐标排序，或回退 `pdfplumber` 处理多列表格），页间显式使用 `"\n\n"` 拼接，杜绝跨页粘连；
    - Stage 2：若 Stage 1 提取有效字符数（剔除空白后） `< 100`，切换至 `pdfplumber` 并**比较两次有效字符长度 `max(..., key=lambda s: len(s.strip()))`**，绝不盲目覆盖；
    - Stage 3（**必加 OCR 兜底**）：若仍 `< 50` 字符（或检测到页内文本占比极低且存在大图对象），自动将 PDF 页面渲染为图像（`fitz` `get_pixmap(dpi=200)`）送入本地离线 OCR 引擎（如 `RapidOCR` / `PaddleOCR`）或视觉大模型进行文字识别，并在简历元数据中打上 `parse_source="ocr"` 标记，彻底避免扫描版简历被拒收或静默置空。
  - **DOCX 表格去重解析**：保留 `python-docx` → `mammoth` 两阶段回退，但在遍历 `doc.tables` 时记录已访问底层 `_tc` XML 节点集合 `seen_cells = set()`（`if cell._tc in seen_cells: continue; seen_cells.add(cell._tc)`），彻底消除合并单元格重复抽取问题。
- **中英文增强版 `clean_text` 流水线（修正执行顺序）**：
  1. 剔除 `\x00`、零宽字符 `[\u200b-\u200d\ufeff]` 与 Unicode 私有区图标字符 `[\ue000-\uf8ff]`；
  2. 将 `\xa0`、`\u3000` 等非常规空白替换为普通半角空格 `" "`，统一 `\r\n|\r` 为 `\n`；
  3. **先**折叠行内水平空白（`re.sub(r"[ \t]+", " ", text)` 并用 `re.sub(r"^[ \t]+|[ \t]+$", "", text, flags=re.MULTILINE)` 清理行首尾空格）；
  4. **后**折叠多余空行（`re.sub(r"\n{3,}", "\n\n", text)`），解决伪空行残留；
  5. 修复英文跨行连字符（`re.sub(r"([a-zA-Z])-\n([a-zA-Z])", r"\1\2", text)`）。

#### 2) 融合结构化抽取层（结合 HireLens 防幻觉 Prompt 与 Multi-agent Pydantic 强契约）
- **双层混合抽取架构**：
  1. **快路径（零成本正则前置）**：先用改进正则提取高确定性字段作为校验锚点（`email`、中国大陆手机号 `1[3-9]\d{9}` 及国际区号、候选哈希去重键），但不再用正则抓姓名和技能列表。
  2. **主路径（Pydantic + LLM 结构化输出 + 防幻觉 Prompt）**：
     - 参考 Multi-agent `JobAgent` 的 `with_structured_output(CandidateProfile)` 思想，同时吸纳 HireLens 的**逐字/禁止脑补 `null` 约束**与 **非简历拒识机制（`_parse_error`）**；
     - 在基础固定模型 `CandidateProfile`（兼容中英文：姓名、联系方式、工作年限、学历列表 `Education`、工作经历列表 `Experience`、项目列表 `Project`、原始技能列表 `raw_skills`、证书）之上，可选挂接用户自定义扩展字段字典 `custom_fields`；
     - 若保留类似 HireLens 的动态配置字段，修复 `_slugify_field_key`：支持配置中显式校验英文 `key`（或通过拼音/哈希生成唯一非碰撞 key），严禁多中文字段塌缩为 `"field"`；
     - **注入系统当前日期**：在 Prompt 中明确传入 `CURRENT_DATE: YYYY-MM-DD`，确保 `"至今"` / `"present"` 的工作年限计算确定且可复现；
     - 放宽长简历 `max_tokens` 至 `4096`，并在解析失败或遇到 `429 / 503 / Timeout` 时实施**指数退避重试 + JSON 修复器（如截取首尾 `{...}`）+ 一次自纠错重调**。

#### 3) 面向中英文混合简历的分块器设计（替代 HiringLensAI 缺陷分块）
- **先全文合并清洗，再两级结构切块**：
  1. 在 `loader` 阶段先按页读取后拼接为整篇带页码偏移索引的文档，避免跨页经历被强行腰斩；
  2. 支持**中英文双语章节标题正则锚定**（仅匹配独立成行或行首标题，如 `^(教育背景|教育经历|Education|工作经历|工作经验|Work Experience|项目经验|Projects|专业技能|技术栈|Skills|个人总结|Summary)\s*[:：]?$`），彻底消除正文中出现 `"experience"` 等词引发的误切分；
  3. 用列表追加相同类别区块而非字典直接覆盖，防止多段同名章节被覆盖丢失；
  4. 块内二次滑窗采用中英文友好分隔符 `["\n\n", "\n", "。", "；", ". ", " ", ""]`，按 Token 估算或缩减字符窗口至 **`chunk_size=500`（字符）、`chunk_overlap=100`**，在 `end >= len(text)` 时立即 `break`，避免超出 512 Token Embedding 上限并杜绝尾部残片。

#### 4) 异步批处理队列与单份异常隔离（彻底避免单份失败阻断整批）
- **隔离原则与任务状态机**：
  - 废除 Multi-agent 的同步阻塞目录扫描及全局共享目录覆盖，改为按 **`batch_id` 独立隔离目录/对象存储路径** + **数据库持久化批处理任务表（`batch_tasks`）与单份子任务表（`batch_task_items`，状态含 `pending / parsing / extracting / matching / completed / failed`）**；
  - 借鉴 HireLens `reparse.py` 的单份 `try...except` 隔离思想，使用 `asyncio.Semaphore(N)`（如并发度 3~5）配合 `asyncio.gather(..., return_exceptions=True)` 或消息队列 Worker 执行，每份简历独立捕获异常并记录 `error_stage`（解析失败 / OCR 超时 / 非简历拦截 / LLM 抽取失败）与 `error_message`；
  - 将 JD 解析（对应 Multi-agent `JobAgent`）**前置到批次初始化阶段仅执行一次并缓存 `JobProfile`**，严禁在单份简历循环中重复调用 LLM 解析同一 JD。

---

### 4.3 与系统其他模块的衔接接口设计

为保证毕业设计整体架构顺畅协同，M1 模块向上下游提供如下标准化输出契约：

1. **向 M2（岗位解析与技能归一化模块）输出**：
   - 提供已清洗的中英文标准结构化 `CandidateProfile`（含 `raw_skills: list[str]` 与工作经历 `duration` 列表），由 M2 的技能同义词表/归一化服务将 `"PyTorch"` / `"Spring Boot"` / `"微服务"` 等原始表述映射至标准技能图谱，避免在解析期过度归一丢失原貌（遵循 HireLens Rule 5 原文保真原则）。
2. **向 M3（RAG 向量入库与混合检索模块）输出**：
   - 提供带精准页码与双语 `section_type`（`experience` / `education` / `skills` / `projects` / `summary` / `other`）的 `ResumeChunk` 列表（`500 chars / 100 overlap`），写入 pgvector `resume_chunks` 表并附加 `parse_source`（文本提取 vs OCR）置信标识，支撑按章节过滤的精准证据召回。
3. **向 M4（多智能体匹配评分与防幻觉校验模块）输出**：
   - 统一注入 `RecruitmentState`（保留 `raw_text`、`candidate_profile: CandidateProfile` 与 `parse_warnings`）：一方面支持结构化规则/硬性门槛过滤（如学历、工作年限、必含证书），另一方面将原始切片作为可追溯证据锚点供匹配智能体与面试问题生成智能体核验，防止 LLM 评分脑补不存在的技能。
4. **向 M5（批量调度、数据库持久化与前端监控模块）输出**：
   - 输出标准化 `content_hash`（优化为优先使用正则提取的规范化邮箱或手机号+文本指纹与 `job_id` 联合哈希）防止跨 PDF/DOCX 重复筛选，并按单份子任务粒度实时回写数据库进度与失败原因列表，供前端轮询或 WebSocket 展示“成功 X 份 / 跳过重复 Y 份 / 失败 Z 份（可单独下载或重试）”。
