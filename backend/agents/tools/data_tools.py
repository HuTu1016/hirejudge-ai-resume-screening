"""
DataAgent 工具集（domain='data'，共 4 个通用办公文档与受限表格分析工具）：
摆脱“仅限简历”边界，支持读取用户上传的任意 Excel (.xlsx)、CSV、Word (.docx)、PDF、Markdown/TXT，
使用纯 Python + openpyxl/csv 受限算子（filter / group_by / sort / top_n / pivot / describe）做精准统计并导出结果文件。
物理禁用 eval/exec 任意代码执行（R16），且所有文本读取自动过轻量 PII 清洗闸门。
"""

import asyncio
import csv
import io
import logging
from pathlib import Path
import statistics
from typing import Any, Literal
from uuid import UUID, uuid4

from docx import Document
import openpyxl
from pydantic import BaseModel, Field

from agents.llm_client import analyze_image_with_vision_llm
from agents.runtime.context import RunContext
from agents.runtime.guards import scrub_text_pii_with_flag
from agents.runtime.registry import ALL_ROLES, Risk, ToolResult, register_tool
from core.config import get_settings
from db.pool import get_db_pool
from pipeline.doc_engine import parse_document_unified, slice_document_for_agent

logger = logging.getLogger(__name__)

_IMAGE_EXTS = {"png", "jpg", "jpeg", "webp", "bmp", "gif"}
_RAPID_OCR_ENGINE: Any = None
_RAPID_OCR_INIT_FAILED = False


def _classify_document_type(file_name: str, clean_txt: str) -> tuple[bool, str, str]:
    """根据文件名与结构化章节特征自动判定文档/截图是否为候选人简历。"""
    name_lower = (file_name or "").lower()
    txt_lower = (clean_txt or "").lower()
    resume_name_hit = any(k in name_lower for k in ("简历", "resume", "cv", "个人简介", "应聘"))
    resume_section_hits = sum(
        1
        for kw in (
            "教育背景",
            "教育经历",
            "工作经历",
            "工作经验",
            "项目经历",
            "项目经验",
            "实习经历",
            "专业技能",
            "求职意向",
            "自我评价",
            "毕业院校",
            "education",
            "experience",
            "skills",
        )
        if kw in txt_lower
    )
    is_resume = resume_section_hits >= 2 or (resume_name_hit and resume_section_hits >= 1)
    detected_type = "resume" if is_resume else "office_document"
    type_label = "系统自动识别为候选人简历" if is_resume else "办公文档"
    return is_resume, detected_type, type_label


def _get_rapid_ocr_engine() -> Any | None:
    """懒加载并缓存 RapidOCR 单例，避免每次识图重复加载 ONNX 权重（低内存模式跳过本地 ONNX，交由多模态 VLM 识图）。"""
    global _RAPID_OCR_ENGINE, _RAPID_OCR_INIT_FAILED
    if get_settings().low_memory_mode:
        return None
    if _RAPID_OCR_ENGINE is not None:
        return _RAPID_OCR_ENGINE
    if _RAPID_OCR_INIT_FAILED:
        return None
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore

        _RAPID_OCR_ENGINE = RapidOCR()
        return _RAPID_OCR_ENGINE
    except Exception as exc:
        _RAPID_OCR_INIT_FAILED = True
        logger.info("RapidOCR unavailable, will fallback: %s", exc)
        return None


def _try_local_image_ocr(file_path: Path) -> tuple[str, str] | None:
    """若环境安装了本地 OCR 引擎（RapidOCR / Tesseract），优先离线识图提取文字。"""
    engine = _get_rapid_ocr_engine()
    if engine is not None:
        try:
            result, _ = engine(str(file_path))
            lines = [str(item[1]).strip() for item in (result or []) if len(item) > 1 and str(item[1]).strip()]
            if lines:
                return "rapidocr", "\n".join(lines)
        except Exception as exc:
            logger.warning("RapidOCR failed on %s: %s", file_path.name, exc)

    try:
        import pytesseract  # type: ignore
        from PIL import Image

        with Image.open(file_path) as img:
            txt = pytesseract.image_to_string(img, lang="chi_sim+eng").strip()
            if txt:
                return "tesseract", txt
    except Exception:
        pass
    return None


