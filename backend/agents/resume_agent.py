import re
from typing import Any

from pipeline.parser import ResumeChunkData
from pipeline.pii_vault import PROTECTED_UNIVERSITY_WHITELIST
from pipeline.verifier import compute_union_experience_years

_UNI_RE = re.compile(r"(?<![在上的就读于])([\u4e00-\u9fa5]{1,14}(?:大学|学院))")
_DEGREE_RE = re.compile(
    r"(博士研究生|硕士研究生|EMBA|MBA|博士|硕士|本科|学士|大专|专科|中专|高中)",
    re.IGNORECASE,
)

# 全行业专业词库（长词优先，避免“临床药学”被截为“药学”、“电气自动化技术”被截为“自动化”）
_MAJOR_TERMS: tuple[str, ...] = tuple(
    sorted(
        (
            "计算机科学与技术", "软件工程", "人工智能", "电子信息工程", "通信工程",
            "数据科学与大数据技术", "信息与计算科学", "信息工程", "电气自动化技术",
            "电气工程及其自动化", "机械设计制造及其自动化", "自动化", "数学与应用数学",
            "网络工程", "物联网工程", "信息安全", "机械工程", "机电一体化", "数控技术",
            "车辆工程", "工业工程", "材料科学与工程", "土木工程", "化学工程与工艺", "环境工程",
            "会计学", "财务管理", "审计学", "金融学", "金融工程", "经济学", "国际经济与贸易",
            "财政学", "税收学", "统计学", "精算学", "资产评估",
            "工商管理", "市场营销", "人力资源管理", "行政管理", "公共事业管理", "电子商务",
            "物流管理", "供应链管理", "信息管理与信息系统", "项目管理", "酒店管理", "旅游管理", "文秘",
            "法学", "知识产权", "民商法", "经济法", "国际法",
            "新闻学", "传播学", "广告学", "网络与新媒体", "汉语言文学", "编辑出版学", "播音与主持艺术",
            "视觉传达设计", "工业设计", "产品设计", "数字媒体艺术", "交互设计", "环境设计", "平面设计", "动画",
            "临床医学", "口腔医学", "临床药学", "药学", "生物医学工程", "护理学", "预防医学",
            "生物科学", "生物技术", "社会体育",
            "教育学", "应用心理学", "心理学", "学前教育", "英语", "商务英语", "翻译", "日语",
        ),
        key=len,
        reverse=True,
    )
)
_MAJOR_RE = re.compile("(" + "|".join(re.escape(m) for m in _MAJOR_TERMS) + ")")

_DATE_INTERVAL_RE = re.compile(
    r"((?:19|20)\d\d\s*[-./年]\s*(?:1[0-2]|0?[1-9]))\s*(?:[-~—至到]+)\s*((?:19|20)\d\d\s*[-./年]\s*(?:1[0-2]|0?[1-9])|至今|现在|present)",
    re.IGNORECASE,
)

_DEGREE_NORMALIZE_MAP = {
    "博士研究生": "博士研究生",
    "博士": "博士",
    "硕士研究生": "硕士研究生",
    "硕士": "硕士",
    "mba": "硕士",
    "emba": "硕士",
    "本科": "本科",
    "学士": "本科",
    "大专": "大专",
    "专科": "大专",
    "中专": "中专",
    "高中": "高中",
}


def _collect_education_scope(sanitized_text: str, chunks: list[ResumeChunkData]) -> str:
    """
    限定教育信息抽取作用域：
    1. 优先取 section_type == 'education' 的切片文本；
    2. 再补充全文中包含“大学/学院/学历/本科/硕士/大专/博士/专业：”的局部行；
    防止工作经历中的否定句（如“无供应链管理经历”）被误当作候选人所学专业！
    """
    edu_parts = [ch.chunk_text for ch in chunks if ch.section_type == "education"]
    if edu_parts:
        return "\n".join(edu_parts)

    edu_lines = [
        ln.strip()
        for ln in sanitized_text.splitlines()
        if any(kw in ln for kw in ("大学", "学院", "学历", "本科", "硕士", "博士", "大专", "专科", "专业"))
    ]
    return "\n".join(edu_lines) if edu_lines else sanitized_text[:400]


