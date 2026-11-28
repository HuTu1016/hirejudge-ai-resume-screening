import re
from typing import Any

from agents.llm_client import call_llm_json
from pipeline.verifier import skill_matches

# 全行业通用核心能力与资质词库（供确定性扫描与红线防呆过滤共用）
_CANONICAL_SKILLS: list[str] = [
    # 技术研发与数据
    "Python",
    "FastAPI",
    "PostgreSQL",
    "pgvector",
    "LangGraph",
    "LangChain",
    "RAG",
    "Redis",
    "Docker",
    "Kubernetes",
    "React",
    "TypeScript",
    "JavaScript",
    "Tailwind CSS",
    "Zustand",
    "Vite",
    "Vue",
    "Go",
    "Java",
    "Spring Boot",
    "C++",
    "C#",
    "Rust",
    "PyTorch",
    "SQL",
    "Pytest",
    "PowerBI",
    "Tableau",
    # 产品与设计
    "PRD",
    "Axure",
    "Figma",
    "用户增长",
    "商业化变现",
    "A/B测试",
    "数据分析",
    "需求分析",
    "UI设计",
    "交互设计",
    # 市场、运营与销售
    "B2B销售",
    "大客户销售",
    "KA客户管理",
    "CRM",
    "商务谈判",
    "渠道拓展",
    "招投标",
    "新媒体运营",
    "内容运营",
    "社群运营",
    "活动策划",
    "SEM",
    "SEO",
    "品牌营销",
    "ROI优化",
    # 财务、审计与法务
    "CPA",
    "CFA",
    "ACCA",
    "合并报表",
    "税务筹划",
    "财务分析",
    "预算管理",
    "内控审计",
    "IPO审计",
    "SAP",
    "ERP",
    "法律职业资格",
    "合同审查",
    "企业合规",
    "知识产权",
    "劳动法",
    # 人力资源、行政与供应链制造
    "HRBP",
    "人才招聘",
    "绩效管理",
    "薪酬设计",
    "组织发展",
    "员工关系",
    "行政管理",
    "供应链管理",
    "采购谈判",
    "生产计划",
    "质量管理",
    "GMP",
    "ISO9001",
    "PMP",
    "Excel",
]

_DEGREE_ORDER = ["博士", "硕士", "研究生", "本科", "大专"]
_COMMON_REDLINES = ["简历造假", "竞业限制未解除", "竞业限制", "外包挂靠", "学历造假", "违法违纪", "商业舞弊"]
_POSITIVE_PREFIXES = ("精通", "熟悉", "熟练", "掌握", "了解", "具备", "拥有", "擅长", "本科", "硕士", "博士", "大专", "持有")


def _extract_fallback_chinese_keywords(raw_jd: str) -> list[str]:
    """当 JD 为小众垂直行业且无 LLM 时，从 JD 原文提炼中文业务能力短语，绝不硬塞 Python/FastAPI。"""
    candidates = re.findall(r"[\u4e00-\u9fa5]{2,8}(?:管理|能力|经验|分析|策划|销售|谈判|运营|审计|筹划|合规|开发|设计|维护|交付|服务)", raw_jd)
    seen: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.append(item)
        if len(seen) >= 6:
            break
    return seen or ["岗位核心业务能力", "项目推进与交付", "跨部门沟通协作"]


