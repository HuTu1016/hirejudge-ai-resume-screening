"""
ResearchAgent 工具集（domain='research'，共 4 个只读/计算工具，物理零写权限）：
1. 企业内部规章制度知识库检索（search_kb）：复用 BAAI/bge-small-zh-v1.5 512 维向量与 pgvector，首次查询若库为空自动初始化默认 HR 制度样例；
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

_DEFAULT_KB_SEEDS: tuple[tuple[str, str, str], ...] = (
    (
        "企业试用期、转正考核与薪酬社保制度（2026版）",
        "hr_policy",
        (
            "1. 试用期期限：劳动合同期限三年以上或无固定期限的，试用期默认 3 个月（最长不超过 6 个月）；"
            "合同期限一年以上不满三年的，试用期不超过 2 个月。\n"
            "2. 试用期薪资与五险一金：技术研发与核心骨干岗位试用期薪资默认按正式月薪 100% 发放（常规岗位不低于 80%~100%）；"
            "入职当月即按全额基数足额缴纳五险一金（住房公积金个人与企业缴纳比例均为 12%）。\n"
            "3. 转正答辩：入职满 75 天触发转正述职，由直属主管与 HRBP 双重评议通过后按期转正。"
        ),
    ),
    (
        "企业职级体系（P5-P9）与招聘定薪规范",
        "compensation",
        (
            "1. 职级对标：P5（初级专员/应届校招，月薪 12k-18k）、P6（高级工程师/独立骨干，月薪 20k-32k）、"
            "P7（技术专家/团队负责人，月薪 33k-50k）、P8（资深架构师/业务总监，月薪 50k-75k）。\n"
            "2. 年终绩效奖金：标准绩效目标为 2~4 个月基本月薪（14~16 薪制）。\n"
            "3. Offer 审批权限：所有正式 Offer 必须经【用人部门负责人 -> HRBP 负责人】二级串行审批通过后方可签发电子录用通知书。"
        ),
    ),
    (
        "员工内部推荐（伯乐奖）与年假考勤制度",
        "benefits",
        (
            "1. 社招内推伯乐奖金：成功内推 P6 候选人且顺利通过试用期转正，发放内推奖金 5,000 元；P7 及以上发放 10,000~15,000 元（入职发 50%，转正发 50%）。\n"
            "2. 带薪年休假：除法定年假（5~15 天）外，司龄每满 1 年额外增加 1 天企业福利年假，上限 20 天；实行弹性工作制。"
        ),
    ),
)


def _chunk_kb_text(text: str, max_len: int = 420) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n{2,}|\r\n\r\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paras:
        if len(buf) + len(p) + 1 <= max_len:
            buf = f"{buf}\n{p}".strip() if buf else p
        else:
            if buf:
                chunks.append(buf)
            for start in range(0, len(p), max_len):
                chunks.append(p[start : start + max_len])
            buf = ""
    if buf:
        chunks.append(buf)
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


async def _ensure_default_kb_seeded() -> None:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        cnt = await conn.fetchval("SELECT count(*) FROM kb_documents")
    if int(cnt or 0) > 0:
        return
    for title, cat, body in _DEFAULT_KB_SEEDS:
        await ingest_kb_document_to_db(
            title=title,
            content_text=body,
            category=cat,
            source_name="builtin_handbook",
            uploaded_by="system_seed",
        )


class SearchKbArgs(BaseModel):
    query: str = Field(..., min_length=2, description="要检索的企业规章制度、考勤年假、试用期社保、职级定薪或内推政策问题")
    top_k: int = Field(default=4, ge=1, le=8)


@register_tool(
    name="search_kb",
    description="在企业内部规章制度知识库（试用期、五险一金、职级薪资带、内推奖金、年假考勤等）中进行 512 维语义向量检索",
    args_model=SearchKbArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="research",
)
async def tool_search_kb(args: SearchKbArgs, ctx: RunContext) -> ToolResult:
    await _ensure_default_kb_seeded()
    q_vec, _ = await asyncio.to_thread(embed_text_512, args.query)
    vec_lit = "[" + ",".join(f"{x:.6f}" for x in q_vec) + "]"
    cur_ws = ctx.workspace_id or "hiring"

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT d.id::text AS doc_id, d.title, d.category, d.workspace_id, c.chunk_index, c.chunk_text,
                   1 - (c.embedding <=> $1::vector) AS similarity
            FROM kb_chunks c
            JOIN kb_documents d ON d.id = c.document_id
            WHERE c.embedding IS NOT NULL
              AND d.workspace_id IN ('global', $3)
            ORDER BY c.embedding <=> $1::vector ASC
            LIMIT $2
            """,
            vec_lit,
            args.top_k,
            cur_ws,
        )

    hits = [
        {
            "documentId": r["doc_id"],
            "title": r["title"],
            "category": r["category"],
            "workspaceId": r["workspace_id"],
            "similarity": round(float(r["similarity"] or 0.0), 3),
            "excerpt": r["chunk_text"],
        }
        for r in rows
    ]
    return ToolResult(
        ok=True,
        summary=f"企业知识库命中 {len(hits)} 条制度条款",
        data={"query": args.query, "matches": hits},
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
