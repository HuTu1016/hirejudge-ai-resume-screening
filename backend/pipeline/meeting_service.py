"""
腾讯会议个人版邀请解析器与 RFC 5545 (.ics) 会议日历附件生成器。
遵循 KISS/YAGNI 原则：针对个人版无企业 OpenAPI 凭据的场景，支持 HR 一键粘贴
腾讯会议个人版整段邀请文案自动提取会议号/链接/密码，并自动生成跨平台 .ics 会议日程附件。
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from uuid import uuid4

_URL_RE = re.compile(r"https?://(?:meeting\.tencent\.com|voovmeeting\.com)/[^\s<>\"'，。；]+", re.IGNORECASE)
_CODE_LABEL_RE = re.compile(
    r"(?:#?腾讯会议|会议号|Meeting\s*ID)\s*[：:\s]*(\d{3}[-\s]?\d{3}[-\s]?\d{3,4})",
    re.IGNORECASE,
)
_BARE_CODE_RE = re.compile(r"\b(\d{3}[-\s]\d{3}[-\s]\d{3,4})\b")
_PASSCODE_RE = re.compile(r"(?:会议密码|入会密码|密码|Passcode)\s*[：:\s]*([A-Za-z0-9]{4,12})", re.IGNORECASE)


@dataclass(frozen=True)
class ParsedMeetingInfo:
    """解析标准化后的腾讯会议个人版约面信息。"""

    provider: str
    meeting_code: str
    join_url: str
    passcode: str
    scheduled_at: str
    duration_minutes: int
    interviewer_name: str
    raw_invite_excerpt: str

    def to_dict(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "meetingCode": self.meeting_code,
            "joinUrl": self.join_url,
            "passcode": self.passcode,
            "scheduledAt": self.scheduled_at,
            "durationMinutes": self.duration_minutes,
            "interviewerName": self.interviewer_name,
        }


def _normalize_meeting_code(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 9:
        return f"{digits[0:3]}-{digits[3:6]}-{digits[6:9]}"
    if len(digits) == 10:
        return f"{digits[0:3]}-{digits[3:6]}-{digits[6:10]}"
    return (raw or "").strip()


def parse_tencent_meeting_invite(
    *,
    scheduled_at: str,
    duration_minutes: int = 45,
    interviewer_name: str = "面试官",
    raw_invite_text: str = "",
    meeting_link: str = "",
    meeting_code: str = "",
    meeting_password: str = "",
) -> ParsedMeetingInfo:
    """
    智能解析腾讯会议个人版邀请信息：
    - 优先读取显式传入的 meeting_link / meeting_code / meeting_password；
    - 缺失项自动从 HR 粘贴的腾讯会议个人版整段邀请文本中正则抽取；
    - 若仅提供会议号未提供链接，自动拼接标准腾讯会议唤起参考提示。
    """
    text = (raw_invite_text or "").strip()
    link = (meeting_link or "").strip()
    code = (meeting_code or "").strip()
    pwd = (meeting_password or "").strip()

    if not link and text:
        m_url = _URL_RE.search(text)
        if m_url:
            link = m_url.group(0).rstrip(").,;，。；")

    if not code and text:
        m_code = _CODE_LABEL_RE.search(text) or _BARE_CODE_RE.search(text)
        if m_code:
            code = m_code.group(1)

    if not pwd and text:
        m_pwd = _PASSCODE_RE.search(text)
        if m_pwd:
            pwd = m_pwd.group(1)

    norm_code = _normalize_meeting_code(code)
    return ParsedMeetingInfo(
        provider="tencent_meeting_personal",
        meeting_code=norm_code,
        join_url=link,
        passcode=pwd,
        scheduled_at=scheduled_at.strip(),
        duration_minutes=max(15, min(240, int(duration_minutes))),
        interviewer_name=(interviewer_name or "面试官").strip(),
        raw_invite_excerpt=text[:240],
    )


def _escape_ics_text(val: str) -> str:
    return (
        (val or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def build_interview_ics_bytes(
    *,
    summary: str,
    meeting: ParsedMeetingInfo,
    company_name: str,
    candidate_display_name: str,
) -> bytes:
    """
    生成标准 RFC 5545 (.ics) 会议日历附件（UTC+8 北京时间），
    候选人在 QQ 邮箱/手机邮件客户端点击即可一键加入系统日程并设置会前 15 分钟提醒。
    """
    tz_cn = timezone(timedelta(hours=8))
    parsed_dt: datetime | None = None
    cleaned = meeting.scheduled_at.replace("T", " ").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M"):
        try:
            parsed_dt = datetime.strptime(cleaned[:19], fmt).replace(tzinfo=tz_cn)
            break
        except ValueError:
            continue
    if parsed_dt is None:
        parsed_dt = datetime.now(tz_cn) + timedelta(days=1)

    start_utc = parsed_dt.astimezone(timezone.utc)
    end_utc = (parsed_dt + timedelta(minutes=meeting.duration_minutes)).astimezone(timezone.utc)
    now_utc = datetime.now(timezone.utc)

    desc_lines = [
        f"候选人：{candidate_display_name}",
        f"面试官：{meeting.interviewer_name}",
        f"会议平台：腾讯会议（个人版预约）",
    ]
    if meeting.meeting_code:
        desc_lines.append(f"腾讯会议号：{meeting.meeting_code}")
    if meeting.passcode:
        desc_lines.append(f"入会密码：{meeting.passcode}")
    if meeting.join_url:
        desc_lines.append(f"入会链接：{meeting.join_url}")
    desc_lines.append(f"邀请方：{company_name}")

    location = meeting.join_url or (f"腾讯会议 {meeting.meeting_code}" if meeting.meeting_code else "腾讯会议线上")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//HireJudge//Interview Schedule 2.0//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:REQUEST",
        "BEGIN:VEVENT",
        f"UID:{uuid4().hex}@hirejudge.local",
        f"DTSTAMP:{now_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{_escape_ics_text(summary)}",
        f"LOCATION:{_escape_ics_text(location)}",
        f"DESCRIPTION:{_escape_ics_text(chr(10).join(desc_lines))}",
        "BEGIN:VALARM",
        "TRIGGER:-PT15M",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_escape_ics_text('面试将于 15 分钟后开始，请提前测试网络与麦克风')}",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")
