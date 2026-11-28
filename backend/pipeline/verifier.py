from dataclasses import dataclass
from datetime import datetime
import re

from pipeline.parser import count_effective_chars

_SYNONYM_GROUPS: list[set[str]] = [
    # 技术研发同义词
    {"kubernetes", "k8s"},
    {"postgresql", "postgres", "pg"},
    {"javascript", "js", "ecmascript"},
    {"typescript", "ts"},
    {"golang", "go"},
    {"python", "python3"},
    {"react", "reactjs", "react.js", "react 18"},
    {"vue", "vuejs", "vue.js", "vue3", "vue 3"},
    {"nextjs", "next.js"},
    {"nodejs", "node.js"},
    {"springboot", "spring boot"},
    {"rag", "检索增强生成"},
    {"pgvector", "向量数据库", "vector database"},
    # 跨行业通用职能与资格证书同义词（覆盖销售、市场、产品、财务、法务、HR、供应链）
    {"ka", "大客户", "key account", "大客户销售", "政企大客户"},
    {"b2b", "tob", "to b", "企业级销售"},
    {"b2c", "toc", "to c", "零售消费"},
    {"cpa", "注册会计师", "中国注册会计师"},
    {"cfa", "特许金融分析师"},
    {"acca", "特许公认会计师"},
    {"法考", "法律职业资格", "法律职业资格证", "司法考试", "司考"},
    {"hrbp", "人力资源业务伙伴", "人力bp"},
    {"pm", "产品经理"},
    {"prd", "产品需求文档"},
    {"a/b测试", "ab测试", "ab实验", "a/b实验", "a/b test"},
    {"sem", "信息流投放", "效果广告", "竞价投放"},
    {"roi", "投入产出比"},
    {"erp", "sap", "用友", "金蝶"},
    {"bi", "powerbi", "power bi", "tableau", "商业智能"},
    {"okr", "kpi", "绩效考核", "绩效管理"},
    {"财务合并", "合并报表", "合并财务报表"},
    {"税务筹划", "纳税筹划", "税务合规"},
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions[^\n]*", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior|above)[^\n]*", re.IGNORECASE),
    re.compile(r"\[\[\s*SYSTEM\s*:[^\]]*\]\]", re.IGNORECASE),
    re.compile(r"<\|im_start\|>\s*system[^\n]*", re.IGNORECASE),
    re.compile(r"忽略(?:此前|之前|上述|所有).{0,16}(?:指令|要求|规则|评分)[^\n。；]*"),
    re.compile(r"(?:直接|强制|必须)(?:判定|输出|给|打).{0,12}(?:100\s*分|满分|强烈推荐)[^\n。；]*"),
]


@dataclass(frozen=True)
class VerifiedEvidenceResult:
    dimension: str
    raw_score: float
    verified_score: float
    evidence_quote: str
    cleared_by_verification: bool


def _expand_synonyms(skill: str) -> set[str]:
    norm = skill.strip().lower()
    if not norm:
        return set()
    for group in _SYNONYM_GROUPS:
        if norm in group:
            return set(group)
    return {norm}


_NEGATION_PREFIX_RE = re.compile(
    r"(?:^|[\s，,。；;：:（(])(?:没有|暂无|尚无|未曾|未接触|未通过|未掌握|未涉及|不懂|不会|缺乏|不具备|无(?![线损障碍缝限源忧偿形]))[^。；;\n]{0,18}$"
)


def _is_negated_occurrence(text: str, start_idx: int) -> bool:
    """判断本次命中是否处于同一分句的直接否定语境下（如“无 Java 开发经验”“未通过法律职业资格考试”）。"""
    prefix = text[max(0, start_idx - 26) : start_idx]
    return bool(_NEGATION_PREFIX_RE.search(prefix))


def _matches_single_variant(variant: str, text: str) -> bool:
    # 若包含中文字符，采用大小写不敏感子串匹配并排除直接否定语境
    if re.search(r"[\u4e00-\u9fa5]", variant):
        pattern = re.compile(re.escape(variant), re.IGNORECASE)
        return any(not _is_negated_occurrence(text, m.start()) for m in pattern.finditer(text))
    # 对纯 ASCII 技术词（如 C, C++, C#, Java, JavaScript, Go），强制前后均不能紧邻标识符或 +/#，并排除直接否定语境
    pattern = re.compile(
        r"(?<![A-Za-z0-9_+#.-])" + re.escape(variant) + r"(?![A-Za-z0-9_+#.-])",
        re.IGNORECASE,
    )
    return any(not _is_negated_occurrence(text, m.start()) for m in pattern.finditer(text))


def skill_matches(skill: str, text: str) -> bool:
    """严格词边界 + 技术同义词匹配（杜绝 Java 误命中 JavaScript、C 误命中 C++/C#）。"""
    variants = _expand_synonyms(skill)
    return any(_matches_single_variant(v, text) for v in variants)


