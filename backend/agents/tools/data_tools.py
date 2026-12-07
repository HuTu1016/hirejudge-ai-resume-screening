"""
DataAgent 工具集（domain='data'，共 4 个通用办公文档与受限表格分析工具）：
摆脱“仅限简历”边界，支持读取用户上传的任意 Excel (.xlsx)、CSV、Word (.docx)、PDF、Markdown/TXT，
使用纯 Python + openpyxl/csv 受限算子（filter / group_by / sort / top_n / pivot / describe）做精准统计并导出结果文件。
物理禁用 eval/exec 任意代码执行（R16），且所有文本读取自动过轻量 PII 清洗闸门。
"""

import csv
import io
from pathlib import Path
import statistics
from typing import Any, Literal
from uuid import UUID, uuid4

from docx import Document
import openpyxl
from pydantic import BaseModel, Field
import pymupdf as fitz

from agents.runtime.context import RunContext
from agents.runtime.guards import scrub_text_pii_with_flag
from agents.runtime.registry import ALL_ROLES, Risk, ToolResult, register_tool
from core.config import get_settings
from db.pool import get_db_pool


async def _load_agent_file_row(file_id: str | None, ctx: RunContext) -> dict[str, Any] | None:
    fid_raw = (file_id or (ctx.file_ids[0] if ctx.file_ids else "") or "").strip()
    if not fid_raw:
        return None
    try:
        fid = UUID(fid_raw)
    except ValueError:
        return None
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM agent_files WHERE id = $1", fid)
    return dict(row) if row else None


def _load_tabular_rows(file_path: Path, ext: str, sheet_name: str | None = None) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    """从 .xlsx 或 .csv 解析 (列名列表, 字典行列表, 所有Sheet名列表)。"""
    if ext == "csv":
        raw = file_path.read_bytes()
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            text = raw.decode("utf-8", errors="ignore")
        reader = csv.DictReader(io.StringIO(text))
        headers = [h.strip() for h in (reader.fieldnames or []) if h]
        rows = [{k.strip(): v for k, v in r.items() if k} for r in reader]
        return headers, rows, ["CSV"]

    wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
    sheets = list(wb.sheetnames)
    ws = wb[sheet_name] if (sheet_name and sheet_name in sheets) else wb[sheets[0]]
    all_rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not all_rows:
        return [], [], sheets
    headers = [str(h if h is not None else f"col_{i}").strip() for i, h in enumerate(all_rows[0], start=1)]
    dict_rows: list[dict[str, Any]] = []
    for r in all_rows[1:]:
        if all(cell is None or str(cell).strip() == "" for cell in r):
            continue
        item = {}
        for idx, h in enumerate(headers):
            val = r[idx] if idx < len(r) else None
            if isinstance(val, str):
                val, _ = scrub_text_pii_with_flag(val)
            item[h] = val
        dict_rows.append(item)
    return headers, dict_rows, sheets


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").rstrip("%")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


class ReadOfficeFileArgs(BaseModel):
    file_id: str | None = Field(default=None, description="上传附件的 fileId（不传默认读取当前会话最新附件）")
    sheet_name: str | None = Field(default=None, description="Excel 可选指定工作表名称")
    max_chars: int = Field(default=3000, ge=300, le=8000)


@register_tool(
    name="read_office_file",
    description="读取通用办公附件（支持 .xlsx / .csv / .docx / .pdf / .md / .txt）的文本摘要或表格前 15 行预览",
    args_model=ReadOfficeFileArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="data",
)
async def tool_read_office_file(args: ReadOfficeFileArgs, ctx: RunContext) -> ToolResult:
    frow = await _load_agent_file_row(args.file_id, ctx)
    if frow is None:
        return ToolResult(ok=False, summary="未找到可读取的附件", hint="请先通过附件上传接口上传办公文档或传入有效的 file_id。")

    fpath = Path(frow["stored_path"])
    if not fpath.exists():
        return ToolResult(ok=False, summary="附件物理文件不存在")

    ext = str(frow["file_ext"]).lower().lstrip(".")
    if ext in ("xlsx", "csv"):
        headers, rows, sheets = _load_tabular_rows(fpath, ext, args.sheet_name)
        return ToolResult(
            ok=True,
            summary=f"已读取表格「{frow['original_name']}」：共 {len(rows)} 行，{len(headers)} 列",
            data={
                "fileId": str(frow["id"]),
                "fileName": frow["original_name"],
                "sheets": sheets,
                "columns": headers,
                "rowCount": len(rows),
                "sampleRows": rows[:15],
            },
        )

    if ext == "docx":
        doc = Document(str(fpath))
        paras = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        raw_txt = "\n".join(paras)
    elif ext == "pdf":
        pdf_doc = fitz.open(str(fpath))
        raw_txt = "\n".join(page.get_text("text") for page in pdf_doc)
        pdf_doc.close()
    else:
        raw_txt = fpath.read_text(encoding="utf-8", errors="ignore")

    clean_txt, _ = scrub_text_pii_with_flag(raw_txt)
    return ToolResult(
        ok=True,
        summary=f"已读取文档「{frow['original_name']}」（共 {len(clean_txt)} 字符）",
        data={
            "fileId": str(frow["id"]),
            "fileName": frow["original_name"],
            "totalChars": len(clean_txt),
            "contentPreview": clean_txt[: args.max_chars],
        },
    )


