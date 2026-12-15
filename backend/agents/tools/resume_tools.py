"""
ResumeAgent 工具集（domain='resume'，共 6 个只读/计算工具，物理零写权限）：
所有文本读取均源自已过 PII 前置闸门的脱敏字段（resumes.sanitized_* / resume_chunks），
绝不读取原始未脱敏文件字节，绝不触碰 candidate_pii_vault！
"""

import json
import re
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from agents.copilot_tools import tool_get_candidate_evidence
from agents.runtime.context import RunContext
from agents.runtime.guards import normalize_candidate_code
from agents.runtime.registry import ALL_ROLES, Risk, ToolResult, register_tool
from db.pool import get_db_pool
from pipeline.parser import count_effective_chars
from pipeline.verifier import compute_union_experience_years, detect_prompt_injection

_DATE_RANGE_RE = re.compile(
    r"((?:19|20)\d\d\s*[-./年]\s*(?:1[0-2]|0?[1-9]))\s*(?:[-~—至到]+)\s*((?:19|20)\d\d\s*[-./年]\s*(?:1[0-2]|0?[1-9])|至今|现在|present)",
    re.IGNORECASE,
)


def _as_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        try:
            obj = json.loads(val)
            return obj if isinstance(obj, list) else []
        except Exception:
            return []
    return []


async def _resolve_resume_row(
    conn: Any,
    job_id: str | None,
    candidate_id: str | None,
    candidate_code: str | None,
) -> Any:
    if candidate_id:
        try:
            cid = UUID(candidate_id.strip())
            row = await conn.fetchrow("SELECT * FROM resumes WHERE id = $1", cid)
            if row:
                return row
        except ValueError:
            pass
    norm_code = normalize_candidate_code(candidate_code)
    if norm_code and job_id:
        try:
            jid = UUID(job_id.strip())
            row = await conn.fetchrow(
                "SELECT * FROM resumes WHERE job_id = $1 AND UPPER(candidate_code) = $2 AND is_archived = FALSE",
                jid,
                norm_code,
            )
            if row:
                return row
        except ValueError:
            pass
    if norm_code:
        return await conn.fetchrow(
            "SELECT * FROM resumes WHERE UPPER(candidate_code) = $1 AND is_archived = FALSE ORDER BY updated_at DESC LIMIT 1",
            norm_code,
        )
    return None


class GetParseReportArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传默认当前岗位）")
    candidate_code: str | None = Field(default=None, description="可选，指定候选人匿名编号（如 候选人 001 或 CAND-001）")


@register_tool(
    name="get_parse_report",
    description="获取简历解析质量元数据（文件类型、是否走过 OCR、每页切片字符密度）及岗位隔离区异常文件摘要（不返回原文）",
    args_model=GetParseReportArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="resume",
)
async def tool_get_parse_report(args: GetParseReportArgs, ctx: RunContext) -> ToolResult:
    jid_raw = (args.job_id or ctx.active_job_id or "").strip()
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await _resolve_resume_row(conn, jid_raw, ctx.active_candidate_id if not args.candidate_code else None, args.candidate_code)
        quarantined_list: list[dict[str, Any]] = []
        if jid_raw:
            try:
                q_rows = await conn.fetch(
                    """
                    SELECT id::text AS id, masked_filename, reason_code, reason_text, resolved
                    FROM quarantined_documents
                    WHERE job_id = $1
                    ORDER BY created_at DESC LIMIT 10
                    """,
                    UUID(jid_raw),
                )
                quarantined_list = [dict(r) for r in q_rows]
            except ValueError:
                pass

        if row is None:
            return ToolResult(
                ok=True,
                summary=f"未指定单个候选人，当前岗位隔离区共有 {len(quarantined_list)} 份异常文档",
                data={"candidateParse": None, "quarantinedDocuments": quarantined_list},
            )

        chunk_rows = await conn.fetch(
            """
            SELECT page_number, section_type, length(chunk_text) AS char_len, chunk_text
            FROM resume_chunks WHERE resume_id = $1 ORDER BY chunk_index ASC
            """,
            row["id"],
        )
        page_stats: dict[int, int] = {}
        for cr in chunk_rows:
            pno = int(cr["page_number"] or 1)
            page_stats[pno] = page_stats.get(pno, 0) + count_effective_chars(cr["chunk_text"] or "")

    low_density_pages = [p for p, cnt in page_stats.items() if cnt < 80]
    return ToolResult(
        ok=True,
        summary=f"{row['candidate_code']} 解析报告：来源={row['parse_source']}，共 {len(chunk_rows)} 个切片，低字符密度页={low_density_pages}",
        data={
            "candidateId": str(row["id"]),
            "candidateCode": row["candidate_code"],
            "fileType": row["file_type"],
            "parseSource": row["parse_source"],
            "pageEffectiveChars": page_stats,
            "lowDensityPages": low_density_pages,
            "quarantinedDocuments": quarantined_list,
        },
    )


class GetSanitizedSectionsArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人匿名编号，如 候选人 001 或 CAND-001（不传取当前打开的候选人）")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="get_sanitized_sections",
    description="读取候选人已脱敏的结构化履历章节、明文院校学历与合并总工龄",
    args_model=GetSanitizedSectionsArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="resume",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_get_sanitized_sections(args: GetSanitizedSectionsArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
    if row is None:
        return ToolResult(
            ok=False,
            summary="未定位到目标候选人脱敏简历",
            hint="请传入有效的候选人编号（如 候选人 001）。",
        )

    inj_hit, _ = detect_prompt_injection(row["sanitized_full_text"] or "")
    sections = _as_list(row["sanitized_sections"])
    evidences: list[dict[str, Any]] = []
    for sec in sections[:6]:
        if isinstance(sec, dict):
            desc = str(sec.get("description") or "").strip()
            if desc:
                evidences.append(
                    {
                        "candidateId": str(row["id"]),
                        "candidateCode": row["candidate_code"],
                        "section": str(sec.get("org") or sec.get("period") or "履历章节"),
                        "quote": desc[:140],
                    }
                )

    return ToolResult(
        ok=True,
        summary=f"已获取 {row['candidate_code']} 的 {len(sections)} 段脱敏履历章节",
        data={
            "candidateId": str(row["id"]),
            "candidateCode": row["candidate_code"],
            "school": row["school_plaintext"],
            "education": row["education_plaintext"],
            "totalYears": float(row["total_years"] or 0.0),
            "sections": sections,
        },
        evidences=evidences,
        detected_injection=inj_hit,
    )


class SearchEvidenceArgs(BaseModel):
    query: str = Field(..., min_length=1, description="要核实的技能、项目关键词或具体问题")
    candidate_code: str | None = Field(default=None, description="候选人匿名编号，如 候选人 001 或 CAND-001")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="search_evidence",
    description="在候选人脱敏切片库（pgvector 512维 + 关键词）中检索与问题最匹配的原文证据片段",
    args_model=SearchEvidenceArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="resume",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_resume_search_evidence(args: SearchEvidenceArgs, ctx: RunContext) -> ToolResult:
    res = await tool_get_candidate_evidence(
        job_id=args.job_id or ctx.active_job_id,
        candidate_id=ctx.active_candidate_id if not args.candidate_code else None,
        candidate_code=args.candidate_code,
        query=args.query,
    )
    found = bool(res.data.get("found"))
    inj = any(detect_prompt_injection(str(e.get("quote") or ""))[0] for e in res.evidences)
    return ToolResult(
        ok=found,
        summary=res.summary,
        data=res.data,
        evidences=res.evidences,
        error=None if found else res.summary,
        hint=None if found else "请确认 candidate_code 是否属于当前岗位。",
        detected_injection=inj,
    )


class AuditTimelineArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人匿名编号，如 候选人 001 或 CAND-001")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="audit_timeline",
    description="审计候选人工作与教育时间线：计算区间并集去重净工龄、识别重叠兼职段与超过 6 个月的空窗期",
    args_model=AuditTimelineArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="resume",
    reads_untrusted=True,
    taints=frozenset({"candidate_data"}),
)
async def tool_audit_timeline(args: AuditTimelineArgs, ctx: RunContext) -> ToolResult:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await _resolve_resume_row(
            conn,
            args.job_id or ctx.active_job_id,
            ctx.active_candidate_id if not args.candidate_code else None,
            args.candidate_code,
        )
    if row is None:
        return ToolResult(ok=False, summary="未找到目标候选人", hint="请传入有效的 candidate_code。")

    text = row["sanitized_full_text"] or ""
    raw_intervals = [(m.group(1), m.group(2)) for m in _DATE_RANGE_RE.finditer(text)]
    union_years = compute_union_experience_years(raw_intervals)

    def _ym(s: str) -> int | None:
        if any(w in s.lower() for w in ("至今", "现在", "present")):
            return 2026 * 12 + 12
        nums = re.findall(r"\d+", s)
        if len(nums) >= 2:
            return int(nums[0]) * 12 + int(nums[1])
        return None

    parsed_ranges: list[tuple[int, int, str, str]] = []
    for s_raw, e_raw in raw_intervals:
        sm, em = _ym(s_raw), _ym(e_raw)
        if sm and em and em >= sm:
            parsed_ranges.append((sm, em, s_raw, e_raw))
    parsed_ranges.sort(key=lambda x: (x[0], x[1]))

    overlaps: list[str] = []
    gaps: list[str] = []
    for i in range(len(parsed_ranges) - 1):
        cur_s, cur_e, cs_txt, ce_txt = parsed_ranges[i]
        nxt_s, nxt_e, ns_txt, ne_txt = parsed_ranges[i + 1]
        if nxt_s < cur_e:
            overlaps.append(f"{cs_txt}~{ce_txt} 与 {ns_txt}~{ne_txt} 存在 {cur_e - nxt_s} 个月重叠")
        elif nxt_s - cur_e > 6:
            gaps.append(f"{ce_txt} 至 {ns_txt} 之间存在 {nxt_s - cur_e} 个月空窗期")

    return ToolResult(
        ok=True,
        summary=f"{row['candidate_code']} 时间线审计：去重净跨度 {union_years} 年，重叠 {len(overlaps)} 处，空窗 {len(gaps)} 处",
        data={
            "candidateCode": row["candidate_code"],
            "recordedYears": float(row["total_years"] or 0.0),
            "unionSpanYears": union_years,
            "intervalsFound": [f"{a}~{b}" for a, b in raw_intervals],
            "overlaps": overlaps,
            "gapsOver6Months": gaps,
        },
    )


