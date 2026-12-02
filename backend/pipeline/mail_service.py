"""
QQ 邮箱 SMTP SSL 发信服务与结构化中文 HTML 招聘邮件模板渲染器。
安全红线：
1. 严禁向前端或日志打印明文候选人邮箱，对外统一经 mask_email 脱敏；
2. 内置真实 QQ SMTP SSL 与安全沙盒预演双模式（SMTP_DRY_RUN=true 或未配授权码时自动落库 simulated_sent 供预览，绝不误发）；
3. 所有外部输入文本在插入 HTML 前强制执行 html.escape 防止 XSS / 邮件 HTML 注入。
"""

import asyncio
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
import html
import logging
import smtplib
from typing import Literal

from core.config import get_settings
from pipeline.meeting_service import ParsedMeetingInfo

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MailAttachment:
    """邮件二进制附件封装。"""

    filename: str
    content: bytes
    maintype: str
    subtype: str


@dataclass(frozen=True)
class MailDeliveryResult:
    """单封邮件投递结果。"""

    delivery_mode: Literal["smtp_qq", "simulated"]
    status: Literal["sent", "simulated_sent", "failed"]
    recipient_masked: str
    error_message: str | None = None


def mask_email(email: str) -> str:
    """将明文邮箱脱敏为安全展示格式（如 123456@qq.com -> 12***6@qq.com）。"""
    cleaned = (email or "").strip()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    if len(local) <= 2:
        masked_local = f"{local[0]}***" if local else "***"
    else:
        masked_local = f"{local[:2]}***{local[-1]}"
    return f"{masked_local}@{domain}"


def _wrap_html_shell(title: str, badge: str, badge_color: str, body_blocks: str, company_name: str) -> str:
    safe_title = html.escape(title)
    safe_badge = html.escape(badge)
    safe_company = html.escape(company_name)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{safe_title}</title></head>
<body style="margin:0;padding:24px;background:#f4f6f9;font-family:'Microsoft YaHei','PingFang SC',sans-serif;color:#1f2937;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border-radius:12px;border:1px solid #e5e7eb;overflow:hidden;">
    <div style="padding:20px 28px;background:#0f172a;color:#ffffff;display:flex;align-items:center;justify-content:space-between;">
      <div>
        <div style="font-size:12px;letter-spacing:1px;opacity:0.75;">{safe_company}</div>
        <div style="font-size:18px;font-weight:600;margin-top:4px;">{safe_title}</div>
      </div>
      <span style="display:inline-block;padding:4px 10px;border-radius:999px;font-size:12px;background:{badge_color};color:#ffffff;">{safe_badge}</span>
    </div>
    <div style="padding:24px 28px;line-height:1.75;font-size:14px;">
      {body_blocks}
    </div>
    <div style="padding:14px 28px;background:#f9fafb;border-top:1px solid #e5e7eb;font-size:12px;color:#6b7280;">
      此邮件由 {safe_company} 经智筛（HireJudge）招聘协作平台人工审核后发送，请勿泄露个人隐私信息。
    </div>
  </div>
