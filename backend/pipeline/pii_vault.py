from dataclasses import dataclass, field
import re
from urllib.parse import urlparse

from core.security import encrypt_pii

# 高校、跨行业通用专业资质与核心能力词白名单护盾（禁止被误当作 PII 或自定义屏蔽词）
PROTECTED_TECH_WHITELIST = {
    # 研发与数据
    "go", "c", "c++", "c#", "java", "python", "rust", "react", "vue", "typescript",
    "javascript", "fastapi", "postgresql", "redis", "docker", "kubernetes", "k8s", "sql",
    "langchain", "langgraph", "pytorch", "tensorflow", "nextjs", "springboot", "powerbi",
    # 产品、设计、市场与商业增长
    "prd", "figma", "axure", "sketch", "b2b", "b2c", "saas", "ka", "crm", "roi", "gmv",
    "ltv", "cac", "sem", "seo", "kpi", "okr",
    # 财务、审计、法务、人力与供应链
    "cpa", "cfa", "acca", "pmp", "hrbp", "erp", "sap", "ipo", "gmp", "iso", "excel",
}
PROTECTED_UNIVERSITY_WHITELIST = {
    "清华大学", "北京大学", "浙江大学", "上海交通大学", "复旦大学", "南京大学",
    "中国科学技术大学", "华中科技大学", "武汉大学", "中山大学", "哈尔滨工业大学",
    "西安交通大学", "北京航空航天大学", "同济大学", "南开大学", "天津大学",
    "东南大学", "华南理工大学", "四川大学", "山东大学", "厦门大学", "中南大学",
    "吉林大学", "大连理工大学", "西北工业大学", "电子科技大学", "桂林学院",
    "桂林电子科技大学", "广西大学", "广西师范大学",
    # 综合、财经、政法、传媒、外语与师范院校
    "中国人民大学", "北京师范大学", "中央财经大学", "上海财经大学", "对外经济贸易大学",
    "中南财经政法大学", "西南财经大学", "中国政法大学", "华东政法大学", "中国传媒大学",
    "北京外国语大学", "上海外国语大学", "暨南大学", "深圳大学", "苏州大学", "南京邮电大学",
}
PROTECTED_TECH_DOC_DOMAINS = {
    "fastapi.tiangolo.com",
    "tiangolo.com",
    "react.dev",
    "vuejs.org",
    "docs.python.org",
    "python.org",
    "postgresql.org",
    "redis.io",
    "docker.com",
    "kubernetes.io",
    "langchain.com",
    "pydantic.dev",
    "typescriptlang.org",
    "nodejs.org",
    "spring.io",
    "developer.mozilla.org",
}