def _inspect_image_with_pillow(file_path: Path) -> tuple[dict[str, Any], bytes, str]:
    """使用 Pillow 解析图片基础结构信息并生成适合多模态模型的压缩 JPEG/PNG 字节。"""
    from PIL import Image

    raw_size = file_path.stat().st_size
    meta: dict[str, Any] = {"sizeBytes": raw_size}
    with Image.open(file_path) as img:
        w, h = img.size
        meta.update(
            {
                "format": img.format or file_path.suffix.lstrip(".").upper(),
                "width": w,
                "height": h,
                "mode": img.mode,
                "orientation": "横图" if w > h else ("竖图" if h > w else "方图"),
            }
        )
        embedded_texts: list[str] = []
        for k, v in (img.info or {}).items():
            if isinstance(v, str) and v.strip() and k.lower() not in ("icc_profile", "exif"):
                embedded_texts.append(f"{k}: {v.strip()[:200]}")
        if embedded_texts:
            meta["embeddedMetadata"] = embedded_texts[:8]

        # 压缩至最长边 <= 1600px，避免多模态 base64 过大
        work = img.copy()
        if max(w, h) > 1600:
            work.thumbnail((1600, 1600))
        buf = io.BytesIO()
        if work.mode in ("RGBA", "LA", "P"):
            work = work.convert("RGB")
        work.save(buf, format="JPEG", quality=85, optimize=True)
        return meta, buf.getvalue(), "image/jpeg"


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
    page_range: str | None = Field(
        default=None,
        description="PDF/PPT/长文档可选页码范围（如 '1-3'、'4-6' 或 'all'）；长文档推荐分页渐进读取以保留完整细节",
    )
    after: str | None = Field(
        default=None,
        description="可选续读定位符（如 'p2:b5'，取自上一次返回的 nextRequest.after），用于从截断处无缝续读",
    )
    max_chars: int = Field(default=4500, ge=500, le=12000, description="本次返回的最大字符预算")


