"""
对抗式 5 维测试套件：统一文档解析中心（DocVortex + MinerU 核心模式移植）全链路验证。
覆盖矩阵：
- D1 正向主流程：双栏 PDF 阅读序（左栏完整先于右栏）、带表格与页眉的 DOCX、PPTX/HTML 原生直出、
     MinerU 风格 page_range/after 定位符渐进续读、SHA-256 去重缓存命中；
- D2 异常与防退化门禁：损坏/空/不支持格式隔离（零路径泄露）、MinerU 70% 防退化回滚原生层、
     云端 LOW_MEMORY_MODE=true 下扫描 PDF 自动走 VLM 兜底、真白页低对比度跳过不浪费 VLM；
- D3 权限边界与标题分级校验：POST /api/v1/kb/documents/upload 401/403/200 闭环 + validate_title_levels 严格防注入校验；
- D4 RAG 结构化语义切片与 RRF 混合检索：标题面包屑注入、表格原子保护（超长表自动重复表头）、向量+关键词融合命中；
- D5 DataAgent 多格式上传与渐进翻页工具端到端联调 + 学习工坊 PDF 接入验证。
"""

from __future__ import annotations

import io
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw
from pptx import Presentation
import pymupdf as fitz
import pytest

from agents.runtime.context import RunContext
from agents.tools.data_tools import ReadOfficeFileArgs, tool_read_office_file
from agents.tools.research_tools import (
    ListKbDocsArgs,
    SearchKbArgs,
    _chunk_kb_text,
    search_kb_chunks_in_db,
    tool_list_kb_docs,
    tool_search_kb,
)
from core.security import create_access_token, hash_password
from db.pool import get_db_pool
from main import app
from pipeline.doc_engine import (
    DocBlock,
    DocPage,
    UnifiedDocument,
    clear_doc_engine_cache,
    parse_document_unified,
    slice_document_for_agent,
)
from pipeline.parser import parse_resume_file
from pipeline.study_parser import parse_study_material
from pipeline.title_leveling import (
    apply_rule_title_leveling,
    refine_title_levels,
    validate_title_levels,
)


def _make_two_column_pdf(path: Path) -> Path:
    pdf = fitz.open()
    page = pdf.new_page(width=595, height=842)
    # 左栏
    page.insert_text((40, 80), "EDUCATION", fontsize=14)
    page.insert_text((40, 110), "LeftAlpha: Peking University CS", fontsize=10)
    page.insert_text((40, 130), "LeftBeta: Master Degree 2022", fontsize=10)
    # 右栏
    page.insert_text((320, 80), "EXPERIENCE", fontsize=14)
    page.insert_text((320, 110), "RightAlpha: Senior Backend Architect", fontsize=10)
    page.insert_text((320, 130), "RightBeta: Built Distributed RAG Engine", fontsize=10)
    pdf.save(str(path))
    pdf.close()
    return path


def _make_multipage_pdf(path: Path, pages: int = 4) -> Path:
    pdf = fitz.open()
    for i in range(1, pages + 1):
        p = pdf.new_page(width=595, height=842)
        p.insert_text((50, 70), f"Section {i} Heading", fontsize=15)
        for line_no in range(1, 7):
            p.insert_text(
                (50, 110 + line_no * 22),
                f"Page {i} line {line_no}: MarkerPage{i}-Row{line_no} (owner_uid_{i}@corp.com) detailed policy content.",
                fontsize=10,
            )
    pdf.save(str(path))
    pdf.close()
    return path


def _make_scanned_pdf(path: Path, *, blank: bool = False) -> Path:
    pdf = fitz.open()
    p = pdf.new_page(width=595, height=842)
    if not blank:
        img = Image.new("RGB", (800, 600), "white")
        draw = ImageDraw.Draw(img)
        for y in range(60, 480, 45):
            draw.rectangle([50, y, 740, y + 18], fill="black")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        p.insert_image(fitz.Rect(40, 40, 550, 460), stream=buf.getvalue())
    pdf.save(str(path))
    pdf.close()
    return path