_LITERAL_PLACEHOLDER_RE = re.compile(
    r"<(PERSON|PHONE|EMAIL|ID_CARD|WECHAT|QQ|URL|GENDER|AGE|MARITAL)(_\d+)?>"
)
_ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d(?:[-\s]?\d{4}){2}(?!\d)")
_URL_RE = re.compile(r"https?://[^\s,，。；;、)）>\]\"']+")
_WECHAT_LABEL_RE = re.compile(
    r"(?:微信(?:号)?|WeChat|wx)\s*[:：]\s*([A-Za-z][-_A-Za-z0-9]{5,19})",
    re.IGNORECASE,
)
_QQ_LABEL_RE = re.compile(
    r"(?:(?:备用)?QQ(?:号)?|qq)\s*[:：]\s*([1-9]\d{4,10})(?!\d|@)"
)
_PRIMARY_NAME_LABEL_RE = re.compile(
    r"(?:姓\s*名|候选人姓名|候选人|求职者)\s*[:：]\s*([\u4e00-\u9fa5]{2,4})(?![\u4e00-\u9fa5])"
)
_SECONDARY_NAME_LABEL_RE = re.compile(
    r"(?:毕业设计指导教师|指导教师|指导老师|导师|推荐人|汇报对象|证明人|紧急联系人)\s*[:：]\s*([\u4e00-\u9fa5]{2,4})(?![\u4e00-\u9fa5])"
)
_UNIVERSITY_SPAN_RE = re.compile(r"[\u4e00-\u9fa5]{2,14}(?:大学|学院)")
_STANDALONE_CN_NAME_RE = re.compile(r"^([\u4e00-\u9fa5]{2,4})$")
_HEADER_PIPE_CN_NAME_RE = re.compile(
    r"^([\u4e00-\u9fa5]{2,4})\s*[-–—|｜/·•]\s*(?:男|女|求职|岗位|电话|手机|邮箱|出生|年龄|Tel|Wechat|Email|产品|开发|工程|架构|算法|前端|后端|全栈|设计|运营|销售|测试|运维|实习|应届|(?:\+?86[-\s]?)?1[3-9]\d|<PHONE|<EMAIL)",
    re.IGNORECASE,
)
_FILENAME_CN_TOKEN_RE = re.compile(r"[\u4e00-\u9fa5]{2,4}")
_NON_NAME_CN_STOPWORDS = frozenset({
    "个人简历", "中文简历", "英文简历", "求职简历", "简历", "个人简介", "基本信息",
    "个人资料", "个人信息", "联系方式", "求职意向", "意向岗位", "教育背景", "教育经历",
    "工作经历", "工作经验", "项目经历", "项目经验", "专业技能", "技能特长", "个人优势",
    "个人总结", "自我评价", "自我介绍", "获奖经历", "荣誉奖项", "证书荣誉", "在校经历",
    "实习经历", "校园经历", "作品集", "附件简历", "最新简历", "应聘简历", "政治面貌",
    "出生年月", "毕业院校", "毕业时间", "主修课程", "核心课程", "语言能力", "资格证书",
    "高级开发", "后端开发", "前端开发", "全栈开发", "软件工程", "产品经理", "算法工程",
    "测试开发", "运维工程", "架构师", "工程师", "本科", "硕士", "博士", "大专",
    "应届生", "社招", "校招", "全职", "实习", "共青团员", "中共党员", "群众", "汉族",
    "北京", "上海", "广州", "深圳", "杭州", "成都", "南京", "武汉", "西安", "苏州",
    "重庆", "天津", "长沙", "郑州", "青岛", "厦门", "福州", "南宁", "桂林", "合肥",
})


def _is_plausible_cn_person_name(token: str) -> bool:
    t = (token or "").strip()
    if not (2 <= len(t) <= 4):
        return False
    if not _STANDALONE_CN_NAME_RE.match(t):
        return False
    if t in _NON_NAME_CN_STOPWORDS or t in PROTECTED_UNIVERSITY_WHITELIST:
        return False
    if any(suf in t for suf in ("大学", "学院", "公司", "集团", "科技", "网络", "有限", "研发", "工程", "开发", "经理", "总监", "简历", "专业", "经验", "信息", "优势", "经历", "背景", "总结", "技能")):
        return False
    return True


