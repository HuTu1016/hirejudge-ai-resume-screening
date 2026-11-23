import re
from typing import Any

from pipeline.parser import ResumeChunkData
from pipeline.pii_vault import PROTECTED_UNIVERSITY_WHITELIST
from pipeline.verifier import compute_union_experience_years

_UNI_RE = re.compile(r"([\u4e00-\u9fa5]{2,12}(?:大学|学院))")
_DEGREE_RE = re.compile(r"(博士研究生|硕士研究生|博士|硕士|本科|大专)")
_MAJOR_RE = re.compile(
    r"(计算机科学与技术|软件工程|人工智能|电子信息工程|通信工程|数据科学与大数据技术|信息与计算科学|自动化|数学与应用数学|网络工程|物联网工程)"
)
_DATE_INTERVAL_RE = re.compile(
    r"((?:19|20)\d\d\s*[-./年]\s*(?:1[0-2]|0?[1-9]))\s*(?:[-~—至到]+)\s*((?:19|20)\d\d\s*[-./年]\s*(?:1[0-2]|0?[1-9])|至今|现在|present)",
    re.IGNORECASE,
)


def extract_resume_structure(
    sanitized_text: str,
    chunks: list[ResumeChunkData],
) -> dict[str, Any]:
    """
    ResumeAgent：从脱敏简历文本与切片中提取院校明文、学历专业明文、去重合并工龄及结构化章节列表。
    """
    # 1. 提取院校明文
    school_plaintext = "未注明院校"
    for uni in PROTECTED_UNIVERSITY_WHITELIST:
        if uni in sanitized_text:
            school_plaintext = uni
            break
    if school_plaintext == "未注明院校":
        m_uni = _UNI_RE.search(sanitized_text)
        if m_uni:
            school_plaintext = m_uni.group(1)

    # 2. 提取最高学历与专业明文
    m_deg = _DEGREE_RE.search(sanitized_text)
    degree_str = m_deg.group(1) if m_deg else "本科"
    m_major = _MAJOR_RE.search(sanitized_text)
    major_str = m_major.group(1) if m_major else "计算机相关专业"
    education_plaintext = f"{school_plaintext} · {major_str} · {degree_str}"

    # 3. 提取工作/项目时间区间并计算并集工龄（剔除教育背景区间）
    work_intervals: list[tuple[str, str]] = []
    for ch in chunks:
        if ch.section_type in ("experience", "projects"):
            for m in _DATE_INTERVAL_RE.finditer(ch.chunk_text):
                work_intervals.append((m.group(1), m.group(2)))

    if not work_intervals:
        for m in _DATE_INTERVAL_RE.finditer(sanitized_text):
            work_intervals.append((m.group(1), m.group(2)))

    experience_years = compute_union_experience_years(work_intervals)

    # 4. 构建结构化章节展示（严格对齐前端 ResumeSection: period, org, description, evidences）
    section_titles = {
        "education": "教育背景",
        "skills": "专业技能与技术栈",
        "experience": "工作与研发经历",
        "projects": "核心项目经历",
        "summary": "个人总结",
        "other": "综合履历详情",
    }

    sections: list[dict[str, Any]] = []
    for ch in chunks:
        lines = [ln.strip() for ln in ch.chunk_text.splitlines() if ln.strip()]
        if not lines:
            continue
        m_date = _DATE_INTERVAL_RE.search(ch.chunk_text)
        period = (
            f"{m_date.group(1)} - {m_date.group(2)}"
            if m_date
            else f"第 {ch.page_number} 页 · 切片 #{ch.chunk_index + 1}"
        )
        org = section_titles.get(ch.section_type, "履历章节")
        if len(lines) >= 2 and len(lines[0]) <= 18:
            body_desc = "\n".join(lines[1:])
        else:
            body_desc = "\n".join(lines)

        sections.append(
            {
                "section_type": ch.section_type,
                "period": period,
                "org": org,
                "description": body_desc,
                "raw_chunk_text": ch.chunk_text,
                "evidences": [],
            }
        )

    if not sections:
        sections.append(
            {
                "section_type": "other",
                "period": "全文概览",
                "org": "综合履历详情",
                "description": sanitized_text.strip(),
                "raw_chunk_text": sanitized_text.strip(),
                "evidences": [],
            }
        )

    return {
        "school_plaintext": school_plaintext,
        "degree": degree_str,
        "major": major_str,
        "education_plaintext": education_plaintext,
        "work_intervals": work_intervals,
        "experience_years": experience_years,
        "sections": sections,
    }
