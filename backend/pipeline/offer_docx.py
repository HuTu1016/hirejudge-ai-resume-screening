"""
电子 Offer 自动化模板渲染引擎：
基于项目已内置的 python-docx 自动套用标准企业录用通知书模板，生成正式 .docx 文件
与同步结构化 HTML 预览，彻底告别手工修改 Word 模板导致的薪资/日期错漏风险。
"""

from datetime import date
import html
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor


def render_offer_documents(
    *,
    output_path: Path,
    offer_number: str,
    company_name: str,
    candidate_display_name: str,
    job_title: str,
    department: str,
    job_level: str,
    base_salary_monthly: int,
    bonus_months: float,
    annual_package_estimate: int,
    probation_months: int,
    probation_salary_ratio: int,
    expected_onboard_date: str,
    work_location: str,
    remarks: str,
    is_final_approved: bool,
    approval_summary: list[dict[str, Any]],
) -> str:
    """
    自动生成电子 Offer Word 文件 (.docx) 并返回同步的 HTML 预览片段。
    - 审批中状态自动标注「审批草案（待终审签发）」水印提示；
    - 审批全部通过后自动更新为正式签发版（可填入解密后的真实姓名）并加盖电子签发日期。
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    today_str = date.today().isoformat()
    status_label = "正式录用通知书（已审批签发）" if is_final_approved else "录用通知书草案（审批流转中）"
    probation_salary = int(round(base_salary_monthly * probation_salary_ratio / 100.0))

    doc = Document()
    style_normal = doc.styles["Normal"]
    style_normal.font.name = "Microsoft YaHei"
    style_normal.font.size = Pt(10.5)

    # 1. 抬头标题
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_p.add_run(f"{company_name}\n正式录用通知书（OFFER LETTER）")
    title_run.bold = True
    title_run.font.size = Pt(16)
    title_run.font.color.rgb = RGBColor(15, 23, 42)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_run = sub_p.add_run(f"Offer 编号：{offer_number}  |  签发状态：{status_label}  |  日期：{today_str}")
    sub_run.font.size = Pt(9.5)
    sub_run.font.color.rgb = RGBColor(100, 116, 139)

    # 2. 致候选人开篇
    greet = doc.add_paragraph()
    greet.add_run(f"尊敬的 {candidate_display_name}：").bold = True
    doc.add_paragraph(
        f"感谢您参加 {company_name} 的招聘面试评估。我们非常高兴地通知您，您已顺利通过全部评估环节，"
        f"现诚挚邀请您加入我司「{department or '核心业务部门'}」担任「{job_title}」一职。核心录用与薪酬条款如下："
    )

    # 3. 核心定薪与入职信息表
    rows_data = [
        ("录用岗位", job_title, "所属部门", department or "核心业务部"),
        ("职级序列", job_level, "工作地点", work_location),
        ("基本月薪（税前）", f"RMB ¥{base_salary_monthly:,} / 月", "目标年终奖", f"{bonus_months:.1f} 个月薪资（按绩效核定）"),
        ("预估税前年总包", f"RMB ¥{annual_package_estimate:,} / 年", "期望入职日期", expected_onboard_date),
        ("试用期期限", f"{probation_months} 个月", "试用期薪资", f"转正薪资的 {probation_salary_ratio}%（¥{probation_salary:,}/月）"),
    ]
    table = doc.add_table(rows=len(rows_data), cols=4)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    for r_idx, (k1, v1, k2, v2) in enumerate(rows_data):
        cells = table.rows[r_idx].cells
        cells[0].text = k1
        cells[1].text = v1
        cells[2].text = k2
        cells[3].text = v2
        for c_i in (0, 2):
            for p in cells[c_i].paragraphs:
                for run in p.runs:
                    run.bold = True

    # 4. 补充说明与报到须知
    if remarks.strip():
        doc.add_paragraph("")
        rem_p = doc.add_paragraph()
        rem_p.add_run("补充薪酬与特别约定：").bold = True
        rem_p.add_run(remarks.strip())

    doc.add_paragraph("")
    notice_title = doc.add_paragraph()
    notice_title.add_run("报到须知与有效期说明：").bold = True
    for line in (
        "1. 本录用通知书自签发之日起 3 个工作日内有效，请通过邮件回复确认是否接受录用；",
        "2. 报到当日请携带身份证原件、最高学历学位证书原件及上一家单位离职证明；",
        "3. 具体劳动合同、保密协议及员工手册条款将于正式入职报到当日统一签署。",
    ):
        doc.add_paragraph(line)

    # 5. 内部审批留痕摘要
    if approval_summary:
        doc.add_paragraph("")
        ap_title = doc.add_paragraph()
        ap_title.add_run("内部审批签核记录：").bold = True
        for step in approval_summary:
            st_map = {"approved": "已同意", "rejected": "已驳回", "pending": "待审批", "waiting": "等待前序审批"}
            st_cn = st_map.get(str(step.get("status")), str(step.get("status")))
            doc.add_paragraph(
                f"第 {step.get('stepOrder')} 级 · {step.get('approverRole')}（{step.get('approverName')}）：{st_cn}"
                + (f" — {step.get('comment')}" if step.get("comment") else "")
            )

    doc.add_paragraph("")
    sign_p = doc.add_paragraph()
    sign_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    sign_p.add_run(f"{company_name} 人力资源部\n签发日期：{today_str}")

    doc.save(str(output_path))

    # 6. 同步生成 HTML 在线预览文档
    html_rows = "".join(
        f"<tr>"
        f"<td style='padding:8px 12px;background:#f8fafc;color:#475569;font-weight:600;border:1px solid #e2e8f0;'>{html.escape(k1)}</td>"
        f"<td style='padding:8px 12px;border:1px solid #e2e8f0;'>{html.escape(v1)}</td>"
        f"<td style='padding:8px 12px;background:#f8fafc;color:#475569;font-weight:600;border:1px solid #e2e8f0;'>{html.escape(k2)}</td>"
        f"<td style='padding:8px 12px;border:1px solid #e2e8f0;'>{html.escape(v2)}</td>"
        f"</tr>"
        for k1, v1, k2, v2 in rows_data
    )
    badge_bg = "#059669" if is_final_approved else "#d97706"
    remarks_html = (
        f"<p style='margin-top:12px;padding:10px 12px;background:#f8fafc;border-left:3px solid #2563eb;'>"
        f"<strong>补充约定：</strong>{html.escape(remarks.strip())}</p>"
        if remarks.strip()
        else ""
    )
    return (
        "<div style='font-family:Microsoft YaHei,PingFang SC,sans-serif;color:#0f172a;line-height:1.7;'>"
        "<div style='display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #0f172a;padding-bottom:12px;margin-bottom:16px;'>"
        f"<div><div style='font-size:18px;font-weight:700;'>{html.escape(company_name)} · 电子录用通知书</div>"
        f"<div style='font-size:12px;color:#64748b;margin-top:2px;'>编号：{html.escape(offer_number)} · 日期：{today_str}</div></div>"
        f"<span style='padding:4px 10px;border-radius:999px;font-size:12px;color:#fff;background:{badge_bg};'>{html.escape(status_label)}</span>"
        "</div>"
        f"<p>尊敬的 <strong>{html.escape(candidate_display_name)}</strong>：</p>"
        f"<p>恭喜您通过全部面试评估，诚挚邀请您加入我司 <strong>{html.escape(department or '核心业务部')}</strong> 担任 <strong>{html.escape(job_title)}</strong>。核心定薪与入职条款如下：</p>"
        f"<table style='width:100%;border-collapse:collapse;font-size:13px;margin:12px 0;'>{html_rows}</table>"
        f"{remarks_html}"
        "<div style='margin-top:14px;font-size:12px;color:#475569;'>"
        "<strong>报到须知：</strong>本录用通知书自签发起 3 个工作日内有效；报到请携带身份证、学历学位证与离职证明原件。"
        "</div></div>"
    )