</body>
</html>"""


def render_interview_invite_email(
    *,
    candidate_name: str,
    job_title: str,
    meeting: ParsedMeetingInfo,
    custom_note: str = "",
    company_name: str = "智筛 HireJudge 招聘团队",
) -> tuple[str, str, str]:
    """渲染初筛约面邀请邮件（返回 subject, body_html, body_text）。"""
    display_name = candidate_name if candidate_name and candidate_name != "-" else "候选人"
    subject = f"【面试邀请】{job_title} — {company_name}（腾讯会议）"

    rows = [
        f"<tr><td style='padding:6px 12px;color:#6b7280;width:110px;'>应聘岗位</td><td style='padding:6px 12px;font-weight:600;'>{html.escape(job_title)}</td></tr>",
        f"<tr><td style='padding:6px 12px;color:#6b7280;'>面试时间</td><td style='padding:6px 12px;font-weight:600;color:#2563eb;'>{html.escape(meeting.scheduled_at)}（约 {meeting.duration_minutes} 分钟）</td></tr>",
        f"<tr><td style='padding:6px 12px;color:#6b7280;'>面试官</td><td style='padding:6px 12px;'>{html.escape(meeting.interviewer_name)}</td></tr>",
        "<tr><td style='padding:6px 12px;color:#6b7280;'>会议平台</td><td style='padding:6px 12px;'>腾讯会议（线上视频面试）</td></tr>",
    ]
    if meeting.meeting_code:
        rows.append(
            f"<tr><td style='padding:6px 12px;color:#6b7280;'>腾讯会议号</td><td style='padding:6px 12px;font-family:monospace;font-size:15px;font-weight:700;'>{html.escape(meeting.meeting_code)}</td></tr>"
        )
    if meeting.passcode:
        rows.append(
            f"<tr><td style='padding:6px 12px;color:#6b7280;'>入会密码</td><td style='padding:6px 12px;font-family:monospace;font-weight:600;'>{html.escape(meeting.passcode)}</td></tr>"
        )
    if meeting.join_url:
        safe_url = html.escape(meeting.join_url)
        rows.append(
            f"<tr><td style='padding:6px 12px;color:#6b7280;'>入会链接</td><td style='padding:6px 12px;'><a href='{safe_url}' style='color:#2563eb;'>{safe_url}</a></td></tr>"
        )

    note_block = (
        f"<p style='margin-top:14px;padding:10px 14px;background:#eff6ff;border-left:3px solid #2563eb;border-radius:4px;'>"
        f"<strong>补充说明：</strong>{html.escape(custom_note.strip())}</p>"
        if custom_note.strip()
        else ""
    )

    blocks = (
        f"<p>您好，<strong>{html.escape(display_name)}</strong>：</p>"
        f"<p>感谢您应聘 <strong>{html.escape(job_title)}</strong> 岗位。您的履历与岗位需求高度契合，现诚挚邀请您参加线上视频面试，具体安排如下：</p>"
        f"<table style='width:100%;border-collapse:collapse;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;'>{''.join(rows)}</table>"
        f"{note_block}"
        "<p style='margin-top:16px;'>邮件已附带 <code>.ics</code> 日历邀请文件，建议提前 5 分钟进入腾讯会议并检查麦克风与网络。如需调整时间，请直接回复本邮件联系招聘团队。</p>"
    )
    body_html = _wrap_html_shell(subject, "面试邀请", "#2563eb", blocks, company_name)
    body_text = (
        f"您好，{display_name}：\n"
        f"诚挚邀请您参加「{job_title}」岗位的腾讯会议线上视频面试。\n"
        f"面试时间：{meeting.scheduled_at}（约 {meeting.duration_minutes} 分钟）\n"
        f"面试官：{meeting.interviewer_name}\n"
        f"腾讯会议号：{meeting.meeting_code or '见入会链接'}\n"
        f"入会链接：{meeting.join_url or '待补充'}\n"
        f"入会密码：{meeting.passcode or '无'}\n"
        + (f"补充说明：{custom_note.strip()}\n" if custom_note.strip() else "")
    )
    return subject, body_html, body_text


def render_rejection_email(
    *,
    candidate_name: str,
    job_title: str,
    stage: Literal["screening", "interview"],
    summary_note: str = "",
    keep_in_talent_pool: bool = True,
    company_name: str = "智筛 HireJudge 招聘团队",
) -> tuple[str, str, str]:
    """渲染初筛或面试婉拒摘要邮件。"""
    display_name = candidate_name if candidate_name and candidate_name != "-" else "候选人"
    stage_text = "简历初筛" if stage == "screening" else "面试评估"
    subject = f"【应聘进展通知】{job_title} — {company_name}"

    reason_html = (
        f"<div style='margin:14px 0;padding:12px 16px;background:#f8fafc;border-left:3px solid #64748b;border-radius:4px;'>"
        f"<strong>评估反馈摘要：</strong>{html.escape(summary_note.strip())}</div>"
        if summary_note.strip()
        else ""
    )
    pool_html = (
        "<p>经您授权，您的优秀履历已安全沉淀至我司<strong>企业人才库</strong>。后续若有更契合您背景与期望的新增岗位，我们将优先与您取得联系。</p>"
        if keep_in_talent_pool
        else ""
    )
    blocks = (
        f"<p>尊敬的 <strong>{html.escape(display_name)}</strong>：</p>"
        f"<p>非常感谢您对 <strong>{html.escape(company_name)}</strong> 及「{html.escape(job_title)}」岗位的关注与投入。经过招聘团队与业务负责人严谨的{stage_text}综合评议，非常遗憾地通知您，本次岗位暂时未能与您的经历达成最终匹配。</p>"
        f"{reason_html}"
        f"{pool_html}"
        "<p>再次感谢您的宝贵时间，祝您求职顺利、前程似锦！</p>"
    )
    body_html = _wrap_html_shell(subject, "婉拒通知", "#64748b", blocks, company_name)
    body_text = (
        f"尊敬的 {display_name}：\n"
        f"感谢您应聘「{job_title}」岗位。经{stage_text}综合评估，很遗憾本次暂时未能继续推进。\n"
        + (f"评估反馈摘要：{summary_note.strip()}\n" if summary_note.strip() else "")
        + ("您的履历已沉淀至我司企业人才库，后续有匹配岗位将优先联系。\n" if keep_in_talent_pool else "")
        + "祝您求职顺利！"
    )
    return subject, body_html, body_text


def render_interview_pass_email(
    *,
    candidate_name: str,
    job_title: str,
    feedback_note: str = "",
    company_name: str = "智筛 HireJudge 招聘团队",
) -> tuple[str, str, str]:
    """渲染面试通过结果通知邮件。"""
    display_name = candidate_name if candidate_name and candidate_name != "-" else "候选人"
    subject = f"【面试通过通知】恭喜通过「{job_title}」面试 — {company_name}"
    extra = (
        f"<div style='margin:14px 0;padding:12px 16px;background:#ecfdf5;border-left:3px solid #10b981;border-radius:4px;'>"
        f"<strong>面试官评语与后续安排：</strong>{html.escape(feedback_note.strip())}</div>"
        if feedback_note.strip()
        else ""
    )
    blocks = (
        f"<p>亲爱的 <strong>{html.escape(display_name)}</strong>：</p>"
        f"<p>恭喜您顺利通过 <strong>{html.escape(job_title)}</strong> 岗位的面试评估！您的专业深度与项目经验给面试团队留下了深刻印象。</p>"
        f"{extra}"
        "<p>接下来 HR 将尽快推进定薪与内部录用审批流程，审批完成后会第一时间向您发送正式电子 Offer 录用通知书。请保持手机与邮箱畅通！</p>"
    )
    body_html = _wrap_html_shell(subject, "面试通过", "#10b981", blocks, company_name)
    body_text = (
        f"亲爱的 {display_name}：\n"
        f"恭喜您顺利通过「{job_title}」岗位的面试评估！\n"
        + (f"面试官评语与后续安排：{feedback_note.strip()}\n" if feedback_note.strip() else "")
        + "HR 将尽快完成定薪与内部审批后向您发送正式电子 Offer。"
    )
    return subject, body_html, body_text


def render_approval_remind_email(
    *,
    approver_name: str,
    offer_number: str,
    candidate_code: str,
    job_title: str,
    job_level: str,
    base_salary_monthly: int,
    annual_package_estimate: int,
    remind_count: int,
    company_name: str = "智筛 HireJudge 招聘团队",
) -> tuple[str, str, str]:
    """渲染内部 Offer 审批一键催办提醒邮件。"""
    subject = f"【Offer审批催办 #{remind_count}】{offer_number} · {job_title}（{candidate_code}）待您审批"
    blocks = (
        f"<p>您好，<strong>{html.escape(approver_name)}</strong>：</p>"
        f"<p>候选人 <strong>{html.escape(candidate_code)}</strong> 的录用定薪 Offer（编号 <code>{html.escape(offer_number)}</code>）当前停留在您的审批节点，请尽快登录智筛（HireJudge）工作台「Offer 审批中心」完成审批（第 {remind_count} 次催办）：</p>"
        "<table style='width:100%;border-collapse:collapse;background:#fffbeb;border:1px solid #fde68a;border-radius:8px;'>"
        f"<tr><td style='padding:6px 12px;color:#92400e;width:120px;'>录用岗位 / 职级</td><td style='padding:6px 12px;font-weight:600;'>{html.escape(job_title)}（{html.escape(job_level)}）</td></tr>"
        f"<tr><td style='padding:6px 12px;color:#92400e;'>定薪月薪 / 年包</td><td style='padding:6px 12px;font-weight:600;'>¥{base_salary_monthly:,}/月 · 预估年包 ¥{annual_package_estimate:,}</td></tr>"
        "</table>"
        "<p style='margin-top:14px;'>及时完成审批有助于避免优质候选人流失，感谢配合！</p>"
    )
    body_html = _wrap_html_shell(subject, "审批催办", "#d97706", blocks, company_name)
    body_text = (
        f"您好 {approver_name}：Offer {offer_number}（{job_title} / {job_level}，月薪 ¥{base_salary_monthly:,}，预估年包 ¥{annual_package_estimate:,}）"
        f"当前等待您审批（第 {remind_count} 次催办），请尽快登录智筛工作台处理。"
    )
    return subject, body_html, body_text


def render_offer_letter_email(
    *,
    candidate_name: str,
    offer_number: str,
    job_title: str,
    expected_onboard_date: str,
    work_location: str,
    company_name: str = "智筛 HireJudge 招聘团队",
) -> tuple[str, str, str]:
    """渲染正式电子 Offer 录用邮件（随附 .docx 正式录用通知书）。"""
    display_name = candidate_name if candidate_name and candidate_name != "-" else "候选人"
    subject = f"【正式录用通知 Offer】欢迎加入 {company_name} — {job_title}（{offer_number}）"
    blocks = (
        f"<p>亲爱的 <strong>{html.escape(display_name)}</strong>：</p>"
        f"<p>我们非常高兴地向您发出正式录用通知！诚挚欢迎您加入 <strong>{html.escape(company_name)}</strong>，担任 <strong>{html.escape(job_title)}</strong> 一职。</p>"
        "<table style='width:100%;border-collapse:collapse;background:#ecfdf5;border:1px solid #a7f3d0;border-radius:8px;'>"
        f"<tr><td style='padding:6px 12px;color:#065f46;width:120px;'>Offer 编号</td><td style='padding:6px 12px;font-family:monospace;font-weight:600;'>{html.escape(offer_number)}</td></tr>"
        f"<tr><td style='padding:6px 12px;color:#065f46;'>期望入职日期</td><td style='padding:6px 12px;font-weight:600;'>{html.escape(expected_onboard_date)}</td></tr>"
        f"<tr><td style='padding:6px 12px;color:#065f46;'>工作地点</td><td style='padding:6px 12px;'>{html.escape(work_location)}</td></tr>"
        "</table>"
        "<p style='margin-top:14px;'>详细的薪酬结构、试用期条款与入职须知请查收本邮件附件中的正式电子 Offer 文档（<code>.docx</code>）。请于 3 个工作日内回复邮件确认接受录用，期待与您携手同行！</p>"
    )
    body_html = _wrap_html_shell(subject, "正式 Offer", "#059669", blocks, company_name)
    body_text = (
        f"亲爱的 {display_name}：\n"
        f"诚挚欢迎加入 {company_name}，担任「{job_title}」（Offer 编号：{offer_number}）。\n"
        f"期望入职日期：{expected_onboard_date} | 工作地点：{work_location}\n"
        "完整薪酬条款与入职须知请见附件电子 Offer（.docx），请回复邮件确认接受录用。"
    )
    return subject, body_html, body_text


def _send_via_qq_smtp_sync(
    *,
    smtp_host: str,
    smtp_port: int,
    sender_email: str,
    auth_code: str,
    sender_name: str,
    to_email: str,
    subject: str,
    body_html: str,
    body_text: str,
    attachments: list[MailAttachment],
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((sender_name, sender_email))
    msg["To"] = to_email
    msg.set_content(body_text or subject)
    msg.add_alternative(body_html, subtype="html")
    for att in attachments:
        msg.add_attachment(
            att.content,
            maintype=att.maintype,
            subtype=att.subtype,
            filename=att.filename,
        )

    with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as server:
        server.login(sender_email, auth_code)
        server.send_message(msg)


async def send_mail_via_qq(
    *,
    to_email: str,
    subject: str,
    body_html: str,
    body_text: str = "",
    attachments: list[MailAttachment] | None = None,
) -> MailDeliveryResult:
    """
    通过 QQ 邮箱 SMTP SSL 异步发送邮件：
    - 当 `SMTP_DRY_RUN=false` 且已配置真实 `QQ_MAIL_USER` 与 `QQ_MAIL_AUTH_CODE` 时执行真实投递；
    - 否则自动进入安全沙盒预演模式，返回 `simulated_sent` 供发件记录箱可视化核验，避免误发垃圾邮件。
    """
    settings = get_settings()
    masked = mask_email(to_email)
    att_list = attachments or []

    if not to_email or "@" not in to_email:
        return MailDeliveryResult(
            delivery_mode="simulated",
            status="failed",
            recipient_masked=masked,
            error_message="候选人或审批人未提供有效电子邮箱地址",
        )

    if not settings.qq_mail_ready:
        logger.info("Mail simulated (dry-run/unconfigured QQ SMTP): to=%s subject=%s", masked, subject)
        return MailDeliveryResult(
            delivery_mode="simulated",
            status="simulated_sent",
            recipient_masked=masked,
        )

    try:
        await asyncio.to_thread(
            _send_via_qq_smtp_sync,
            smtp_host=settings.smtp_host,
            smtp_port=int(settings.smtp_port),
            sender_email=settings.qq_mail_user.strip(),
            auth_code=settings.qq_mail_auth_code.strip(),
            sender_name=settings.qq_mail_from_name.strip() or settings.company_name,
            to_email=to_email.strip(),
            subject=subject,
            body_html=body_html,
            body_text=body_text,
            attachments=att_list,
        )
        return MailDeliveryResult(
            delivery_mode="smtp_qq",
            status="sent",
            recipient_masked=masked,
        )
    except Exception as exc:
        logger.warning("QQ SMTP delivery failed to %s: %s", masked, exc)
        return MailDeliveryResult(
            delivery_mode="smtp_qq",
            status="failed",
            recipient_masked=masked,
            error_message=f"QQ 邮箱 SMTP 发送失败：{exc}",
        )