def _make_table_docx(path: Path) -> Path:
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "联系邮箱：docvortex_test@example.com"
    doc.add_heading("第一章 薪酬与职级标准", level=1)
    doc.add_paragraph("本制度适用于全体正式员工，条款编号 XJ-2099 明确约定试用期薪资按 100% 发放。")
    doc.add_heading("1.1 职级薪资矩阵", level=2)
    tbl = doc.add_table(rows=3, cols=3)
    headers = ["职级", "月薪范围", "年终基数"]
    rows_data = [["P6", "22k-34k", "3个月"], ["P7", "35k-52k", "4个月"]]
    for c, h in enumerate(headers):
        tbl.cell(0, c).text = h
    for r_idx, row_vals in enumerate(rows_data, start=1):
        for c, val in enumerate(row_vals):
            tbl.cell(r_idx, c).text = val
    doc.save(str(path))
    return path


def _make_pptx(path: Path) -> Path:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "2026 年度研发效能复盘"
    s1.placeholders[1].text = "1. 文档解析准确率提升至 96%\n2. 云端低内存扫描件全面可用"
    prs.save(str(path))
    return path


async def _create_temp_user(role: str) -> tuple[str, str, str]:
    uname = f"ut_doc_{role}_{uuid4().hex[:8]}"
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        uid = await conn.fetchval(
            """
            INSERT INTO users (username, password_hash, display_name, department, role, is_active)
            VALUES ($1, $2, $3, '文档解析测试部', $4, TRUE)
            RETURNING id::text
            """,
            uname,
            hash_password("TestPass@2026"),
            f"解析测试-{role}",
            role,
        )
    token, _, _jti = create_access_token(
        user_id=uid,
        username=uname,
        display_name=f"解析测试-{role}",
        department="文档解析测试部",
        system_role=role,  # type: ignore[arg-type]
    )
    return uid, uname, token


# =============================================================================
# D1: 正向多格式解析、双栏阅读序、渐进分页定位符与 SHA-256 缓存
# =============================================================================


@pytest.mark.asyncio
async def test_d1_two_column_pdf_reading_order_and_resume_pipeline(tmp_path: Path):
    """验证双栏 PDF 严格保持「左栏完整先于右栏」，彻底修复旧版 round(y/12) 横向错乱。"""
    clear_doc_engine_cache()
    pdf_path = _make_two_column_pdf(tmp_path / "two_col.pdf")
    unified = await parse_document_unified(file_path=pdf_path, file_ext="pdf", enable_vlm_fallback=False)
    assert unified.quarantine_reason is None
    assert unified.engine.startswith("docvortex")

    txt = unified.plain_text
    pos_l1 = txt.index("LeftAlpha")
    pos_l2 = txt.index("LeftBeta")
    pos_r1 = txt.index("RightAlpha")
    pos_r2 = txt.index("RightBeta")
    assert pos_l1 < pos_l2 < pos_r1 < pos_r2, f"Two-column reading order broken: {txt}"

    # 同一字节二次解析必须命中 SHA-256 缓存（返回同一对象引用）
    cached = await parse_document_unified(file_path=pdf_path, file_ext="pdf", enable_vlm_fallback=False)
    assert cached is unified

    # 同步验证简历入口 parse_resume_file 继承相同双栏正确顺序
    res = await parse_resume_file(pdf_path, "pdf")
    assert res.quarantine_reason is None
    assert res.raw_text.index("LeftBeta") < res.raw_text.index("RightAlpha")