class CheckDuplicateArgs(BaseModel):
    job_id: str | None = Field(default=None, description="岗位 UUID（不传默认当前岗位）")


@register_tool(
    name="check_duplicate",
    description="检查指定岗位下是否存在同人重复投递、身份哈希一致的历史版本或队列中挂起的 person_conflict 冲突项",
    args_model=CheckDuplicateArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="resume",
    taints=frozenset({"candidate_data"}),
)
async def tool_check_duplicate(args: CheckDuplicateArgs, ctx: RunContext) -> ToolResult:
    jid_raw = (args.job_id or ctx.active_job_id or "").strip()
    if not jid_raw:
        return ToolResult(ok=False, summary="未指定岗位 ID", hint="请先指定 job_id。")
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        pending_conflicts = await conn.fetch(
            """
            SELECT id::text AS item_id, batch_id::text AS batch_id, display_code, error_message
            FROM batch_task_items
            WHERE job_id = $1 AND stage = 'person_conflict'
            ORDER BY updated_at DESC
            """,
            UUID(jid_raw),
        )
        dup_identities = await conn.fetch(
            """
            SELECT candidate_identity_hash, array_agg(candidate_code) AS codes
            FROM resumes
            WHERE job_id = $1 AND candidate_identity_hash IS NOT NULL AND is_archived = FALSE
            GROUP BY candidate_identity_hash
            HAVING count(*) > 1
            """,
            UUID(jid_raw),
        )
    return ToolResult(
        ok=True,
        summary=f"发现 {len(pending_conflicts)} 项待决冲突，{len(dup_identities)} 组同人多份记录",
        data={
            "pendingQueueConflicts": [dict(r) for r in pending_conflicts],
            "duplicateIdentityGroups": [list(r["codes"]) for r in dup_identities],
        },
    )


class SuggestReparseArgs(BaseModel):
    candidate_code: str | None = Field(default=None, description="候选人代号")
    job_id: str | None = Field(default=None, description="岗位 UUID")


@register_tool(
    name="suggest_reparse",
    description="基于统一确定性阈值（单页有效字符 < 80 且未走 OCR）评估某份文档是否符合高精度 OCR 补析条件",
    args_model=SuggestReparseArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="resume",
)
async def tool_suggest_reparse(args: SuggestReparseArgs, ctx: RunContext) -> ToolResult:
    report = await tool_get_parse_report(
        GetParseReportArgs(job_id=args.job_id, candidate_code=args.candidate_code),
        ctx,
    )
    c_info = report.data.get("candidateParse") if "candidateParse" in report.data else report.data
    low_pages = c_info.get("lowDensityPages") or [] if isinstance(c_info, dict) else []
    parse_src = c_info.get("parseSource") if isinstance(c_info, dict) else "text"
    qualifies = bool(low_pages) and parse_src != "ocr"
    return ToolResult(
        ok=True,
        summary="符合确定性补跑 OCR 规则" if qualifies else "当前文本层完整或已完成 OCR，无需重复解析",
        data={
            "qualifiesForDeterministicOcr": qualifies,
            "lowDensityPages": low_pages,
            "currentParseSource": parse_src,
        },
    )
