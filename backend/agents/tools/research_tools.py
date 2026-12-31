"""
ResearchAgent 工具集（domain='research'，共 5 个只读/计算工具，物理零写权限）：
1. 企业知识库文档清单（list_kb_docs）与混合检索（search_kb）：100% 基于 PostgreSQL `kb_documents`/`kb_chunks` 真实入库数据，
   使用 BAAI/bge-small-zh-v1.5 512 维向量 + PostgreSQL 关键词 RRF 融合重排；空库如实返回空结果，绝不自动灌入假数据；
2. 知识库入库提案（propose_ingest_kb_doc）：交由总控经写操作闸门入库；
3. 联网检索（web_search）与网页抓取（fetch_url）：
   - 标记 touches_external_network=True, reads_untrusted=True, taints={'web_content'}；
   - 一旦当前任务加载过候选人私有数据（ctx.taint.candidate_data=True），注册中心自动物理剥离这两个外网工具，彻底阻断 R5 致命三元组外带！
   - 优先使用 Tavily（若配置 TAVILY_API_KEY），否则使用阶段 0 验证通过的阿里云百炼内置搜索（qwen4-max enable_search）。
"""

import asyncio
import html
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from pydantic import BaseModel, Field

from agents.llm_client import call_dashscope_builtin_search
from agents.runtime.context import ActionProposal, RunContext
from agents.runtime.guards import scrub_text_pii_with_flag
from agents.runtime.policy import write_agent_audit_log
from agents.runtime.registry import ADMIN_ONLY, ALL_ROLES, Risk, ToolResult, register_tool
from core.config import get_settings
from db.pool import get_db_pool
from pipeline.embedder import embed_text_512
from pipeline.verifier import detect_prompt_injection

_KB_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_KB_TABLE_LINE_RE = re.compile(r"^\s*\|.+\|\s*$")
_KB_QUERY_EN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{1,24}")
_KB_QUERY_ZH_RE = re.compile(r"[\u4e00-\u9fa5]{2,}")
_KB_STOP_WORDS = frozenset({"什么", "怎么", "如何", "多少", "哪些", "请问", "一下", "我们", "公司", "企业", "制度", "规定", "可以", "是否"})


def _extract_kb_keywords(query: str) -> list[str]:
    """抽取查询中的精准词项（英文/编号如 P6、75天、五险一金等）供关键词 + 向量 RRF 混合检索。"""
    terms: list[str] = []
    seen: set[str] = set()
    for m in _KB_QUERY_EN_RE.findall(query or ""):
        t = m.strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            terms.append(t)
    for seg in _KB_QUERY_ZH_RE.findall(query or ""):
        if len(seg) <= 4:
            if seg not in _KB_STOP_WORDS and seg not in seen:
                seen.add(seg)
                terms.append(seg)
        else:
            # 对较长中文连续词同时取 2~3 字特征片段提升精确命中率
            for step in (3, 2):
                for i in range(0, len(seg) - step + 1, 2):
                    tok = seg[i : i + step]
                    if tok not in _KB_STOP_WORDS and tok not in seen:
                        seen.add(tok)
                        terms.append(tok)
                        if len(terms) >= 8:
                            return terms
    return terms[:8]