class ProfileTableArgs(BaseModel):
    file_id: str | None = Field(default=None, description="表格附件 fileId")
    sheet_name: str | None = Field(default=None, description="可选 Sheet 名称")


@register_tool(
    name="profile_table",
    description="扫描 Excel 或 CSV 表格结构，输出每一列的数据类型、非空率、数值列均值/最小/最大值与分类列高频取值",
    args_model=ProfileTableArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="data",
)
async def tool_profile_table(args: ProfileTableArgs, ctx: RunContext) -> ToolResult:
    frow = await _load_agent_file_row(args.file_id, ctx)
    if frow is None:
        return ToolResult(ok=False, summary="未找到表格附件", hint="请先上传 .xlsx 或 .csv 文件。")
    ext = str(frow["file_ext"]).lower().lstrip(".")
    if ext not in ("xlsx", "csv"):
        return ToolResult(ok=False, summary=f"文件格式 {ext} 不是表格，请改用 read_office_file。")

    headers, rows, sheets = _load_tabular_rows(Path(frow["stored_path"]), ext, args.sheet_name)
    col_profiles: list[dict[str, Any]] = []
    for col in headers:
        vals = [r.get(col) for r in rows if r.get(col) is not None and str(r.get(col)).strip() != ""]
        nums = [n for v in vals if (n := _to_float(v)) is not None]
        if nums and len(nums) >= max(1, int(len(vals) * 0.7)):
            col_profiles.append(
                {
                    "column": col,
                    "type": "numeric",
                    "nonNullCount": len(vals),
                    "sum": round(sum(nums), 2),
                    "mean": round(statistics.mean(nums), 2),
                    "min": round(min(nums), 2),
                    "max": round(max(nums), 2),
                }
            )
        else:
            counts: dict[str, int] = {}
            for v in vals:
                sv = str(v).strip()
                counts[sv] = counts.get(sv, 0) + 1
            top_vals = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:5]
            col_profiles.append(
                {
                    "column": col,
                    "type": "categorical",
                    "nonNullCount": len(vals),
                    "uniqueCount": len(counts),
                    "topValues": [{"value": k, "count": c} for k, c in top_vals],
                }
            )

    return ToolResult(
        ok=True,
        summary=f"表格「{frow['original_name']}」画像完成：{len(rows)} 行 × {len(headers)} 列",
        data={"fileName": frow["original_name"], "sheets": sheets, "rowCount": len(rows), "columns": col_profiles},
    )


class AnalyzeTableArgs(BaseModel):
    file_id: str | None = Field(default=None, description="表格附件 fileId")
    sheet_name: str | None = Field(default=None)
    operation: Literal["group_by", "filter", "sort", "top_n", "pivot", "describe"] = Field(
        ...,
        description="受限表格算子：group_by(分组聚合) / filter(条件过滤) / sort(排序) / top_n(前N名) / pivot(二维交叉透视) / describe(数值统计)",
    )
    group_column: str | None = Field(default=None, description="group_by 或 pivot 的行分组列名")
    pivot_column: str | None = Field(default=None, description="pivot 的列分组列名")
    target_column: str | None = Field(default=None, description="数值聚合、排序或过滤的目标列名")
    agg_func: Literal["sum", "mean", "count", "min", "max"] = Field(default="sum", description="聚合函数")
    filter_op: Literal["eq", "contains", "gt", "gte", "lt", "lte"] = Field(default="eq")
    filter_value: str | float | None = Field(default=None)
    descending: bool = Field(default=True)
    limit: int = Field(default=20, ge=1, le=100)


