import re
from typing import Any

from agents.llm_client import call_llm_json
from pipeline.verifier import skill_matches

_CANONICAL_SKILLS: list[str] = [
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
]

_DEGREE_ORDER = ["博士", "硕士", "研究生", "本科", "大专"]
_COMMON_REDLINES = ["简历造假", "竞业限制未解除", "竞业限制", "外包挂靠", "学历造假"]
_POSITIVE_PREFIXES = ("精通", "熟悉", "熟练", "掌握", "了解", "具备", "拥有", "擅长", "本科", "硕士", "博士")


async def parse_jd_to_job_draft(title: str, raw_jd: str) -> dict[str, Any]:
    """
    JobAgent：将非结构化 JD 文本解析为结构化岗位画像（capabilities、四维权重、硬性门槛摘要、红线词）。
    """
    combined = f"{title}\n{raw_jd}"

    llm_data = await call_llm_json(
        system_prompt=(
            "你是智筛(HireJudge)的 JobAgent。请从用户输入的岗位名称与 JD 原文中严格提取 JSON：\n"
            '{"capabilities": ["正向技术技能1", ...], '
            '"weights": {"skill": 45, "project": 25, "experience": 15, "education": 15}, '
            '"hard_gates_summary": "一句硬性学历/年限/必持技能门槛摘要", '
            '"redline_keywords": ["仅限负向诚信或合规风控词"]}\n'
            "字段铁律：\n"
            "1. capabilities 仅填正向技术栈与核心能力词（控制在 6~10 项简洁关键词）；\n"
            "2. redline_keywords 仅限【负向背景风控、诚信违纪、合规红线词】（如：简历造假、学历造假、竞业限制未解除、外包挂靠、违法违纪），"
            "严禁将任何正向技术栈、任职要求或“精通XX/熟悉XX”填入 redline_keywords！若 JD 未提及特殊负向风控词，返回 [\"简历造假\", \"竞业限制未解除\"]；\n"
            "3. weights 四项整数之和必须严格等于 100。"
        ),
        user_prompt=combined,
    )

    # 确定性技能词边界扫描保底合并
    detected_caps: list[str] = []
    for sk in _CANONICAL_SKILLS:
        if skill_matches(sk, combined) and sk not in detected_caps:
            detected_caps.append(sk)

    if llm_data and isinstance(llm_data.get("capabilities"), list):
        for sk in llm_data["capabilities"]:
            s_clean = str(sk).strip()
            if s_clean and s_clean not in detected_caps:
                detected_caps.append(s_clean)

    if not detected_caps:
        detected_caps = ["Python", "FastAPI", "PostgreSQL"]

    # 提取学历与年限硬门槛摘要
    deg_found = "本科及以上学历"
    for deg in _DEGREE_ORDER:
        if deg in combined:
            deg_found = f"{deg}及以上学历"
            break

    m_years = re.search(r"(\d+)\s*年以上", combined)
    exp_gate = f"{m_years.group(1)}年以上相关研发经验" if m_years else "具备扎实的工程实践经验"
    top_skills_str = " / ".join(detected_caps[:3])
    deterministic_gate = f"{deg_found} · {exp_gate} · 必持 {top_skills_str} 核心技能"

    hard_gates_summary = (
        str(llm_data.get("hard_gates_summary") or "").strip()
        if llm_data
        else ""
    ) or deterministic_gate
    if deg_found[:2] not in hard_gates_summary:
        hard_gates_summary = f"{deg_found} · {hard_gates_summary}"

    # 红线词提取（严格剔除任何被误填的正向技能词或正向任职要求）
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

    weights = {"skill": 45, "project": 25, "experience": 15, "education": 15}
    if llm_data and isinstance(llm_data.get("weights"), dict):
        w = llm_data["weights"]
        try:
            cand_w = {
                "skill": int(w.get("skill", 45)),
                "project": int(w.get("project", 25)),
                "experience": int(w.get("experience", 15)),
                "education": int(w.get("education", 15)),
            }
            if sum(cand_w.values()) == 100 and all(v >= 0 for v in cand_w.values()):
                weights = cand_w
        except (TypeError, ValueError):
            pass

    return {
        "title": title.strip() or "未命名技术岗位",
        "capabilities": detected_caps[:12],
        "weights": weights,
        "hard_gates_summary": hard_gates_summary,
        "redline_keywords": redlines,
    }