@pytest.mark.asyncio
async def test_d1_docx_markdown_table_pptx_html_and_progressive_pagination(tmp_path: Path):
    """验证 DOCX 保留 Markdown 表格、PPTX/HTML 原生直出，以及多页 PDF 的 page_range / after 渐进续读。"""
    clear_doc_engine_cache()
    docx_path = _make_table_docx(tmp_path / "policy.docx")
    doc_res = await parse_document_unified(
        file_path=docx_path, file_ext="docx", include_headers_footers=True, enable_vlm_fallback=False
    )
    assert doc_res.quarantine_reason is None
    assert "| 职级 | 月薪范围 | 年终基数 |" in doc_res.markdown
    assert "22k-34k" in doc_res.markdown
    assert "docvortex_test@example.com" in doc_res.plain_text

    pptx_path = _make_pptx(tmp_path / "review.pptx")
    ppt_res = await parse_document_unified(file_path=pptx_path, file_ext="pptx", enable_vlm_fallback=False)
    assert ppt_res.quarantine_reason is None
    assert "2026 年度研发效能复盘" in ppt_res.markdown
    assert "96%" in ppt_res.markdown

    html_path = tmp_path / "memo.html"
    html_path.write_text(
        "<html><body><h1>研发规范</h1><p>发布前必须跑通单测。</p>"
        "<table><tr><th>阶段</th><th>负责人</th></tr><tr><td>上线</td><td>SRE</td></tr></table></body></html>",
        encoding="utf-8",
    )
    html_res = await parse_document_unified(file_path=html_path, file_ext="html", enable_vlm_fallback=False)
    assert html_res.quarantine_reason is None
    assert "研发规范" in html_res.markdown
    assert "SRE" in html_res.markdown

    # 多页 PDF 渐进翻页 + after 定位符续读 + 下划线邮箱纯文本反转义校验
    multi_pdf = _make_multipage_pdf(tmp_path / "long_policy.pdf", pages=4)
    long_doc = await parse_document_unified(file_path=multi_pdf, file_ext="pdf", enable_vlm_fallback=False)
    assert long_doc.page_count == 4
    assert "owner_uid_1@corp.com" in long_doc.plain_text

    w1 = slice_document_for_agent(long_doc, page_range="1-2", max_chars=2500)
    assert w1["coveredPages"] == [1, 2]
    assert "MarkerPage1-Row1" in w1["contentMarkdown"]
    assert "MarkerPage3-Row1" not in w1["contentMarkdown"]
    assert w1["truncated"] is True
    assert w1["nextRequest"] is not None
    assert w1["nextRequest"]["pageRange"] == "3-4"

    w2 = slice_document_for_agent(long_doc, page_range="3-4", max_chars=2500)
    assert w2["coveredPages"] == [3, 4]
    assert "MarkerPage4-Row6" in w2["contentMarkdown"]
    assert w2["truncated"] is False

    # 游标 after 续读：设较小 max_chars 触发块级截断并沿 nextRequest.after 完整拼接
    collected_chunks: list[str] = []
    cursor: str | None = None
    for _ in range(15):
        step = slice_document_for_agent(long_doc, page_range="1-4", after=cursor, max_chars=380)
        if step["contentMarkdown"]:
            collected_chunks.append(step["contentMarkdown"])
        if not step["truncated"] or not (step.get("nextRequest") or {}).get("after"):
            break
        cursor = step["nextRequest"]["after"]
    merged = "\n".join(collected_chunks)
    assert "MarkerPage1-Row1" in merged
    assert "MarkerPage4-Row6" in merged


# =============================================================================
# D2: 边界损坏隔离、MinerU 70% 防退化门禁、云端 LOW_MEMORY_MODE 扫描件 VLM 兜底
# =============================================================================


@pytest.mark.asyncio
async def test_d2_regression_guard_rolls_back_to_native_when_docvortex_loses_text(tmp_path: Path, monkeypatch):
    """防退化门禁验证：模拟 DocVortex 某页漏检丢字（<70% 原生字符），引擎必须自动回退保留原生页并记录诊断。"""
    clear_doc_engine_cache()
    pdf_path = _make_multipage_pdf(tmp_path / "guard.pdf", pages=1)

    def _fake_lossy_docvortex(raw_bytes: bytes, *, file_ext: str, include_headers_footers: bool):
        # 故意只返回 8 个字，远低于原生 >300 有效字
        lossy_page = DocPage(
            page_no=1,
            markdown="TinyText",
            plain_text="TinyText",
            blocks=[DocBlock(page_no=1, block_idx=1, block_type="text", markdown="TinyText", plain_text="TinyText")],
            source="native",
            output_char_count=8,
        )
        return [lossy_page], [], []

    monkeypatch.setattr("pipeline.doc_engine._run_docvortex_sync", _fake_lossy_docvortex)
    doc = await parse_document_unified(file_path=pdf_path, file_ext="pdf", enable_vlm_fallback=False, use_cache=False)
    assert doc.quarantine_reason is None
    assert doc.pages[0].source == "fallback"
    assert "MarkerPage1-Row6" in doc.plain_text
    assert any("regression_guard" in d for d in doc.diagnostics)


