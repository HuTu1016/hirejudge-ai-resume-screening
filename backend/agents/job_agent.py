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


async def parse_jd_to_job_draft(title: str, raw_jd: str) -> dict[str, Any]:
    """
    JobAgent：将非结构化 JD 文本解析为结构化岗位画像（capabilities、四维权重、硬性门槛摘要、红线词）。
    """
    combined = f"{title}\n{raw_jd}"

    llm_data = await call_llm_json(
        system_prompt=(
            "你是智筛(HireJudge)的 JobAgent。请从用户输入的岗位名称与 JD 原文中提取 JSON："
            '{"capabilities": ["技能1", ...], "weights": {"skill": 45, "project": 25, "experience": 15, "education": 15}, '
            '"hard_gates_summary": "一句硬性门槛摘要", "redline_keywords": ["红线词1"]}'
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

    # 红线词提取
    redlines: list[str] = []
    for rl in _COMMON_REDLINES:
        if rl in combined and rl not in redlines:
            redlines.append(rl)
    if llm_data and isinstance(llm_data.get("redline_keywords"), list):
        for rl in llm_data["redline_keywords"]:
            r_clean = str(rl).strip()
            if r_clean and r_clean not in redlines:
                redlines.append(r_clean)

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