@register_tool(
    name="analyze_table",
    description="在安全受限算子集（group_by / filter / sort / top_n / pivot / describe）内对 Excel/CSV 执行精确统计计算",
    args_model=AnalyzeTableArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="data",
)
async def tool_analyze_table(args: AnalyzeTableArgs, ctx: RunContext) -> ToolResult:
    frow = await _load_agent_file_row(args.file_id, ctx)
    if frow is None:
        return ToolResult(ok=False, summary="未找到表格文件", hint="请先上传 .xlsx 或 .csv 附件。")
    ext = str(frow["file_ext"]).lower().lstrip(".")
    if ext not in ("xlsx", "csv"):
        return ToolResult(ok=False, summary="仅支持对 .xlsx 或 .csv 执行表格算子分析")

    headers, rows, _ = _load_tabular_rows(Path(frow["stored_path"]), ext, args.sheet_name)
    if not rows:
        return ToolResult(ok=True, summary="表格为空（0 行数据）", data={"rows": []})

    def _agg(values: list[Any]) -> float | int:
        if args.agg_func == "count":
            return len(values)
        nums = [n for v in values if (n := _to_float(v)) is not None]
        if not nums:
            return 0.0
        if args.agg_func == "sum":
            return round(sum(nums), 2)
        if args.agg_func == "mean":
            return round(statistics.mean(nums), 2)
        if args.agg_func == "min":
            return round(min(nums), 2)
        return round(max(nums), 2)

    if args.operation == "describe":
        return await tool_profile_table(ProfileTableArgs(file_id=str(frow["id"]), sheet_name=args.sheet_name), ctx)

    if args.operation == "filter":
        col = args.target_column or (headers[0] if headers else "")
        if col not in headers:
            return ToolResult(ok=False, summary=f"列名 '{col}' 不存在", hint=f"可用列名：{headers}")
        matched: list[dict[str, Any]] = []
        f_num = _to_float(args.filter_value)
        f_str = str(args.filter_value or "").strip().lower()
        for r in rows:
            cell = r.get(col)
            c_num = _to_float(cell)
            c_str = str(cell or "").strip().lower()
            ok = False
            if args.filter_op == "eq":
                ok = (c_num == f_num) if (c_num is not None and f_num is not None) else (c_str == f_str)
            elif args.filter_op == "contains":
                ok = f_str in c_str
            elif c_num is not None and f_num is not None:
                if args.filter_op == "gt":
                    ok = c_num > f_num
                elif args.filter_op == "gte":
                    ok = c_num >= f_num
                elif args.filter_op == "lt":
                    ok = c_num < f_num
                elif args.filter_op == "lte":
                    ok = c_num <= f_num
            if ok:
                matched.append(r)
        return ToolResult(
            ok=True,
            summary=f"条件过滤命中 {len(matched)}/{len(rows)} 行",
            data={"matchedCount": len(matched), "rows": matched[: args.limit]},
        )

    if args.operation in ("sort", "top_n"):
        col = args.target_column or (headers[-1] if headers else "")
        if col not in headers:
            return ToolResult(ok=False, summary=f"排序列 '{col}' 不存在", hint=f"可用列名：{headers}")
        sorted_rows = sorted(
            rows,
            key=lambda r: (_to_float(r.get(col)) is not None, _to_float(r.get(col)) or str(r.get(col) or "")),
            reverse=args.descending,
        )
        out = sorted_rows[: args.limit]
        return ToolResult(
            ok=True,
            summary=f"按「{col}」{'降序' if args.descending else '升序'}排列前 {len(out)} 行",
            data={"rows": out},
        )

    if args.operation == "group_by":
        gcol = args.group_column or (headers[0] if headers else "")
        if gcol not in headers:
            return ToolResult(ok=False, summary=f"分组列 '{gcol}' 不存在", hint=f"可用列名：{headers}")
        tcol = args.target_column
        if tcol and tcol not in headers and args.agg_func != "count":
            return ToolResult(ok=False, summary=f"聚合列 '{tcol}' 不存在", hint=f"可用列名：{headers}")

        buckets: dict[str, list[Any]] = {}
        for r in rows:
            gkey = str(r.get(gcol) if r.get(gcol) is not None else "(空)").strip() or "(空)"
            buckets.setdefault(gkey, []).append(r.get(tcol) if tcol else 1)

        agg_rows = [
            {gcol: k, f"{args.agg_func}({tcol or '*'})": _agg(vals), "rowCount": len(vals)}
            for k, vals in buckets.items()
        ]
        val_key = f"{args.agg_func}({tcol or '*'})"
        agg_rows.sort(key=lambda x: float(x[val_key]), reverse=args.descending)
        return ToolResult(
            ok=True,
            summary=f"按「{gcol}」分组计算 {val_key}，共 {len(agg_rows)} 组",
            data={"groupColumn": gcol, "metric": val_key, "rows": agg_rows[: args.limit]},
        )

    # pivot
    gcol = args.group_column or (headers[0] if headers else "")
    pcol = args.pivot_column or (headers[1] if len(headers) > 1 else gcol)
    tcol = args.target_column
    if gcol not in headers or pcol not in headers:
        return ToolResult(ok=False, summary="透视表列名不存在", hint=f"可用列名：{headers}")

    grid: dict[str, dict[str, list[Any]]] = {}
    p_keys: set[str] = set()
    for r in rows:
        gk = str(r.get(gcol) or "(空)")
        pk = str(r.get(pcol) or "(空)")
        p_keys.add(pk)
        grid.setdefault(gk, {}).setdefault(pk, []).append(r.get(tcol) if tcol else 1)

    ordered_p = sorted(p_keys)[:12]
    pivot_rows = []
    for gk, sub in grid.items():
        row_obj: dict[str, Any] = {gcol: gk}
        for pk in ordered_p:
            row_obj[pk] = _agg(sub.get(pk, []))
        pivot_rows.append(row_obj)
    return ToolResult(
        ok=True,
        summary=f"生成 {len(pivot_rows)} × {len(ordered_p)} 交叉透视表",
        data={"rows": pivot_rows[: args.limit]},
    )