@register_tool(
    name="read_office_file",
    description=(
        "通过统一多格式引擎读取办公文档、演示文稿、表格与图片截图"
        "（支持 .pdf / .docx / .doc / .pptx / .ppt / .wps / .et / .dps / .rtf / .xlsx / .xls / .csv / .epub / .html / .odt / .md / .txt / .json 及图片识图）："
        "保留多栏阅读序、Markdown 表格与目录大纲，扫描 PDF 自动走 OCR/视觉模型兜底，并支持 page_range 与 after 定位符分页续读。"
    ),
    args_model=ReadOfficeFileArgs,
    risk=Risk.READ,
    roles=ALL_ROLES,
    domain="data",
)
async def tool_read_office_file(args: ReadOfficeFileArgs, ctx: RunContext) -> ToolResult:
    frow = await _load_agent_file_row(args.file_id, ctx)
    if frow is None:
        return ToolResult(ok=False, summary="未找到可读取的附件", hint="请先通过附件上传接口上传办公文档或图片，或传入有效的 file_id。")

    fpath = Path(frow["stored_path"])
    if not fpath.exists():
        return ToolResult(ok=False, summary="附件物理文件不存在")

    ext = str(frow["file_ext"]).lower().lstrip(".")
    if ext in _IMAGE_EXTS:
        # 1. 本地 OCR 优先（放到线程池避免阻塞异步事件循环）
        ocr_hit = await asyncio.to_thread(_try_local_image_ocr, fpath)
        if ocr_hit is not None:
            engine_name, ocr_text = ocr_hit
            clean_txt, _ = scrub_text_pii_with_flag(ocr_text)
            is_resume, detected_type, type_label = _classify_document_type(str(frow["original_name"]), clean_txt)
            extra_tag = f"，{type_label}" if is_resume else ""
            return ToolResult(
                ok=True,
                summary=f"已通过本地 OCR（{engine_name}）识别图片「{frow['original_name']}」（共 {len(clean_txt)} 字符{extra_tag}）",
                data={
                    "fileId": str(frow["id"]),
                    "fileName": frow["original_name"],
                    "parseMethod": f"local_ocr:{engine_name}",
                    "detectedType": "resume" if is_resume else "image_ocr",
                    "isResume": is_resume,
                    "totalChars": len(clean_txt),
                    "contentPreview": clean_txt[: args.max_chars],
                },
            )

        # 2. Pillow 解析元数据 + 视觉多模态模型识图
        try:
            img_meta, compressed_bytes, out_mime = _inspect_image_with_pillow(fpath)
        except Exception as exc:
            return ToolResult(ok=False, summary=f"图片文件损坏或无法解析：{exc}")

        vision_res = await analyze_image_with_vision_llm(
            compressed_bytes,
            mime=out_mime,
            hint=f"文件名：{frow['original_name']}",
        )
        if vision_res is not None:
            slot_id, vision_text = vision_res
            clean_txt, _ = scrub_text_pii_with_flag(vision_text)
            return ToolResult(
                ok=True,
                summary=f"已通过视觉识图解析图片「{frow['original_name']}」（{img_meta.get('width')}×{img_meta.get('height')}，共 {len(clean_txt)} 字符）",
                data={
                    "fileId": str(frow["id"]),
                    "fileName": frow["original_name"],
                    "parseMethod": f"vision_llm:{slot_id}",
                    "imageMeta": img_meta,
                    "totalChars": len(clean_txt),
                    "contentPreview": clean_txt[: args.max_chars],
                },
            )

        # 3. 后端 Pillow 结构化图像信息兜底（无 OCR 且无视觉模型时）
        fallback_note = (
            f"图片格式：{img_meta.get('format')}，尺寸：{img_meta.get('width')}×{img_meta.get('height')}（{img_meta.get('orientation')}），"
            f"色彩模式：{img_meta.get('mode')}，文件大小：{round(img_meta.get('sizeBytes', 0) / 1024, 1)} KB。"
            "当前运行环境未安装本地 OCR 且暂无可用视觉模型槽位，已返回图像基础结构信息；如需提取图中大段文字，建议导出为 PDF/DOCX 上传或配置支持视觉的模型。"
        )
        return ToolResult(
            ok=True,
            summary=f"已解析图片「{frow['original_name']}」基础结构信息（{img_meta.get('width')}×{img_meta.get('height')}）",
            data={
                "fileId": str(frow["id"]),
                "fileName": frow["original_name"],
                "parseMethod": "pillow_metadata",
                "imageMeta": img_meta,
                "contentPreview": fallback_note,
            },
        )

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

    # 非表格类所有办公文档（PDF / DOCX / DOC / PPTX / PPT / WPS / RTF / HTML / EPUB / ODT / MD / TXT / JSON 等）
    # 统一经 DocVortex + MinerU 防退化/扫描件兜底 + 分页定位符切片引擎解析
    unified = await parse_document_unified(
        file_path=fpath,
        file_name=str(frow["original_name"]),
        file_ext=ext,
        include_headers_footers=False,
        enable_vlm_fallback=True,
        enable_title_leveling=False,
        use_cache=True,
    )
    if unified.quarantine_reason is not None:
        return ToolResult(
            ok=False,
            summary=f"文档「{frow['original_name']}」解析失败：{unified.error_detail or '文件可能已加密或损坏'}",
            hint="如文件设置了打开密码，请先解除密码保护后重新上传。",
        )

    window = slice_document_for_agent(
        unified,
        page_range=args.page_range,
        after=args.after,
        max_chars=args.max_chars,
        include_locators=True,
    )
    clean_md, _ = scrub_text_pii_with_flag(window["contentMarkdown"])
    clean_full_sample, _ = scrub_text_pii_with_flag(unified.plain_text[:4000])
    is_resume, detected_type, type_label = _classify_document_type(str(frow["original_name"]), clean_full_sample)

    page_note = f"共 {unified.page_count} 页" if unified.page_count > 1 else "1 页"
    trunc_note = "（已截断，可按 nextRequest 续读）" if window["truncated"] else "（已读完）"
    return ToolResult(
        ok=True,
        summary=(
            f"已解析文档「{frow['original_name']}」（{type_label}，{page_note}，"
            f"本次返回 {len(clean_md)} 字符{trunc_note}）"
        ),
        data={
            "fileId": str(frow["id"]),
            "fileName": frow["original_name"],
            "engine": window["engine"],
            "parseSource": window["parseSource"],
            "detectedType": detected_type,
            "isResume": is_resume,
            "pageCount": window["pageCount"],
            "coveredPages": window["coveredPages"],
            "totalChars": window["totalChars"],
            "toc": window["toc"],
            "contentPreview": clean_md,
            "truncated": window["truncated"],
            "lastLocator": window["lastLocator"],
            "nextRequest": window["nextRequest"],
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