def _chunk_kb_text(text: str, max_len: int = 480) -> list[str]:
    """
    结构化语义切片（借鉴 MinerU Markdown 块模型）：
    1. 跟踪 Markdown 标题栈（H1~H6），为每个切片注入 `[章 > 节]` 面包屑前缀防止断章取义；
    2. 保护连续 Markdown 表格块（`|...|`）尽量作为整体原子切片，不从表格中间劈断破坏表头对应关系；
    3. 超长纯文本段落按窗口安全拆分并保留面包屑。
    """
    lines = (text or "").replace("\r\n", "\n").split("\n")
    heading_stack: list[tuple[int, str]] = []
    blocks: list[tuple[str, str, bool]] = []  # (breadcrumb, content, is_table)
    cur_buf: list[str] = []
    cur_is_table = False

    def _breadcrumb() -> str:
        return " > ".join(t for _, t in heading_stack[-3:])

    def _flush_buf() -> None:
        nonlocal cur_buf, cur_is_table
        body = "\n".join(cur_buf).strip()
        is_tbl = cur_is_table
        cur_buf = []
        cur_is_table = False
        if body:
            blocks.append((_breadcrumb(), body, is_tbl))

    for raw_line in lines:
        stripped = raw_line.strip()
        m_head = _KB_MD_HEADING_RE.match(stripped)
        if m_head:
            _flush_buf()
            lvl = len(m_head.group(1))
            htitle = m_head.group(2).strip().replace("**", "")[:80]
            while heading_stack and heading_stack[-1][0] >= lvl:
                heading_stack.pop()
            heading_stack.append((lvl, htitle))
            continue

        is_tbl_line = bool(_KB_TABLE_LINE_RE.match(raw_line))
        if not stripped:
            _flush_buf()
            continue

        if cur_buf and is_tbl_line != cur_is_table:
            _flush_buf()
        cur_is_table = is_tbl_line
        cur_buf.append(raw_line.rstrip())

    _flush_buf()

    chunks: list[str] = []
    acc_bc = ""
    acc_parts: list[str] = []
    acc_len = 0

    def _emit_acc() -> None:
        nonlocal acc_bc, acc_parts, acc_len
        if not acc_parts:
            return
        body = "\n".join(acc_parts).strip()
        prefix = f"【{acc_bc}】\n" if acc_bc else ""
        chunks.append(f"{prefix}{body}")
        acc_parts = []
        acc_len = 0

    table_limit = max(max_len * 2, 960)
    for bc, body, is_tbl in blocks:
        if is_tbl:
            _emit_acc()
            prefix = f"【{bc}】\n" if bc else ""
            if len(body) <= table_limit:
                chunks.append(f"{prefix}{body}")
            else:
                # 超大表格按行组切分并自动保留表头两行
                t_lines = body.split("\n")
                header_lines = t_lines[:2] if len(t_lines) >= 2 and "-" in t_lines[1] else t_lines[:1]
                data_lines = t_lines[len(header_lines) :]
                row_buf: list[str] = list(header_lines)
                for rline in data_lines:
                    if len("\n".join(row_buf)) + len(rline) + 1 > table_limit and len(row_buf) > len(header_lines):
                        chunks.append(f"{prefix}" + "\n".join(row_buf))
                        row_buf = list(header_lines) + [rline]
                    else:
                        row_buf.append(rline)
                if len(row_buf) > len(header_lines):
                    chunks.append(f"{prefix}" + "\n".join(row_buf))
            continue

        if acc_parts and (bc != acc_bc or acc_len + len(body) + 1 > max_len):
            _emit_acc()

        acc_bc = bc
        if len(body) <= max_len:
            acc_parts.append(body)
            acc_len += len(body) + 1
        else:
            prefix = f"【{bc}】\n" if bc else ""
            for start in range(0, len(body), max_len):
                piece = body[start : start + max_len].strip()
                if piece:
                    chunks.append(f"{prefix}{piece}")

    _emit_acc()
    return chunks or [text[:max_len]]


async def ingest_kb_document_to_db(
    *,
    title: str,
    content_text: str,
    category: str = "general",
    workspace_id: str = "global",
    source_name: str = "manual",
    uploaded_by: str = "hr_admin",
) -> dict[str, Any]:
    """将企业制度文档切分并生成 BGE 512 维向量落库 kb_documents / kb_chunks。"""
    clean_text, _ = scrub_text_pii_with_flag(content_text.strip())
    chunks = _chunk_kb_text(clean_text)
    vectors = [await asyncio.to_thread(embed_text_512, ch) for ch in chunks]
    ws_scope = workspace_id if workspace_id in ("global", "general", "hiring") else "global"

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            doc_id: UUID = await conn.fetchval(
                """
                INSERT INTO kb_documents (title, source_name, category, workspace_id, content_text, chunk_count, uploaded_by)
                VALUES ($1, $2, $3, $4, $5, $6, $7)
                RETURNING id
                """,
                title.strip(),
                source_name,
                category,
                ws_scope,
                clean_text,
                len(chunks),
                uploaded_by,
            )
            for idx, (ch, (vec, _)) in enumerate(zip(chunks, vectors)):
                vec_lit = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
                await conn.execute(
                    """
                    INSERT INTO kb_chunks (document_id, chunk_index, chunk_text, embedding)
                    VALUES ($1, $2, $3, $4::vector)
                    """,
                    doc_id,
                    idx,
                    ch,
                    vec_lit,
                )
    return {"documentId": str(doc_id), "title": title, "chunkCount": len(chunks)}


