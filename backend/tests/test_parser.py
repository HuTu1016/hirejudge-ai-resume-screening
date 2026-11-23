from pathlib import Path
import pytest
from docx import Document
from pipeline.parser import (
    chunk_sanitized_resume,
    count_effective_chars,
    parse_resume_file,
)


@pytest.mark.asyncio
async def test_count_effective_chars_rejects_garbled_symbols(tmp_path: Path):
    # 超过 200 字符但有效中英文/数字 < 50 的伪文本乱码
    garbled = ("@#￥%……&*（）——+{}|：“《》？~`!$^&*()-=[]\\;',./\n" * 6) + "仅12个有效字ABC123"
    assert len(garbled) > 200
    assert count_effective_chars(garbled) < 50

    txt_file = tmp_path / "garbled.txt"
    txt_file.write_text(garbled, encoding="utf-8")
    parsed = await parse_resume_file(txt_file, "txt")
    assert parsed.quarantine_reason == "parse_error"
    assert parsed.effective_char_count < 50


@pytest.mark.asyncio
async def test_txt_multi_encoding_utf8_gb18030_utf16(tmp_path: Path):
    sample = (
        "教育背景：2019-2023 桂林学院 软件工程 本科\n"
        "专业技能：精通 Python、FastAPI、PostgreSQL、pgvector、LangGraph 与 React 18 开发。\n"
        "项目经历：主导智能简历筛选系统设计与实现，完成双链路 PII 脱敏与多模型仲裁。"
    )
    for enc in ("utf-8", "gb18030", "utf-16"):
        p = tmp_path / f"resume_{enc}.txt"
        p.write_bytes(sample.encode(enc))
        parsed = await parse_resume_file(p, "txt")
        assert parsed.quarantine_reason is None
        assert parsed.parse_source == "text"
        assert "桂林学院" in parsed.raw_text
        assert "FastAPI" in parsed.raw_text
        assert parsed.effective_char_count >= 50


@pytest.mark.asyncio
async def test_docx_table_tc_dedup_and_header(tmp_path: Path):
    doc = Document()
    # 页眉写入联系方式
    header = doc.sections[0].header
    header.paragraphs[0].text = "候选人联系邮箱：candidate@example.com 电话：13800138000"

    doc.add_paragraph("工作经历与技术专长：长期从事 Python FastAPI 与分布式数据库研发工作。")

    # 构造 1行3列合并单元格表格（底层共享同一 _tc）
    table = doc.add_table(rows=1, cols=3)
    cell_a = table.cell(0, 0)
    cell_b = table.cell(0, 2)
    cell_a.merge(cell_b)
    cell_a.text = "核心架构成果：独创三模型中位数盲评仲裁引擎"

    docx_path = tmp_path / "merged_table.docx"
    doc.save(str(docx_path))

    parsed = await parse_resume_file(docx_path, "docx")
    assert parsed.quarantine_reason is None
    assert "candidate@example.com" in parsed.raw_text
    # 合并单元格内容只能出现 1 次，不能因 3 列遍历重复出现 3 次
    assert parsed.raw_text.count("独创三模型中位数盲评仲裁引擎") == 1


@pytest.mark.asyncio
async def test_corrupted_or_encrypted_pdf_isolated(tmp_path: Path):
    bad_pdf = tmp_path / "corrupted.pdf"
    bad_pdf.write_bytes(b"%PDF-1.7\nTHIS_IS_CORRUPTED_BINARY_STREAM_WITHOUT_EOF")

    parsed = await parse_resume_file(bad_pdf, "pdf")
    assert parsed.quarantine_reason == "encrypted_pdf"
    assert parsed.error_detail is not None
    # 严禁在前端可见的隔离原因中泄露服务端磁盘路径或原始上传文件名
    assert "corrupted.pdf" not in parsed.error_detail
    assert str(tmp_path) not in parsed.error_detail


def test_chunk_sanitized_resume_offsets_exact():
    sanitized = (
        "个人简介\n"
        "5年后端开发经验，专注于高性能 Python 服务与大模型应用落地。\n\n"
        "教育经历\n"
        "2018.09 - 2022.06 中山大学 软件工程 本科\n\n"
        "工作经历\n"
        + ("在某科技公司担任高级后端工程师，负责 FastAPI 微服务与 PostgreSQL 向量检索优化。" * 15)
        + "\n\n项目经验\n"
        + ("主导智筛 HireJudge 多智能体简历评估系统，实现 Presidio 脱敏与原文证据强核验。" * 15)
    )
    page_offsets = [(1, 0, len(sanitized))]
    chunks = chunk_sanitized_resume(sanitized, page_offsets)
    assert len(chunks) >= 3
    section_types = {c.section_type for c in chunks}
    assert "education" in section_types
    assert "experience" in section_types
    assert "projects" in section_types

    for idx, ch in enumerate(chunks):
        assert ch.chunk_index == idx
        assert sanitized[ch.char_start : ch.char_end] == ch.chunk_text