async def parse_jd_to_job_draft(title: str, raw_jd: str) -> dict[str, Any]:
    """
    JobAgent（全行业通用）：
    将任意职能（技术/产品/设计/运营/销售/市场/财务/法务/HR/行政/供应链/医疗/教育等）的非结构化 JD 文本
    解析为结构化岗位画像（capabilities、四维权重、硬性门槛摘要、负向风控红线词）。
    """
    combined = f"{title}\n{raw_jd}"

    llm_data = await call_llm_json(
        system_prompt=(
            "你是智筛(HireJudge)的全行业通用 JobAgent，擅长解析任意公司职能岗位（包括但不限于研发、产品、设计、运营、市场、销售、财务、审计、法务、人力资源、行政、供应链、制造、医疗、教育等）。\n"
            "请从用户输入的岗位名称与 JD 原文中严格提取 JSON：\n"
            '{"capabilities": ["正向核心专业能力/资质/工具词1", ...], '
            '"weights": {"skill": 40, "project": 30, "experience": 20, "education": 10}, '
            '"hard_gates_summary": "一句硬性学历/资质证书/年限/核心经验门槛摘要", '
            '"redline_keywords": ["仅限负向诚信或合规风控词"]}\n'
            "字段铁律：\n"
            "1. capabilities 仅填该岗位对应的正向专业能力、核心资质证书或业务技能词（控制在 6~10 项简洁关键词，严禁臆造与该岗位无关的技术词）；\n"
            "2. weights 需结合岗位职能合理分配（skill=专业能力与资质、project=核心项目与业绩成果、experience=工作资历深度、education=教育背景），四项整数之和必须严格等于 100；\n"
            "3. redline_keywords 仅限【负向背景风控、诚信违纪、合规红线词】（如：简历造假、学历造假、竞业限制未解除、商业舞弊、违法违纪），"
            "严禁将任何正向能力词、资质词或“精通XX/熟悉XX/具备XX”填入 redline_keywords！若 JD 未提及特殊负向风控词，返回 [\"简历造假\", \"竞业限制未解除\"]。"
        ),
        user_prompt=combined,
    )

    # 确定性跨行业词边界扫描保底合并（优先保留 LLM 针对具体岗位的精准提炼，再补充词库命中项）
    detected_caps: list[str] = []
    if llm_data and isinstance(llm_data.get("capabilities"), list):
        for sk in llm_data["capabilities"]:
            s_clean = str(sk).strip()
            if s_clean and s_clean not in detected_caps:
                detected_caps.append(s_clean)

    for sk in _CANONICAL_SKILLS:
        if skill_matches(sk, combined) and all(sk.lower() != c.lower() for c in detected_caps):
            detected_caps.append(sk)

    if not detected_caps:
        detected_caps = _extract_fallback_chinese_keywords(combined)

    # 提取学历与年限硬门槛摘要（支持全学历档位与不限学历）
    deg_found = ""
    if "学历不限" in combined or "不限学历" in combined:
        deg_found = "学历不限"
    else:
        for deg in _DEGREE_ORDER:
            if deg in combined:
                deg_found = f"{deg}及以上学历"
                break
        if not deg_found:
            deg_found = "大专及以上学历"

    m_years = re.search(r"(\d+)\s*年以上", combined)
    exp_gate = f"{m_years.group(1)}年以上相关岗位经验" if m_years else "具备扎实的岗位实战经验"
    top_skills_str = " / ".join(detected_caps[:3])
    deterministic_gate = f"{deg_found} · {exp_gate} · 具备 {top_skills_str} 核心能力"

    hard_gates_summary = (
        str(llm_data.get("hard_gates_summary") or "").strip()
        if llm_data
        else ""
    ) or deterministic_gate
    if deg_found and deg_found != "学历不限" and deg_found[:2] not in hard_gates_summary:
        hard_gates_summary = f"{deg_found} · {hard_gates_summary}"

    # 负向红线词提取（严格剔除任何被误填的正向能力词或正向任职要求）
    cap_lower_set = {c.lower() for c in detected_caps}
    redlines: list[str] = []
    for rl in _COMMON_REDLINES:
        if rl in combined and rl not in redlines:
            redlines.append(rl)
    if llm_data and isinstance(llm_data.get("redline_keywords"), list):
        for rl in llm_data["redline_keywords"]:
            r_clean = str(rl).strip()
            if not r_clean or r_clean in redlines:
                continue
            r_low = r_clean.lower()
            if r_low in cap_lower_set or any(r_clean.startswith(p) for p in _POSITIVE_PREFIXES):
                continue
            if any(skill_matches(sk, r_clean) for sk in _CANONICAL_SKILLS):
                continue
            redlines.append(r_clean)
    if not redlines:
        redlines = ["简历造假", "竞业限制未解除"]

    weights = {"skill": 40, "project": 30, "experience": 20, "education": 10}
    if llm_data and isinstance(llm_data.get("weights"), dict):
        w = llm_data["weights"]
        try:
            cand_w = {
                "skill": int(w.get("skill", 40)),
                "project": int(w.get("project", 30)),
                "experience": int(w.get("experience", 20)),
                "education": int(w.get("education", 10)),
            }
            if sum(cand_w.values()) == 100 and all(v >= 0 for v in cand_w.values()):
                weights = cand_w
        except (TypeError, ValueError):
            pass

    return {
        "title": title.strip() or "未命名招聘岗位",
        "capabilities": detected_caps[:12],
        "weights": weights,
        "hard_gates_summary": hard_gates_summary,
        "redline_keywords": redlines,
    }
