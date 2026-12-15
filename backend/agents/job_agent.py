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


def _build_fallback_standard_jd(title: str, department: str, raw_jd: str, caps: list[str], hard_gate: str) -> str:
    """当 LLM 不可用时，基于岗位名称、用户输入需求与提炼能力生成规范可读的「岗位职责 + 任职要求」兜底 JD。"""
    clean_title = title.strip() or "目标岗位"
    clean_dept = department.strip() or "业务团队"
    clean_raw = raw_jd.strip()
    if "岗位职责" in clean_raw and "任职要求" in clean_raw and len(clean_raw) >= 120:
        return clean_raw
    caps_str = "、".join(caps[:6]) if caps else "岗位核心专业技能"
    user_clause = f"1. 核心业务需求覆盖：{clean_raw}\n" if clean_raw else ""
    start_idx = 2 if clean_raw else 1
    return (
        f"岗位职责：\n"
        f"{user_clause}"
        f"{start_idx}. 承担{clean_dept}「{clean_title}」核心业务目标与项目交付，保障高质量按期落地；\n"
        f"{start_idx + 1}. 围绕 {caps_str} 持续优化工作流程、方法论与产出效率，形成可复用的团队标准；\n"
        f"{start_idx + 2}. 协同上下游跨部门团队推进需求拆解、方案评审、进度跟进与上线复盘。\n\n"
        f"任职要求：\n"
        f"1. {hard_gate}；\n"
        f"2. 扎实掌握 {caps_str} 等核心能力，有完整的实战案例与可量化业务成果；\n"
        f"3. 具备良好的结构化分析、跨部门沟通协作与问题解决能力，责任心强、结果导向。"
    )