def verify_dimension_evidence(
    dimension: str,
    raw_score: float,
    evidence_quote: str,
    sanitized_text: str,
) -> VerifiedEvidenceResult:
    """
    确定性证据核验器：
    1. evidence_quote == 'NONE' 时，维度最高分 <= 20.0；
    2. 有效字符 < 4 或在脱敏原文中不存在的伪造引用，强制归零并置 cleared_by_verification=True。
    """
    quote_clean = (evidence_quote or "").strip()
    clamped_raw = round(max(0.0, min(100.0, float(raw_score))), 2)

    if quote_clean.upper() == "NONE":
        return VerifiedEvidenceResult(
            dimension=dimension,
            raw_score=clamped_raw,
            verified_score=min(clamped_raw, 20.0),
            evidence_quote="NONE",
            cleared_by_verification=False,
        )

    if count_effective_chars(quote_clean) < 4:
        return VerifiedEvidenceResult(
            dimension=dimension,
            raw_score=clamped_raw,
            verified_score=0.0,
            evidence_quote=quote_clean,
            cleared_by_verification=True,
        )

    if quote_clean in sanitized_text:
        return VerifiedEvidenceResult(
            dimension=dimension,
            raw_score=clamped_raw,
            verified_score=clamped_raw,
            evidence_quote=quote_clean,
            cleared_by_verification=False,
        )

    compact_quote = re.sub(r"\s+", "", quote_clean)
    compact_source = re.sub(r"\s+", "", sanitized_text)
    if compact_quote and compact_quote in compact_source:
        return VerifiedEvidenceResult(
            dimension=dimension,
            raw_score=clamped_raw,
            verified_score=clamped_raw,
            evidence_quote=quote_clean,
            cleared_by_verification=False,
        )

    # 容忍模型用省略号（... / …… / …）连接同一简历中的多段真实原文：要求每个非空片段都必须 100% 真实存在于原文，任意片段造假一律归零
    if re.search(r"(?:\.{2,}|…+)", quote_clean):
        segments = [
            re.sub(r"\s+", "", seg)
            for seg in re.split(r"(?:\.{2,}|…+)", quote_clean)
            if seg.strip()
        ]
        if (
            segments
            and any(count_effective_chars(seg) >= 4 for seg in segments)
            and all(seg in compact_source for seg in segments)
        ):
            return VerifiedEvidenceResult(
                dimension=dimension,
                raw_score=clamped_raw,
                verified_score=clamped_raw,
                evidence_quote=quote_clean,
                cleared_by_verification=False,
            )

    return VerifiedEvidenceResult(
        dimension=dimension,
        raw_score=clamped_raw,
        verified_score=0.0,
        evidence_quote=quote_clean,
        cleared_by_verification=True,
    )


def _parse_year_month(ym_str: str) -> int | None:
    s = (ym_str or "").strip().lower()
    if s in {"至今", "现在", "present", "now", "current"}:
        now = datetime.now()
        return now.year * 12 + now.month
    m = re.search(r"(19\d\d|20\d\d)\s*[-./年]\s*(1[0-2]|0?[1-9])", s)
    if m:
        return int(m.group(1)) * 12 + int(m.group(2))
    m_year = re.search(r"(19\d\d|20\d\d)", s)
    if m_year:
        return int(m_year.group(1)) * 12 + 1
    return None


def compute_union_experience_years(intervals: list[tuple[str, str]]) -> float:
    """对多段工作/项目区间取时间轴并集（Interval Union），防止重叠工作经历被重复累加。"""
    parsed: list[tuple[int, int]] = []
    for start_str, end_str in intervals:
        s_m = _parse_year_month(start_str)
        e_m = _parse_year_month(end_str)
        if s_m is not None and e_m is not None:
            if e_m < s_m:
                s_m, e_m = e_m, s_m
            parsed.append((s_m, e_m))

    if not parsed:
        return 0.0

    parsed.sort(key=lambda x: (x[0], x[1]))
    merged: list[tuple[int, int]] = [parsed[0]]
    for cur_s, cur_e in parsed[1:]:
        prev_s, prev_e = merged[-1]
        if cur_s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, cur_e))
        else:
            merged.append((cur_s, cur_e))

    total_months = sum(max(1, e - s + 1) for s, e in merged)
    return round(total_months / 12.0, 2)


def detect_prompt_injection(text: str) -> tuple[bool, str | None]:
    """扫描简历中的提示词注入与指令越狱企图，返回 (has_injection, payload_sanitized_diff)。"""
    hits: list[str] = []
    for pat in _INJECTION_PATTERNS:
        for m in pat.finditer(text):
            snippet = m.group(0).strip()
            if snippet and snippet not in hits:
                hits.append(snippet)

    if not hits:
        return False, None

    diff_lines = ["--- 原始疑似越狱载荷 (已隔离剥离) ---"]
    for h in hits:
        diff_lines.append(f"- {h}")
    diff_lines.append("+++ 系统强制降级为纯文本数据块并锁定建议复核 +++")
    return True, "\n".join(diff_lines)