@pytest.mark.asyncio
async def test_d2_low_memory_mode_scanned_pdf_rescued_by_vlm_and_blank_page_skipped(tmp_path: Path, monkeypatch):
    """云端 LOW_MEMORY_MODE=true 下：高对比度扫描 PDF 必须无缝走视觉 VLM 还原；纯白页必须跳过不耗配额。"""
    clear_doc_engine_cache()
    monkeypatch.setattr("pipeline.doc_engine.get_settings", lambda: type("S", (), {"low_memory_mode": True})())

    vlm_calls: list[str] = []

    async def _fake_vlm(img_bytes: bytes, *, mime: str = "image/jpeg", hint: str = ""):
        vlm_calls.append(hint)
        return (
            "modelscope/vision-test",
            "## 扫描件制度标题\n\n| 项目 | 标准 |\n| --- | --- |\n| 差旅住宿 | 一线城市 600 元/晚 |",
        )

    monkeypatch.setattr("agents.llm_client.analyze_image_with_vision_llm", _fake_vlm)

    # 1. 高对比度扫描页 -> 必须触发 VLM 并成功还原 Markdown 表格
    scan_pdf = _make_scanned_pdf(tmp_path / "scanned_policy.pdf", blank=False)
    doc = await parse_document_unified(file_path=scan_pdf, file_ext="pdf", enable_vlm_fallback=True, use_cache=False)
    assert doc.quarantine_reason is None
    assert doc.parse_source == "vlm"
    assert "一线城市 600 元/晚" in doc.markdown
    assert len(vlm_calls) == 1

    # 2. 纯白页 PDF -> 对比度接近 0，严禁浪费调用 VLM
    blank_pdf = _make_scanned_pdf(tmp_path / "blank.pdf", blank=True)
    blank_doc = await parse_document_unified(file_path=blank_pdf, file_ext="pdf", enable_vlm_fallback=True, use_cache=False)
    assert blank_doc.effective_char_count == 0
    assert len(vlm_calls) == 1


@pytest.mark.asyncio
async def test_d2_corrupted_empty_and_unsupported_files_isolated_without_path_leak(tmp_path: Path):
    empty_file = tmp_path / "empty.pdf"
    empty_file.write_bytes(b"")
    r_empty = await parse_document_unified(file_path=empty_file, file_ext="pdf", use_cache=False)
    assert r_empty.quarantine_reason == "parse_error"

    bad_pdf = tmp_path / "broken_secret_name.pdf"
    bad_pdf.write_bytes(b"%PDF-1.7\nCORRUPT_DATA")
    r_bad = await parse_document_unified(file_path=bad_pdf, file_ext="pdf", use_cache=False)
    assert r_bad.quarantine_reason == "encrypted_pdf"
    assert "broken_secret_name" not in (r_bad.error_detail or "")
    assert str(tmp_path) not in (r_bad.error_detail or "")

    r_unsup = await parse_document_unified(raw_bytes=b"hello", file_name="x.exe", file_ext="exe", use_cache=False)
    assert r_unsup.quarantine_reason == "parse_error"


# =============================================================================
# D3 & D4: 标题分级防注入校验 + 结构化面包屑切片 + 表格保护 + 混合 RRF 检索 & 上传鉴权
# =============================================================================


@pytest.mark.asyncio
async def test_d3_title_leveling_rules_and_strict_llm_json_validation(monkeypatch):
    # 1. 规则分级验证
    raw_heads = [
        {"title": "第一章 总则", "level": 2},
        {"title": "1.1 适用范围", "level": 2},
        {"title": "1.1.1 特殊条款", "level": 2},
        {"title": "（一）补充说明", "level": 2},
    ]
    ruled = apply_rule_title_leveling(raw_heads)
    assert [h["level"] for h in ruled] == [2, 3, 4, 3]

    # 2. 严格 JSON 校验防线（拒绝 bool / 越界 / 缺键 / 篡改键）
    assert validate_title_levels({"0": 2, "1": 3}, 2) == {0: 2, 1: 3}
    assert validate_title_levels({"0": True, "1": 3}, 2) is None
    assert validate_title_levels({"0": 1, "1": 3}, 2) is None
    assert validate_title_levels({"0": 2, "1": 7}, 2) is None
    assert validate_title_levels({"0": 2}, 2) is None
    assert validate_title_levels({"0": 2, "1": 3, "2": 2}, 2) is None

    # 3. 平坦无编号标题触发轻量 LLM 校准，非法返回静默回退
    flat = [{"title": f"专题模块 {i}", "level": 2} for i in range(4)]

    async def _good_llm(**_kwargs):
        return {"0": 2, "1": 3, "2": 3, "3": 2}

    monkeypatch.setattr("pipeline.title_leveling.call_llm_json", _good_llm)
    refined = await refine_title_levels(flat, allow_llm=True)
    assert [h["level"] for h in refined] == [2, 3, 3, 2]

    async def _bad_llm(**_kwargs):
        return {"0": "INJECTED", "1": 99}

    monkeypatch.setattr("pipeline.title_leveling.call_llm_json", _bad_llm)
    fallback = await refine_title_levels(flat, allow_llm=True)
    assert [h["level"] for h in fallback] == [2, 2, 2, 2]