async def parse_jd_to_job_draft(title: str, raw_jd: str, department: str = "") -> dict[str, Any]:
    """
    全行业岗位建模与市场对标 JD 生成引擎：
    即使 HR 不熟悉目标岗位的专业术语，仅输入岗位名称或几句粗略需求，
    也能对照当前招聘市场主流用人标准并 100% 覆盖保留用户输入要点，生成：
    1. 标准化、正式可读的完整「岗位职责 + 任职要求」JD 正文；
    2. 6~10 个精炼的核心能力与资质短词标签（非长句）；
    3. 契合该职能特征的四维评估权重默认配比（总和 100%）；
    4. 一票否决硬门槛摘要与纯负向风控红线词。
    """
    clean_title = (title or "").strip()
    clean_dept = (department or "").strip()
    clean_raw = (raw_jd or "").strip()
    combined = "\n".join(x for x in (clean_title, clean_dept, clean_raw) if x)

    llm_data = await call_llm_json(
        system_prompt=(
            "你是智筛（HireJudge）的资深全行业招聘专家与岗位建模顾问，精通研发、产品、设计、运营、市场、销售、财务、审计、法务、人力资源、行政、供应链、制造、医疗、教育等全部职能的市场招聘标准。\n"
            "你的核心目标：帮助不熟悉具体业务细节的 HR，对照当前中国企业招聘市场主流标准，并 100% 完整覆盖、融合用户已输入的每一项具体需求（学历、年限、技能、行业场景、特殊要求绝不能漏掉），生成一份专业、可直接发布的标准企业岗位说明书（JD）及结构化筛选画像。\n\n"
            "请严格输出以下 JSON（不附加任何解释文字）：\n"
            "{\n"
            '  "title": "规范化岗位名称",\n'
            '  "department": "建议所属部门（若用户已填则优先沿用）",\n'
            '  "description": "岗位职责：\\n1. ...\\n2. ...\\n3. ...\\n4. ...\\n\\n任职要求：\\n1. ...\\n2. ...\\n3. ...\\n4. ...",\n'
            '  "capabilities": ["精炼短词1", "精炼短词2", ...],\n'
            '  "weights": {"skill": <整数>, "project": <整数>, "experience": <整数>, "education": <整数>},\n'
            '  "hard_gates_summary": "一句清晰硬门槛摘要（如：本科及以上学历 · 3年以上相关经验 · 具备核心资质）",\n'
            '  "redline_keywords": ["仅限负向诚信或合规风控词"]\n'
            "}\n\n"
            "严格约束：\n"
            "1. description 必须对照市场主流标准补全为正式、可衡量的「岗位职责（4~6条）」与「任职要求（4~6条）」，且必须 100% 吸收并保留用户原文中提及的所有具体要求、技术栈、证书、学历或业务场景；禁止照搬一两句空话应付。\n"
            "2. capabilities 必须为 6~10 个简短、原子化的核心能力/工具/资质短词（每词 2~10 字，如：高并发架构、PostgreSQL、Redis缓存、分布式治理、容器化部署），严禁把整段长句子当作标签，且不要重复表达同一能力！\n"
            "3. weights 必须根据不同职能的实际用人侧重差异化推荐默认配比（禁止所有岗位千篇一律写 40/30/20/10）：skill=专业技能与资质、project=项目与业绩成果、experience=工作年限与行业资历、education=教育背景；四项整数之和严格等于 100，最多允许 1 项为 0。参考规律：技术研发/财务CPA/法务等专业门槛岗侧重 skill(45)+project(25)+experience(20)+education(10)；销售/大客户/BD等结果导向岗侧重 project(40)+experience(30)+skill(25)+education(5)；产品/运营/增长岗侧重 skill(35)+project(35)+experience(20)+education(10)；校招/管培/研究岗提高 education(20~25)。\n"
            "4. redline_keywords 仅限【负向诚信/背景/合规风险词】（如：简历造假、学历造假、竞业限制未解除、商业舞弊），严禁填入正向技能或要求；若无特殊要求则返回 [\"简历造假\", \"竞业限制未解除\"]。\n"
            "5. 全文严禁使用任何表情符号（Emoji）、图标符号或颜文字，保持正式克制的企业书面语。"
        ),
        user_prompt=(
            f"岗位名称：{clean_title or '（未填写，请根据需求提炼）'}\n"
            f"所属部门：{clean_dept or '（未填写，请按职能建议）'}\n"
            f"用户输入的原始需求 / JD：\n{clean_raw or '（用户暂未填写具体细节，请完全对照当前市场主流标准为该岗位生成专业、可直接使用的岗位职责与任职要求）'}"
        ),
        timeout_seconds=60.0,
    )

    out_title = clean_title or (str(llm_data.get("title") or "").strip() if llm_data else "") or "未命名招聘岗位"
    out_dept = clean_dept or (str(llm_data.get("department") or "").strip() if llm_data else "") or "综合业务部"

    # 确定性跨行业词边界扫描保底合并（优先保留 LLM 针对具体岗位的精准提炼，再补充词库命中项）
    detected_caps: list[str] = []
    if llm_data and isinstance(llm_data.get("capabilities"), list):
        for sk in llm_data["capabilities"]:
            s_clean = str(sk).strip()
            if s_clean and len(s_clean) <= 18 and s_clean not in detected_caps:
                detected_caps.append(s_clean)

    scan_corpus = f"{combined}\n{str(llm_data.get('description') or '') if llm_data else ''}"
    if len(detected_caps) < 6:
        for sk in _CANONICAL_SKILLS:
            sk_low = sk.lower()
            if skill_matches(sk, scan_corpus) and all(
                sk_low not in c.lower() and c.lower() not in sk_low for c in detected_caps
            ):
                detected_caps.append(sk)
            if len(detected_caps) >= 8:
                break

    if not detected_caps:
        detected_caps = _extract_fallback_chinese_keywords(scan_corpus)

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
            deg_found = "本科及以上学历"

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

    # 标准化市场对标 JD 正文
    generated_desc = (
        str(llm_data.get("description") or "").strip()
        if llm_data
        else ""
    )
    if len(generated_desc) < 40:
        generated_desc = _build_fallback_standard_jd(
            out_title, out_dept, clean_raw, detected_caps, hard_gates_summary
        )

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
            if sum(cand_w.values()) == 100 and all(v >= 0 for v in cand_w.values()) and sum(1 for v in cand_w.values() if v == 0) <= 1:
                weights = cand_w
        except (TypeError, ValueError):
            pass

    return {
        "title": out_title,
        "department": out_dept,
        "description": generated_desc,
        "capabilities": detected_caps[:10],
        "weights": weights,
        "hard_gates_summary": hard_gates_summary,
        "redline_keywords": redlines,
    }