async def search_kb_chunks_in_db(
    query: str,
    *,
    allowed_workspaces: list[str],
    top_k: int = 5,
    document_title: str | None = None,
) -> dict[str, Any]:
    """
    真实企业知识库双路混合检索（pgvector 512 维语义 + PostgreSQL ILIKE 关键词 RRF 融合重排）：
    - 严禁自动灌入任何 Mock/默认种子数据；空库时如实返回 totalDocuments=0 与 matches=[]；
    - 支持可选 document_title 模糊过滤，确保用户点选或 @ 提及指定制度文档时优先精准命中该文档。
    """
    cleaned_q = (query or "").strip()
    title_filter = (document_title or "").strip()
    title_pat = f"%{title_filter}%" if title_filter else None
    ws_list = list(dict.fromkeys(allowed_workspaces or ["global"]))

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        total_docs = int(
            await conn.fetchval(
                "SELECT COUNT(*) FROM kb_documents WHERE workspace_id = ANY($1::text[])",
                ws_list,
            )
            or 0
        )
        if total_docs == 0:
            return {
                "query": cleaned_q,
                "keywords": [],
                "totalDocuments": 0,
                "empty": True,
                "matches": [],
            }

        q_vec, _ = await asyncio.to_thread(embed_text_512, cleaned_q or title_filter or "企业制度")
        vec_lit = "[" + ",".join(f"{x:.6f}" for x in q_vec) + "]"
        vec_limit = max(top_k * 3, 12)
        kw_terms = _extract_kb_keywords(cleaned_q)

        vec_rows = await conn.fetch(
            """
            SELECT c.id::text AS chunk_id, d.id::text AS doc_id, d.title, d.category, d.workspace_id,
                   c.chunk_index, c.chunk_text,
                   1 - (c.embedding <=> $1::vector) AS similarity
            FROM kb_chunks c
            JOIN kb_documents d ON d.id = c.document_id
            WHERE c.embedding IS NOT NULL
              AND d.workspace_id = ANY($3::text[])
              AND ($4::text IS NULL OR d.title ILIKE $4)
            ORDER BY c.embedding <=> $1::vector ASC
            LIMIT $2
            """,
            vec_lit,
            vec_limit,
            ws_list,
            title_pat,
        )

        kw_rows: list[Any] = []
        if kw_terms:
            patterns = [f"%{t}%" for t in kw_terms]
            kw_rows = await conn.fetch(
                """
                SELECT c.id::text AS chunk_id, d.id::text AS doc_id, d.title, d.category, d.workspace_id,
                       c.chunk_index, c.chunk_text,
                       CASE WHEN c.embedding IS NOT NULL THEN 1 - (c.embedding <=> $1::vector) ELSE 0.0 END AS similarity,
                       (
                           SELECT COUNT(*)
                           FROM unnest($4::text[]) AS pat
                           WHERE c.chunk_text ILIKE pat OR d.title ILIKE pat
                       ) AS kw_hits
                FROM kb_chunks c
                JOIN kb_documents d ON d.id = c.document_id
                WHERE d.workspace_id = ANY($3::text[])
                  AND ($5::text IS NULL OR d.title ILIKE $5)
                  AND (c.chunk_text ILIKE ANY($4::text[]) OR d.title ILIKE ANY($4::text[]))
                ORDER BY kw_hits DESC, similarity DESC
                LIMIT $2
                """,
                vec_lit,
                vec_limit,
                ws_list,
                patterns,
                title_pat,
            )

    # 向量 + 关键词 Reciprocal Rank Fusion (RRF, k=40) 融合重排，兼顾语义召回与专有名词/条款号精准命中
    rrf_k = 40.0
    fused: dict[str, dict[str, Any]] = {}
    for rank, r in enumerate(vec_rows, start=1):
        cid = r["chunk_id"]
        entry = fused.setdefault(
            cid,
            {
                "documentId": r["doc_id"],
                "title": r["title"],
                "category": r["category"],
                "workspaceId": r["workspace_id"],
                "chunkIndex": int(r["chunk_index"] or 0),
                "similarity": round(float(r["similarity"] or 0.0), 3),
                "excerpt": r["chunk_text"],
                "rrfScore": 0.0,
                "matchMode": "vector",
            },
        )
        entry["rrfScore"] += 1.0 / (rrf_k + rank)

    for rank, r in enumerate(kw_rows, start=1):
        cid = r["chunk_id"]
        if cid in fused:
            fused[cid]["rrfScore"] += 1.15 / (rrf_k + rank)
            fused[cid]["matchMode"] = "hybrid"
        else:
            fused[cid] = {
                "documentId": r["doc_id"],
                "title": r["title"],
                "category": r["category"],
                "workspaceId": r["workspace_id"],
                "chunkIndex": int(r["chunk_index"] or 0),
                "similarity": round(float(r["similarity"] or 0.0), 3),
                "excerpt": r["chunk_text"],
                "rrfScore": 1.15 / (rrf_k + rank),
                "matchMode": "keyword",
            }

    ranked = sorted(fused.values(), key=lambda x: (x["rrfScore"], x["similarity"]), reverse=True)[:top_k]
    hits = [
        {
            "documentId": item["documentId"],
            "title": item["title"],
            "category": item["category"],
            "workspaceId": item["workspaceId"],
            "chunkIndex": item["chunkIndex"],
            "similarity": item["similarity"],
            "matchMode": item["matchMode"],
            "excerpt": item["excerpt"],
        }
        for item in ranked
    ]
    return {
        "query": cleaned_q,
        "keywords": kw_terms,
        "totalDocuments": total_docs,
        "empty": False,
        "matches": hits,
    }