def test_d4_kb_chunking_preserves_heading_breadcrumbs_and_atomic_markdown_tables():
    md = (
        "# 2026 员工手册\n\n"
        "## 差旅报销规范\n\n"
        "### 住宿与交通标准\n\n"
        "员工因公出差须提前在审批系统提交申请。\n\n"
        "| 城市等级 | 住宿上限 | 餐补标准 |\n"
        "| --- | --- | --- |\n"
        "| 一线城市 | 600元/晚 | 120元/天 |\n"
        "| 二线城市 | 450元/晚 | 100元/天 |\n"
    )
    chunks = _chunk_kb_text(md, max_len=200)
    assert len(chunks) >= 2
    assert any("【2026 员工手册 > 差旅报销规范 > 住宿与交通标准】" in c for c in chunks)
    table_chunks = [c for c in chunks if "| 城市等级 | 住宿上限 | 餐补标准 |" in c]
    assert len(table_chunks) == 1
    assert "一线城市" in table_chunks[0] and "二线城市" in table_chunks[0]


@pytest.mark.asyncio
async def test_d3_d4_d5_kb_file_upload_rbac_hybrid_search_and_agent_pptx_e2e(tmp_path: Path):
    """真实 HTTP + PostgreSQL 全链路：KB 文件上传 401/403/200 -> 混合 RRF 检索精准命中条款号 -> Agent 上传 PPTX 并渐进读取。"""
    created_users: list[str] = []
    created_kb_ids: list[str] = []
    created_file_ids: list[str] = []
    try:
        uid_admin, _, tok_admin = await _create_temp_user("admin")
        uid_member, _, tok_member = await _create_temp_user("member")
        created_users.extend([uid_admin, uid_member])

        docx_path = _make_table_docx(tmp_path / "薪酬制度2026.docx")
        pptx_path = _make_pptx(tmp_path / "研发复盘.pptx")

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. 未登录上传知识库文件 -> 401
            r401 = await client.post(
                "/api/v1/kb/documents/upload",
                files={"file": ("policy.docx", docx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r401.status_code == 401

            # 2. 普通 member 越权上传知识库文件 -> 403
            r403 = await client.post(
                "/api/v1/kb/documents/upload",
                headers={"Authorization": f"Bearer {tok_member}"},
                files={"file": ("policy.docx", docx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r403.status_code == 403

            # 3. 管理员上传 DOCX 制度文件 -> 200 自动结构化解析并保留 Markdown 表格入库
            r200 = await client.post(
                "/api/v1/kb/documents/upload",
                headers={"Authorization": f"Bearer {tok_admin}", "X-Role-Mode": "hr_admin", "X-Admin-Scope": "true"},
                data={"category": "compensation", "workspace_id": "global"},
                files={"file": ("薪酬制度2026.docx", docx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )
            assert r200.status_code == 200, r200.text
            kb_body = r200.json()
            created_kb_ids.append(kb_body["id"])
            assert kb_body["chunkCount"] >= 1
            assert "| 职级 | 月薪范围 | 年终基数 |" in kb_body["contentText"]

            # 4. 混合 RRF 检索精准命中独特条款号 XJ-2099 + list_kb_docs + HTTP /kb/search 权限边界 + 空域绝不灌入 Mock
            ctx_search = RunContext(thread_id="th_kb_rrf", role_mode="hr_admin", view_epoch=1, workspace_id="general")
            list_res = await tool_list_kb_docs(ListKbDocsArgs(keyword="薪酬制度2026"), ctx_search)
            assert list_res.ok is True
            assert any(d["documentId"] == kb_body["id"] for d in list_res.data["documents"])

            s_res = await tool_search_kb(
                SearchKbArgs(query="条款 XJ-2099 试用期薪资怎么发", document_title="薪酬制度2026", top_k=4),
                ctx_search,
            )
            assert s_res.ok is True
            matches = s_res.data["matches"]
            assert any("XJ-2099" in m["excerpt"] for m in matches)
            hit = next(m for m in matches if "XJ-2099" in m["excerpt"])
            assert hit["matchMode"] in ("hybrid", "keyword")

            # member 越权按 hiring 检索必须 403，合法检索必须命中真实切片
            s403 = await client.get(
                "/api/v1/kb/search",
                params={"q": "XJ-2099", "workspace_id": "hiring"},
                headers={"Authorization": f"Bearer {tok_member}"},
            )
            assert s403.status_code == 403

            s200 = await client.get(
                "/api/v1/kb/search",
                params={"q": "条款 XJ-2099", "document_title": "薪酬制度2026"},
                headers={"Authorization": f"Bearer {tok_member}"},
            )
            assert s200.status_code == 200
            assert any(m["documentId"] == kb_body["id"] for m in s200.json()["matches"])

            # 无任何文档的隔离作用域检索必须如实返回 empty=True，绝不偷偷写入 system_seed 假数据
            empty_scope = await search_kb_chunks_in_db("试用期", allowed_workspaces=["__empty_scope_check__"])
            assert empty_scope["empty"] is True
            assert empty_scope["totalDocuments"] == 0
            assert empty_scope["matches"] == []

            # 5. Agent 上传 PPTX 演示文稿 -> read_office_file 原生结构化读取 -> 附件删除权限边界
            up_ppt = await client.post(
                "/api/v1/agent/files",
                headers={"Authorization": f"Bearer {tok_member}"},
                files={"file": ("研发复盘.pptx", pptx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
            )
            assert up_ppt.status_code == 200, up_ppt.text
            ppt_fid = up_ppt.json()["fileId"]
            created_file_ids.append(ppt_fid)

            ctx_read = RunContext(
                thread_id="th_ppt_e2e",
                role_mode="interviewer_blind",
                view_epoch=1,
                workspace_id="general",
                file_ids=[ppt_fid],
            )
            r_ppt = await tool_read_office_file(ReadOfficeFileArgs(file_id=ppt_fid), ctx_read)
            assert r_ppt.ok is True
            assert r_ppt.data["engine"] == "docvortex"
            assert "2026 年度研发效能复盘" in r_ppt.data["contentPreview"]
            assert "<!-- p1:b1 -->" in r_ppt.data["contentPreview"]

            # member 无权删除附件（403），admin 可真实删除并清理文件（200）
            del403 = await client.delete(
                f"/api/v1/agent/files/{ppt_fid}",
                headers={"Authorization": f"Bearer {tok_member}"},
            )
            assert del403.status_code == 403
            del200 = await client.delete(
                f"/api/v1/agent/files/{ppt_fid}",
                headers={"Authorization": f"Bearer {tok_admin}", "X-Role-Mode": "hr_admin", "X-Admin-Scope": "true"},
            )
            assert del200.status_code == 200
            assert del200.json()["deleted"] is True
            created_file_ids.remove(ppt_fid)

            # 6. 学习工坊 PDF 解析接入统一引擎
            study_pdf = _make_multipage_pdf(tmp_path / "study_guide.pdf", pages=3)
            sm = await parse_study_material(file_name="study_guide.pdf", file_type="pdf", temp_path=study_pdf)
            assert len(sm.toc_sections) >= 2
            assert "MarkerPage3-Row6" in sm.raw_text
    finally:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            for kid in created_kb_ids:
                await conn.execute("DELETE FROM kb_documents WHERE id = $1::uuid", UUID(kid))
            for fid in created_file_ids:
                row = await conn.fetchrow("SELECT stored_path FROM agent_files WHERE id = $1::uuid", UUID(fid))
                if row and row["stored_path"]:
                    Path(row["stored_path"]).unlink(missing_ok=True)
                await conn.execute("DELETE FROM agent_files WHERE id = $1::uuid", UUID(fid))
            if created_users:
                await conn.execute("DELETE FROM users WHERE id = ANY($1::uuid[])", created_users)


@pytest.mark.asyncio
async def test_d6_read_kb_doc_fulltext_pagination_rbac_and_lark_preview_readonly():
    """验证 @ 本地知识库直读（长文档分段通读）、member 隔离、书名号自动绑定与飞书 +preview 只读边界。"""
    from agents.supervisor import ReadKbDocArgs, _resolve_referenced_kb_docs, tool_read_kb_doc
    from agents.tools.lark_tools import is_lark_cli_readonly
    from agents.tools.research_tools import ingest_kb_document_to_db

    # 1. 飞书 drive +preview --list-only 属于只读，带 --output 仍按写操作拦截
    assert is_lark_cli_readonly(["drive", "+preview", "--url", "https://x.feishu.cn/wiki/abc", "--list-only", "--as", "user"]) is True
    assert is_lark_cli_readonly(["drive", "+preview", "--url", "https://x.feishu.cn/wiki/abc", "--output", "out.pdf", "--as", "user"]) is False

    created_ids: list[str] = []
    try:
        # 构造 >15000 字长制度文档（含多章节与末尾特殊标记）+ 招聘专属文档
        body_lines = ["# 第一章 总则", "本制度自发布之日起生效。"]
        for idx in range(1, 220):
            body_lines.append(f"## 第 {idx} 条 考勤与奖惩条款\n员工迟到或早退按季度累计考核，条款编号 R-{idx:04d} 需严格遵守执行。")
        body_lines.append("## 附则\n最终条款尾标 END-CLAUSE-9999：本制度最终解释权归公司所有。")
        long_text = "\n".join(body_lines)

        g_doc = await ingest_kb_document_to_db(
            title="本地长制度测试稿-2026",
            content_text=long_text,
            category="general",
            workspace_id="global",
            uploaded_by="ut_admin",
        )
        created_ids.append(g_doc["documentId"])

        h_doc = await ingest_kb_document_to_db(
            title="招聘专属内部定薪红线-仅HR可见",
            content_text="# 招聘定薪红线\n仅招聘工作台 HR 可查阅。",
            category="compensation",
            workspace_id="hiring",
            uploaded_by="ut_admin",
        )
        created_ids.append(h_doc["documentId"])

        # 2. _resolve_referenced_kb_docs 支持显式 kbDocumentIds 与书名号自动绑定，且拦截 member 越权
        ids_admin, blk_admin = await _resolve_referenced_kb_docs(
            [g_doc["documentId"]], "请列出《本地长制度测试稿-2026》不利条款", can_access_hiring=True
        )
        assert g_doc["documentId"] in ids_admin
        assert "read_kb_doc" in blk_admin
        assert "严禁去飞书" in blk_admin

        ids_mem, blk_mem = await _resolve_referenced_kb_docs(
            [h_doc["documentId"]], "《招聘专属内部定薪红线-仅HR可见》", can_access_hiring=False
        )
        assert ids_mem == [] and blk_mem == ""

        # 3. read_kb_doc 分段通读全文（2 段拼出完整尾标 END-CLAUSE-9999）
        ctx_gen = RunContext(
            thread_id="th_kb_read",
            role_mode="hr_admin",
            view_epoch=1,
            workspace_id="general",
            system_role="admin",
            kb_document_ids=[g_doc["documentId"]],
        )
        p1 = await tool_read_kb_doc(ReadKbDocArgs(offset=0, max_chars=8000), ctx_gen)
        assert p1.ok is True
        assert p1.data["documentId"] == g_doc["documentId"]
        assert p1.data["hasMore"] is True
        assert len(p1.data["toc"]) >= 10
        assert "第一章 总则" in p1.data["content"]

        p2 = await tool_read_kb_doc(ReadKbDocArgs(document_id=g_doc["documentId"], offset=p1.data["nextOffset"], max_chars=24000), ctx_gen)
        assert p2.ok is True
        assert p2.data["hasMore"] is False
        assert "END-CLAUSE-9999" in p2.data["content"]

        # 4. member 即使猜到 hiring 文档 UUID，调用 read_kb_doc 也必须被拒绝
        ctx_mem = RunContext(
            thread_id="th_kb_mem",
            role_mode="interviewer_blind",
            view_epoch=1,
            workspace_id="general",
            system_role="member",
        )
        denied = await tool_read_kb_doc(ReadKbDocArgs(document_id=h_doc["documentId"]), ctx_mem)
        assert denied.ok is False
        assert denied.error == "KB_DOC_NOT_FOUND"
    finally:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            for kid in created_ids:
                await conn.execute("DELETE FROM kb_documents WHERE id = $1::uuid", UUID(kid))