def infer_candidate_name_hint(raw_text: str, original_filename: str | None = None) -> str | None:
    """保守推断中文简历候选人真实姓名（支持「姓\\n名：」、文件名交叉命中、跳过平台水印后的独立姓名行与「姓名 | 手机 / 姓名-岗位」首部行）。"""
    head_text = (raw_text or "")[:1000]

    # 1. 优先匹配显式标签（含 PDF 断行导致的「姓\\n名：\\nXXX」）
    m_label = _PRIMARY_NAME_LABEL_RE.search(head_text)
    if m_label and _is_plausible_cn_person_name(m_label.group(1)):
        return m_label.group(1)

    # 2. 文件名与正文前部交叉命中（兼容 PDF 姓名中插入空格如「高 瑞 杰」）
    if original_filename:
        stem = original_filename.rsplit(".", 1)[0]
        compact_head = re.sub(r"\s+", "", head_text)
        for token in _FILENAME_CN_TOKEN_RE.findall(stem):
            if _is_plausible_cn_person_name(token) and (token in head_text or token in compact_head):
                return token

    # 3. 扫描前 15 个非空行（跳过 Boss 直聘等平台散列水印行）
    non_empty_lines = [ln.strip() for ln in head_text.splitlines() if ln.strip()][:15]
    for ln in non_empty_lines:
        if ln.endswith("~~") or len(ln) > 120:
            continue
        m_plain = _STANDALONE_CN_NAME_RE.match(ln)
        if m_plain and _is_plausible_cn_person_name(m_plain.group(1)):
            return m_plain.group(1)
        m_pipe = _HEADER_PIPE_CN_NAME_RE.match(ln)
        if m_pipe and _is_plausible_cn_person_name(m_pipe.group(1)):
            return m_pipe.group(1)
    return None


def extract_first_phone(text: str) -> str | None:
    """从文本前部提取首个中国大陆手机号（兼容 191-4438-1495 等带分隔符写法，排除 18 位身份证号）。"""
    m = _PHONE_RE.search((text or "")[:1200])
    return m.group(0).strip() if m else None

_GENDER_RE = re.compile(r"(?<![\u4e00-\u9fa5])(男|女)(?![\u4e00-\u9fa5])")
_AGE_RE = re.compile(r"(?<!\d)[1-6]\d\s*岁")
_MARITAL_RE = re.compile(r"(?:已婚已育|已婚未育|未婚未育|已婚|未婚|离异)")


@dataclass(frozen=True)
class VaultEntry:
    entity_type: str
    placeholder: str
    nonce: bytes
    ciphertext: bytes
    is_primary_contact: bool


@dataclass
class DesensitizeResult:
    sanitized_text: str
    vault_entries: list[VaultEntry] = field(default_factory=list)
    masked_display_profile: dict[str, str] = field(default_factory=dict)
    risk_redline_hits: list[str] = field(default_factory=list)
    masked_tokens_count: int = 0


@dataclass(frozen=True)
class _CandidateSpan:
    start: int
    end: int
    priority: int
    entity_type: str
    raw_value: str
    is_primary_contact: bool


def _is_protected_tech_url(url_text: str) -> bool:
    try:
        host = (urlparse(url_text).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    return any(
        host == domain or host.endswith("." + domain)
        for domain in PROTECTED_TECH_DOC_DOMAINS
    )


def _collect_protected_education_intervals(text: str) -> list[tuple[int, int]]:
    intervals: list[tuple[int, int]] = []
    for uni in PROTECTED_UNIVERSITY_WHITELIST:
        start = 0
        while True:
            idx = text.find(uni, start)
            if idx == -1:
                break
            intervals.append((idx, idx + len(uni)))
            start = idx + len(uni)
    for m in _UNIVERSITY_SPAN_RE.finditer(text):
        intervals.append((m.start(), m.end()))
    return intervals


def _overlaps_any(start: int, end: int, intervals: list[tuple[int, int]]) -> bool:
    return any(not (end <= s or start >= e) for s, e in intervals)


def mask_real_name(name: str) -> str:
    clean = name.strip()
    if not clean:
        return "匿名候选人"
    if len(clean) == 1:
        return "*"
    return clean[0] + "*" * (len(clean) - 1)


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) >= 11:
        core = digits[-11:]
        return f"{core[:3]}****{core[-4:]}"
    if len(digits) >= 7:
        return f"{digits[:3]}****{digits[-2:]}"
    return ""


def mask_email(email: str) -> str:
    if "@" not in email:
        return ""
    local, domain = email.split("@", 1)
    prefix = local[0] if local else "*"
    return f"{prefix}***@{domain}"