def _extract_major_from_edu_context(edu_scope: str, school: str) -> str:
    """
    全行业专业抽取（严格限定在教育背景作用域内）：
    1. 优先命中长词排序后的全行业专业词库；
    2. 未命中时尝试从教育背景行中解析「院校 专业 学历」三段结构；
    3. 严禁虚构硬编码为“计算机相关专业”，确实缺失时返回空串。
    """
    m_major = _MAJOR_RE.search(edu_scope)
    if m_major:
        return m_major.group(1)

    if school and school != "未注明院校":
        pat = re.compile(
            re.escape(school)
            + r"[\s·|/，,-]+([\u4e00-\u9fa5A-Za-z]{2,16})[\s·|/，,-]+(?:博士研究生|硕士研究生|EMBA|MBA|博士|硕士|本科|学士|大专|专科)",
            re.IGNORECASE,
        )
        m_ctx = pat.search(edu_scope)
        if m_ctx:
            cand = m_ctx.group(1).strip()
            if cand and not _DEGREE_RE.fullmatch(cand) and "学院" not in cand:
                return cand

    m_label = re.search(r"专业\s*[:：]\s*([\u4e00-\u9fa5A-Za-z]{2,18})", edu_scope)
    if m_label:
        return m_label.group(1).strip()

    return ""


def extract_resume_structure(
    sanitized_text: str,
    chunks: list[ResumeChunkData],
) -> dict[str, Any]:
    """
    ResumeAgent（全行业通用）：
    从脱敏简历文本与切片中提取院校明文、真实学历与专业明文、去重合并工龄及全职能结构化章节列表。
    """
    edu_scope = _collect_education_scope(sanitized_text, chunks)

    # 1. 提取院校明文（优先教育作用域，再兜底全文）
    school_plaintext = "未注明院校"
    for scope in (edu_scope, sanitized_text):
        for uni in PROTECTED_UNIVERSITY_WHITELIST:
            if uni in scope:
                school_plaintext = uni
                break
        if school_plaintext != "未注明院校":
            break
    if school_plaintext == "未注明院校":
        m_uni = _UNI_RE.search(edu_scope) or _UNI_RE.search(sanitized_text)
        if m_uni:
            school_plaintext = m_uni.group(1)

    # 2. 提取最高学历与真实专业明文（限定在教育作用域，绝不误扫工作经历且绝不硬编码“计算机相关专业”）
    m_deg = _DEGREE_RE.search(edu_scope) or _DEGREE_RE.search(sanitized_text)
    if m_deg:
        raw_deg = m_deg.group(1)
        degree_str = _DEGREE_NORMALIZE_MAP.get(raw_deg.lower(), _DEGREE_NORMALIZE_MAP.get(raw_deg, raw_deg))
    else:
        degree_str = "未注明学历"

    major_str = _extract_major_from_edu_context(edu_scope, school_plaintext)
    if major_str:
        education_plaintext = f"{school_plaintext} · {major_str} · {degree_str}"
    else:
        education_plaintext = f"{school_plaintext} · {degree_str}"

    # 3. 提取工作/项目/业绩时间区间并计算并集工龄（剔除教育背景区间）
    work_intervals: list[tuple[str, str]] = []
    for ch in chunks:
        if ch.section_type in ("experience", "projects"):
            for m in _DATE_INTERVAL_RE.finditer(ch.chunk_text):
                work_intervals.append((m.group(1), m.group(2)))

    if not work_intervals:
        for m in _DATE_INTERVAL_RE.finditer(sanitized_text):
            work_intervals.append((m.group(1), m.group(2)))

    experience_years = compute_union_experience_years(work_intervals)

    # 4. 构建全行业通用结构化章节展示（严格对齐前端 ResumeSection）
    section_titles = {
        "education": "教育背景",
        "skills": "专业能力与资质证书",
        "experience": "工作与任职经历",
        "projects": "核心项目与业绩亮点",
        "summary": "个人总结与优势",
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
        "major": major_str or "未注明专业",
        "education_plaintext": education_plaintext,
        "work_intervals": work_intervals,
        "experience_years": experience_years,
        "sections": sections,
    }