class ExportFileArgs(BaseModel):
    filename: str = Field(..., description="导出文件名，如 部门HC汇总.xlsx 或 分析报告.csv")
    format: Literal["xlsx", "csv", "md"] = Field(default="xlsx")
    rows: list[dict[str, Any]] = Field(default_factory=list, description="表格导出时的行对象列表")
    markdown_content: str = Field(default="", description="format='md' 时的文档正文")


@register_tool(
    name="export_file",
    description="将通用表格统计结果或非涉密报告生成为可下载的 .xlsx / .csv / .md 文件并返回下载链接",
    args_model=ExportFileArgs,
    risk=Risk.COMPUTE,
    roles=ALL_ROLES,
    domain="data",
)
async def tool_export_file(args: ExportFileArgs, ctx: RunContext) -> ToolResult:
    if ctx.taint.candidate_data and ctx.role_mode != "hr_admin":
        return ToolResult(
            ok=False,
            summary="盲筛视角且会话含候选人数据时，请使用岗位候选人列表的标准脱敏导出按钮",
        )

    settings = get_settings()
    export_dir = Path(settings.upload_dir) / "agent_exports"
    export_dir.mkdir(parents=True, exist_ok=True)

    ext = args.format
    safe_stem = Path(args.filename).stem[:60] or "export_result"
    final_name = f"{safe_stem}.{ext}"
    file_id = uuid4()
    out_path = export_dir / f"{file_id}_{final_name}"

    if ext == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Result"
        if args.rows:
            cols = list(args.rows[0].keys())
            ws.append(cols)
            for r in args.rows:
                row_vals = []
                for c in cols:
                    v = r.get(c, "")
                    if isinstance(v, str):
                        v, _ = scrub_text_pii_with_flag(v)
                    row_vals.append(v)
                ws.append(row_vals)
        else:
            ws.append(["内容"])
            ws.append([scrub_text_pii_with_flag(args.markdown_content)[0]])
        wb.save(str(out_path))
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    elif ext == "csv":
        buf = io.StringIO()
        if args.rows:
            cols = list(args.rows[0].keys())
            writer = csv.DictWriter(buf, fieldnames=cols)
            writer.writeheader()
            for r in args.rows:
                writer.writerow({c: scrub_text_pii_with_flag(str(r.get(c, "")))[0] for c in cols})
        out_path.write_bytes(buf.getvalue().encode("utf-8-sig"))
        mime = "text/csv"
    else:
        clean_md, _ = scrub_text_pii_with_flag(args.markdown_content or "")
        out_path.write_text(clean_md, encoding="utf-8")
        mime = "text/markdown"

    size_bytes = max(1, out_path.stat().st_size)
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO agent_files (id, stored_path, original_name, file_ext, mime, size_bytes, role_mode, owner_jti)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            file_id,
            str(out_path),
            final_name,
            ext,
            mime,
            size_bytes,
            ctx.role_mode,
            ctx.token_jti,
        )

    dl_url = f"/api/v1/agent/files/{file_id}/download"
    return ToolResult(
        ok=True,
        summary=f"已生成导出文件「{final_name}」（可点击链接下载：{dl_url}）",
        data={"fileId": str(file_id), "fileName": final_name, "downloadUrl": dl_url, "sizeBytes": size_bytes},
    )