def desensitize_resume_text(
    raw_text: str,
    custom_mask_words: list[str] | None = None,
    redline_words: list[str] | None = None,
    candidate_name_hint: str | None = None,
) -> DesensitizeResult:
    """
    6+1 双链路 PII 脱敏与 AES-GCM 身份金库构建：
    1. 转义原文自带的字面量 <PERSON_1> 等标签为全角 ＜...＞；
    2. 保护高校/学历/专业与技术官方文档 URL；
    3. 识别 ID_CARD / EMAIL / PHONE / URL / WECHAT / QQ / PERSON 并按 (-priority, -length, start) 消解重叠；
    4. 清洗性别/年龄/婚育显式偏见词；
    5. 双轨扫描：先记录风控预警红线词（保留原文），再将自定义屏蔽词替换为 [已屏蔽]。
    """
    custom_mask_words = custom_mask_words or []
    redline_words = redline_words or []

    # Step 1: 转义原文中的字面量占位符
    escaped_text = _LITERAL_PLACEHOLDER_RE.sub(
        lambda m: f"＜{m.group(1)}{m.group(2) or ''}＞",
        raw_text,
    )

    protected_edu_spans = _collect_protected_education_intervals(escaped_text)
    spans: list[_CandidateSpan] = []

    # Step 2: 收集 6 类确定性标识跨度
    for m in _ID_CARD_RE.finditer(escaped_text):
        spans.append(
            _CandidateSpan(m.start(), m.end(), 100, "ID_CARD", m.group(0), True)
        )

    for m in _EMAIL_RE.finditer(escaped_text):
        spans.append(
            _CandidateSpan(m.start(), m.end(), 95, "EMAIL", m.group(0), True)
        )

    for m in _PHONE_RE.finditer(escaped_text):
        spans.append(
            _CandidateSpan(m.start(), m.end(), 90, "PHONE", m.group(0), True)
        )

    for m in _URL_RE.finditer(escaped_text):
        url_val = m.group(0).rstrip(".,;，。；、")
        url_end = m.start() + len(url_val)
        if not _is_protected_tech_url(url_val):
            spans.append(
                _CandidateSpan(m.start(), url_end, 85, "URL", url_val, True)
            )

    for m in _WECHAT_LABEL_RE.finditer(escaped_text):
        spans.append(
            _CandidateSpan(m.start(1), m.end(1), 80, "WECHAT", m.group(1), True)
        )

    for m in _QQ_LABEL_RE.finditer(escaped_text):
        spans.append(
            _CandidateSpan(m.start(1), m.end(1), 75, "QQ", m.group(1), True)
        )

    # Step 3: 识别主身份人名 (is_primary_contact=True) 与次级导师/联系人姓名 (is_primary_contact=False)
    primary_name: str | None = (
        candidate_name_hint.strip() if candidate_name_hint and candidate_name_hint.strip() else None
    )
    if not primary_name:
        m_primary = _PRIMARY_NAME_LABEL_RE.search(escaped_text)
        if m_primary:
            candidate_val = m_primary.group(1)
            if candidate_val not in PROTECTED_UNIVERSITY_WHITELIST:
                primary_name = candidate_val
    if not primary_name:
        inferred = infer_candidate_name_hint(escaped_text)
        if inferred and inferred not in PROTECTED_UNIVERSITY_WHITELIST:
            primary_name = inferred

    if primary_name:
        start_pos = 0
        while True:
            idx = escaped_text.find(primary_name, start_pos)
            if idx == -1:
                break
            end_pos = idx + len(primary_name)
            if not _overlaps_any(idx, end_pos, protected_edu_spans):
                spans.append(
                    _CandidateSpan(idx, end_pos, 72, "PERSON", primary_name, True)
                )
            start_pos = end_pos

    for m in _SECONDARY_NAME_LABEL_RE.finditer(escaped_text):
        sec_name = m.group(1)
        if sec_name == primary_name:
            continue
        if not _overlaps_any(m.start(1), m.end(1), protected_edu_spans):
            spans.append(
                _CandidateSpan(m.start(1), m.end(1), 70, "PERSON", sec_name, False)
            )

    # Step 4: 按 (-priority, -(end - start), start) 消解跨度重叠
    sorted_candidates = sorted(
        spans,
        key=lambda s: (-s.priority, -(s.end - s.start), s.start),
    )
    accepted_spans: list[_CandidateSpan] = []
    occupied_intervals: list[tuple[int, int]] = []
    for cand in sorted_candidates:
        if not _overlaps_any(cand.start, cand.end, occupied_intervals):
            accepted_spans.append(cand)
            occupied_intervals.append((cand.start, cand.end))

    accepted_spans.sort(key=lambda s: s.start)

    # Step 5: 分配占位符并加密写入 VaultEntry
    type_counters: dict[str, int] = {}
    value_to_placeholder: dict[tuple[str, str, bool], str] = {}
    vault_entries: list[VaultEntry] = []

    primary_phone_raw = ""
    primary_email_raw = ""

    out_chunks: list[str] = []
    cursor = 0
    pii_replacement_count = 0

    for sp in accepted_spans:
        out_chunks.append(escaped_text[cursor:sp.start])
        key = (sp.entity_type, sp.raw_value, sp.is_primary_contact)
        if key not in value_to_placeholder:
            next_idx = type_counters.get(sp.entity_type, 0) + 1
            type_counters[sp.entity_type] = next_idx
            placeholder = f"<{sp.entity_type}_{next_idx}>"
            value_to_placeholder[key] = placeholder

            nonce, ciphertext = encrypt_pii(sp.raw_value)
            vault_entries.append(
                VaultEntry(
                    entity_type=sp.entity_type,
                    placeholder=placeholder,
                    nonce=nonce,
                    ciphertext=ciphertext,
                    is_primary_contact=sp.is_primary_contact,
                )
            )
            if sp.entity_type == "PHONE" and sp.is_primary_contact and not primary_phone_raw:
                primary_phone_raw = sp.raw_value
            elif sp.entity_type == "EMAIL" and sp.is_primary_contact and not primary_email_raw:
                primary_email_raw = sp.raw_value

        out_chunks.append(value_to_placeholder[key])
        pii_replacement_count += 1
        cursor = sp.end

    out_chunks.append(escaped_text[cursor:])
    sanitized = "".join(out_chunks)

    # Step 6: 清洗显式人口学偏见字段（性别/年龄/婚育）
    sanitized, n_gender = _GENDER_RE.subn("<GENDER>", sanitized)
    sanitized, n_age = _AGE_RE.subn("<AGE>", sanitized)
    sanitized, n_marital = _MARITAL_RE.subn("<MARITAL>", sanitized)
    pii_replacement_count += n_gender + n_age + n_marital

    # Step 7: 双轨词库扫描（先扫风控预警红线词保留原文，再替换自定义屏蔽词为 [已屏蔽]）
    risk_redline_hits: list[str] = []
    for word in redline_words:
        w = word.strip()
        if w and w in sanitized and w not in risk_redline_hits:
            risk_redline_hits.append(w)

    for word in sorted(
        {w.strip() for w in custom_mask_words if w and w.strip()},
        key=len,
        reverse=True,
    ):
        if word in sanitized:
            occurrences = sanitized.count(word)
            sanitized = sanitized.replace(word, "[已屏蔽]")
            pii_replacement_count += occurrences

    masked_display_profile = {
        "real_name_masked": mask_real_name(primary_name or ""),
        "phone_masked": mask_phone(primary_phone_raw),
        "email_masked": mask_email(primary_email_raw),
    }

    return DesensitizeResult(
        sanitized_text=sanitized,
        vault_entries=vault_entries,
        masked_display_profile=masked_display_profile,
        risk_redline_hits=risk_redline_hits,
        masked_tokens_count=pii_replacement_count,
    )