class ListKbDocsArgs(BaseModel):
    keyword: str | None = Field(default=None, description="可选标题关键词过滤")
    limit: int = Field(default=20, ge=1, le=50)


@register_tool(
    name="list_kb_docs",
    description="列出当前工作台真实已入库的企业知识库文档清单（标题、分类、切片数、上传人与入库时间）",
    args_model=ListKbDocsArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="research",
)
async def tool_list_kb_docs(args: ListKbDocsArgs, ctx: RunContext) -> ToolResult:
    cur_ws = ctx.workspace_id or "hiring"
    ws_list = list(dict.fromkeys(["global", cur_ws]))
    kw_pat = f"%{args.keyword.strip()}%" if (args.keyword and args.keyword.strip()) else None

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id::text AS id, title, category, workspace_id, source_name, chunk_count, uploaded_by, created_at
            FROM kb_documents
            WHERE workspace_id = ANY($1::text[])
              AND ($2::text IS NULL OR title ILIKE $2)
            ORDER BY created_at DESC
            LIMIT $3
            """,
            ws_list,
            kw_pat,
            args.limit,
        )
    docs = [
        {
            "documentId": r["id"],
            "title": r["title"],
            "category": r["category"],
            "workspaceId": r["workspace_id"],
            "sourceName": r["source_name"],
            "chunkCount": int(r["chunk_count"] or 0),
            "uploadedBy": r["uploaded_by"],
            "createdAt": r["created_at"].isoformat(),
        }
        for r in rows
    ]
    if not docs:
        return ToolResult(
            ok=True,
            summary="当前企业知识库暂未录入任何文档，请先在「知识库与习惯」页面上传真实企业文档。",
            data={"totalDocuments": 0, "empty": True, "documents": []},
        )
    return ToolResult(
        ok=True,
        summary=f"当前企业知识库共有 {len(docs)} 份真实已入库文档",
        data={"totalDocuments": len(docs), "empty": False, "documents": docs},
    )


class SearchKbArgs(BaseModel):
    query: str = Field(..., min_length=2, description="要检索的企业知识库制度条款、流程规范或业务问题")
    document_title: str | None = Field(default=None, description="可选：限定在标题包含该关键词的指定知识库文档内检索")
    top_k: int = Field(default=5, ge=1, le=10)


@register_tool(
    name="search_kb",
    description="在真实已入库的企业知识库中进行 512 维语义向量 + 关键词混合检索（支持按文档标题精准过滤；空库如实返回空结果）",
    args_model=SearchKbArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="research",
)
async def tool_search_kb(args: SearchKbArgs, ctx: RunContext) -> ToolResult:
    cur_ws = ctx.workspace_id or "hiring"
    res = await search_kb_chunks_in_db(
        args.query,
        allowed_workspaces=["global", cur_ws],
        top_k=args.top_k,
        document_title=args.document_title,
    )
    if res["empty"]:
        return ToolResult(
            ok=True,
            summary="当前企业知识库暂未录入任何制度文档，请先在「知识库与习惯」页面上传真实企业文档后再查询。",
            data=res,
        )
    hits = res["matches"]
    if not hits:
        return ToolResult(
            ok=True,
            summary=f"在已入库的 {res['totalDocuments']} 份文档中未检索到与「{args.query[:40]}」匹配的条款，可尝试调用 list_kb_docs 查看现有文档标题或更换关键词。",
            data=res,
        )
    return ToolResult(
        ok=True,
        summary=f"企业知识库混合检索命中 {len(hits)} 条真实条款（库内共 {res['totalDocuments']} 份文档）",
        data=res,
    )


class ProposeIngestKbArgs(BaseModel):
    title: str = Field(..., min_length=2, description="制度或知识文档标题")
    content_text: str = Field(..., min_length=10, description="制度正文内容")
    category: str = Field(default="hr_policy", description="分类标签，如 hr_policy / compensation / tech_guide")


@register_tool(
    name="propose_ingest_kb_doc",
    description="生成将新企业制度或手册文档写入企业向量知识库的提案（仅限 HR 管理员）",
    args_model=ProposeIngestKbArgs,
    risk=Risk.COMPUTE,
    roles=ADMIN_ONLY,
    domain="research",
)
async def tool_propose_ingest_kb(args: ProposeIngestKbArgs, _ctx: RunContext) -> ToolResult:
    proposal = ActionProposal(
        action_name="ingest_kb_doc",
        args={"title": args.title, "contentText": args.content_text, "category": args.category},
        summary=f"将文档「{args.title}」入库企业知识库",
        preview={"标题": args.title, "分类": args.category, "字数": f"{len(args.content_text)} 字"},
        editable_fields=["title", "category"],
    )
    return ToolResult(ok=True, summary=proposal.summary, data=proposal.to_dict(), proposals=[proposal])


class WebSearchArgs(BaseModel):
    query: str = Field(..., min_length=2, description="公开互联网检索词（严禁包含任何候选人姓名或隐私）")
    top_k: int = Field(default=5, ge=1, le=8)


@register_tool(
    name="web_search",
    description="联网检索行业薪酬趋势、公开企业背景、技术概念或市场动态（若当前会话已加载候选人数据将自动禁用以防外泄）",
    args_model=WebSearchArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="research",
    reads_untrusted=True,
    touches_external_network=True,
    taints=frozenset({"web_content"}),
)
async def tool_web_search(args: WebSearchArgs, ctx: RunContext) -> ToolResult:
    if ctx.taint.candidate_data:
        return ToolResult(
            ok=False,
            summary="安全策略拦截：当前任务包含候选人内部数据，禁止发起外部联网搜索",
        )

    clean_q, had_pii = scrub_text_pii_with_flag(args.query)
    if had_pii:
        ctx.taint.pii_blocked = True

    settings = get_settings()
    await write_agent_audit_log(
        action="agent_web_search",
        role_mode=ctx.role_mode,
        view_epoch=ctx.view_epoch,
        reason=f"智能体执行外部联网搜索：{clean_q[:80]}",
        details={"query": clean_q[:120], "threadId": ctx.thread_id},
        job_id=ctx.active_job_id,
    )

    # 1. 若配置了 Tavily API Key，优先走 Tavily 返回结构化来源 URL
    tavily_key = (settings.tavily_api_key or "").strip()
    if tavily_key and not tavily_key.startswith("replace-"):
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                r = await client.post(
                    "https://api.tavily.com/search",
                    json={
                        "api_key": tavily_key,
                        "query": clean_q,
                        "max_results": args.top_k,
                        "include_answer": True,
                    },
                )
                if r.status_code == 200:
                    payload = r.json()
                    results = [
                        {
                            "title": item.get("title", ""),
                            "url": item.get("url", ""),
                            "snippet": str(item.get("content", ""))[:260],
                        }
                        for item in (payload.get("results") or [])[: args.top_k]
                    ]
                    inj = any(detect_prompt_injection(x["snippet"])[0] for x in results)
                    return ToolResult(
                        ok=True,
                        summary=f"Tavily 联网检索返回 {len(results)} 条结构化来源",
                        data={"provider": "tavily", "answer": payload.get("answer", ""), "sources": results},
                        detected_injection=inj,
                    )
        except Exception:
            pass

    # 2. 默认走阿里云百炼内置联网检索（qwen4-max enable_search）
    dash_res = await call_dashscope_builtin_search(clean_q, taint=ctx.taint)
    if dash_res is not None:
        inj, _ = detect_prompt_injection(dash_res.get("answer", ""))
        return ToolResult(
            ok=True,
            summary=f"已完成联网检索（引擎：{dash_res['provider']}）",
            data=dash_res,
            detected_injection=inj,
        )

    return ToolResult(
        ok=False,
        summary="当前环境未配置可用联网搜索引擎或额度已用尽",
        hint="请基于已有企业知识库或通用行业常识回答，并注明未获取实时网页。",
    )


def _is_safe_public_url(raw_url: str) -> tuple[bool, str]:
    try:
        parsed = urlparse(raw_url)
    except Exception:
        return False, "URL 格式非法"
    if parsed.scheme not in ("https", "http"):
        return False, "仅允许访问 http/https 公开网页"
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "0.0.0.0") or host.endswith(".local") or host.endswith(".internal"):
        return False, "禁止访问本地或内网主机地址（SSRF 防护）"
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip_obj = ipaddress.ip_address(info[4][0])
            if (
                ip_obj.is_private
                or ip_obj.is_loopback
                or ip_obj.is_link_local
                or ip_obj.is_reserved
                or ip_obj.is_multicast
            ):
                return False, f"禁止访问内网或保留网段地址 ({ip_obj})"
    except Exception:
        return False, "域名无法解析为合法公网地址"
    return True, ""


class FetchUrlArgs(BaseModel):
    url: str = Field(..., description="公开网页 https:// URL")


@register_tool(
    name="fetch_url",
    description="抓取指定公网 URL 的纯文本正文摘要（内置 SSRF 内网地址阻断与越狱指令扫描）",
    args_model=FetchUrlArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="research",
    reads_untrusted=True,
    touches_external_network=True,
    taints=frozenset({"web_content"}),
)
async def tool_fetch_url(args: FetchUrlArgs, ctx: RunContext) -> ToolResult:
    if ctx.taint.candidate_data:
        return ToolResult(ok=False, summary="安全策略拦截：当前会话含候选人内部数据，禁止访问外部 URL")

    safe, reason = _is_safe_public_url(args.url)
    if not safe:
        return ToolResult(ok=False, summary=f"URL 安全校验拒绝：{reason}")

    try:
        async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
            resp = await client.get(args.url, headers={"User-Agent": "HireJudge-ResearchBot/2.0"})
        raw_html = resp.text[:60000]
    except Exception as exc:
        return ToolResult(ok=False, summary=f"网页抓取失败: {exc}")

    no_scripts = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw_html, flags=re.DOTALL | re.IGNORECASE)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", no_scripts))
    plain = re.sub(r"\s+", " ", plain).strip()[:3000]
    inj, _ = detect_prompt_injection(plain)

    return ToolResult(
        ok=True,
        summary=f"已读取网页正文（HTTP {resp.status_code}，截取 {len(plain)} 字符）",
        data={"url": args.url, "statusCode": resp.status_code, "excerpt": plain},
        detected_injection=inj,
    )
