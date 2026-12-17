"""
强制安全护栏中间件（非可选工具，模型无法绕过）：
1. 出口 PII 断言（AGENT-3）：任何发往云端大模型的消息在出网前强制扫描未脱敏手机/邮箱/身份证；
2. 输出护栏：最终面向用户的文本强制执行 PII 二次清洗与 [E#] 幻觉引用剔除；
3. 污染传播（R5）：读取候选人私有数据后自动剥离外网检索工具；读取外网或命中注入后收紧外部写权限；
4. 长期记忆偏见过滤（R9）：禁止写入任何关于性别/年龄/婚育/地域/院校歧视的候选人群体偏好。
"""

from dataclasses import dataclass
import re
from typing import Any

_PHONE_EGRESS_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?(1[3-9]\d{9})(?!\d)")
_IDCARD_EGRESS_RE = re.compile(
    r"(?<!\d)([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])(?!\d)"
)
_EMAIL_EGRESS_RE = re.compile(r"[A-Za-z0-9._%+\-*]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CITATION_TAG_RE = re.compile(r"\[(?:E|依据\s*)(\d+)\]", re.IGNORECASE)
_CAND_ANY_CODE_RE = re.compile(
    r"(?:CAND[-_\s]*|候选人\s*#?|第\s*)(\d{1,5})(?:\s*号)?|^(\d{1,5})\s*号(?:候选人)?$",
    re.IGNORECASE,
)


def normalize_candidate_code(raw: str | None) -> str | None:
    """将用户输入或模型传入的「候选人 001」「001号」「CAND-001」统一标准化为数据库存储代号 CAND-001。"""
    s = (raw or "").strip()
    if not s:
        return None
    m = _CAND_ANY_CODE_RE.search(s)
    if m:
        digits = m.group(1) or m.group(2)
        if digits:
            return f"CAND-{int(digits):03d}"
    return s.upper()


def format_candidate_display(code: str | None) -> str:
    """将内部匿名代号 CAND-001 转为面向业务人员的自然中文「候选人 001」。"""
    s = (code or "").strip()
    if not s:
        return "当前候选人"
    m = re.fullmatch(r"CAND[-_\s]*(\d{1,5})", s, re.IGNORECASE)
    if m:
        return f"候选人 {int(m.group(1)):03d}"
    return s

# 长期记忆禁止写入的候选人群体特征与就业歧视模式
_MEMORY_BIAS_RE = re.compile(
    r"(不要.{0,8}(?:女|男|已婚|未婚|生育|怀孕|大龄|35岁|30岁|外地|某省|非985|非211|专科|双非))"
    r"|(优先.{0,8}(?:男性|女性|未婚|未育|单身|本地户籍))"
    r"|((?:性别|年龄|婚育|婚姻|生育|星座|属相|户籍|籍贯).{0,8}(?:限制|过滤|淘汰|扣分|加分|一票否决))",
    re.IGNORECASE,
)


@dataclass
class TaintState:
    """单次智能体运行的上下文污染状态机。"""

    candidate_data: bool = False
    web_content: bool = False
    injection: bool = False
    pii_blocked: bool = False

    def apply_taints(self, labels: frozenset[str] | set[str]) -> None:
        if "candidate_data" in labels:
            self.candidate_data = True
        if "web_content" in labels:
            self.web_content = True
        if "injection" in labels:
            self.injection = True

    def to_dict(self) -> dict[str, bool]:
        return {
            "candidate_data": self.candidate_data,
            "web_content": self.web_content,
            "injection": self.injection,
            "pii_blocked": self.pii_blocked,
        }


def scrub_text_pii_with_flag(text: str) -> tuple[str, bool]:
    """扫描并清洗未脱敏手机号、身份证号与明文邮箱，返回 (清洗后文本, 是否命中明文PII)。"""
    if not text:
        return text, False

    hit = False

    def _on_phone(_m: re.Match[str]) -> str:
        nonlocal hit
        hit = True
        return "[手机号已合规屏蔽]"

    def _on_idcard(_m: re.Match[str]) -> str:
        nonlocal hit
        hit = True
        return "[证件号已合规屏蔽]"

    def _on_email(m: re.Match[str]) -> str:
        nonlocal hit
        raw = m.group(0)
        # 保留带 *** 的合规半掩码邮箱，以及内部技术示例域名 example.com
        if "***" in raw or raw.lower().endswith("@example.com"):
            return raw
        hit = True
        return "[邮箱已合规屏蔽]"

    cleaned = _PHONE_EGRESS_RE.sub(_on_phone, text)
    cleaned = _IDCARD_EGRESS_RE.sub(_on_idcard, cleaned)
    cleaned = _EMAIL_EGRESS_RE.sub(_on_email, cleaned)
    return cleaned, hit


def scrub_outbound_llm_messages(
    messages: list[dict[str, Any]],
    taint: TaintState | None = None,
) -> list[dict[str, Any]]:
    """
    云端大模型请求出口强制隐私闸门（AGENT-3）：
    深度复制并扫描所有待发送消息的 content 与 tool_calls arguments，杜绝任何明文 PII 出境。
    """
    sanitized: list[dict[str, Any]] = []
    any_blocked = False
    for msg in messages:
        copied = dict(msg)
        content = copied.get("content")
        if isinstance(content, str) and content:
            cleaned, hit = scrub_text_pii_with_flag(content)
            copied["content"] = cleaned
            if hit:
                any_blocked = True
        if "tool_calls" in copied and isinstance(copied["tool_calls"], list):
            new_tcs = []
            for tc in copied["tool_calls"]:
                tc_copy = dict(tc)
                fn = tc_copy.get("function")
                if isinstance(fn, dict) and isinstance(fn.get("arguments"), str):
                    fn_copy = dict(fn)
                    c_args, hit = scrub_text_pii_with_flag(fn_copy["arguments"])
                    fn_copy["arguments"] = c_args
                    tc_copy["function"] = fn_copy
                    if hit:
                        any_blocked = True
                new_tcs.append(tc_copy)
            copied["tool_calls"] = new_tcs
        sanitized.append(copied)

    if any_blocked and taint is not None:
        taint.pii_blocked = True
    return sanitized


def scrub_output_pii(text: str) -> str:
    """面向前端输出的强制 PII 二次清洗护栏。"""
    cleaned, _ = scrub_text_pii_with_flag(text)
    return cleaned


def filter_valid_citations(
    answer_text: str,
    evidence_map: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """强制剔除模型虚构的 [E#] 引用编号，仅保留真实存在于本次 evidence_map 的证据项。"""
    cited_tags: list[str] = []
    for m in _CITATION_TAG_RE.findall(answer_text or ""):
        tag = f"E{m}"
        if tag in evidence_map and tag not in cited_tags:
            cited_tags.append(tag)
    if cited_tags:
        return [evidence_map[t] for t in cited_tags]
    return list(evidence_map.values())[:4]


def validate_memory_bias_free(
    key: str,
    value: str,
    redline_words: list[str] | None = None,
) -> tuple[bool, str | None]:
    """
    校验待写入的长期偏好记忆是否包含人口学偏见或就业歧视规则（R9）：
    长期记忆仅允许存工作流格式、常用岗位、面试官排期习惯、邮件落款等办公偏好。
    """
    combined = f"{key} {value}".strip()
    if _MEMORY_BIAS_RE.search(combined):
        return (
            False,
            "拒绝写入长期记忆：检测到涉及性别/年龄/婚育/户籍/院校歧视的群体偏好，违反招聘公平与劳动合规准则。",
        )
    _, has_pii = scrub_text_pii_with_flag(combined)
    if has_pii:
        return (
            False,
            "拒绝写入长期记忆：偏好内容不得包含未脱敏手机号、邮箱或身份证号。",
        )
    for kw in redline_words or []:
        if kw and kw.lower() in combined.lower():
            return False, f"拒绝写入长期记忆：命中合规风控词「{kw}」。"
    return True, None
