from core.security import decrypt_pii
from pipeline.pii_vault import desensitize_resume_text


def test_preserve_school_major_degree_and_tech_urls():
    raw = (
        "姓名：李明  电话：13912345678  邮箱：liming@163.com\n"
        "教育背景：2019-2023 中山大学 计算机科学与技术 本科\n"
        "个人主页：https://github.com/liming-dev\n"
        "项目技术参考：https://fastapi.tiangolo.com 与 https://react.dev/learn"
    )
    res = desensitize_resume_text(raw, candidate_name_hint="李明")

    # 院校、专业、学历与官方文档必须 100% 明文保留
    assert "中山大学" in res.sanitized_text
    assert "计算机科学与技术" in res.sanitized_text
    assert "本科" in res.sanitized_text
    assert "https://fastapi.tiangolo.com" in res.sanitized_text
    assert "https://react.dev/learn" in res.sanitized_text

    # 个人身份 PII 必须被彻底替换为占位符
    assert "李明" not in res.sanitized_text
    assert "13912345678" not in res.sanitized_text
    assert "liming@163.com" not in res.sanitized_text
    assert "https://github.com/liming-dev" not in res.sanitized_text
    assert "<PERSON_1>" in res.sanitized_text
    assert "<PHONE_1>" in res.sanitized_text
    assert "<EMAIL_1>" in res.sanitized_text
    assert "<URL_1>" in res.sanitized_text


def test_qq_email_overlap_and_literal_placeholder_escape():
    raw = (
        "联系邮箱：87654321@qq.com，备用QQ：87654321，微信号：wx_liming_88\n"
        "项目说明：在提示词模板中使用了字面量 <PERSON_1> 与 <EMAIL_1> 作为测试样例。"
    )
    res = desensitize_resume_text(raw)

    # 原文自带的 <PERSON_1> 必须先被转义为全角括号，不能与系统生成的占位符混淆
    assert "＜PERSON_1＞" in res.sanitized_text
    assert "＜EMAIL_1＞" in res.sanitized_text

    # 87654321@qq.com 必须按长跨度优先整体识别为 <EMAIL_1>，绝不能变成 <QQ_1>@qq.com
    assert "<QQ_1>@qq.com" not in res.sanitized_text
    assert "<EMAIL_1>" in res.sanitized_text
    assert "<QQ_1>" in res.sanitized_text
    assert "<WECHAT_1>" in res.sanitized_text


def test_primary_contact_vs_secondary_person_and_id_card():
    raw = (
        "姓名：李明\n"
        "手机：13912345678\n"
        "身份证号：110101199501011234\n"
        "毕业设计指导教师：张伟\n"
    )
    res = desensitize_resume_text(raw, candidate_name_hint="李明")

    assert "110101199501011234" not in res.sanitized_text
    assert "<ID_CARD_1>" in res.sanitized_text
    assert res.masked_display_profile["real_name_masked"] == "李*"
    assert res.masked_display_profile["phone_masked"] == "139****5678"

    # 主身份与正文导师必须在金库中通过 is_primary_contact 严格区分
    person_entries = [e for e in res.vault_entries if e.entity_type == "PERSON"]
    primary_names = [
        decrypt_pii(e.nonce, e.ciphertext) for e in person_entries if e.is_primary_contact
    ]
    secondary_names = [
        decrypt_pii(e.nonce, e.ciphertext) for e in person_entries if not e.is_primary_contact
    ]
    assert primary_names == ["李明"]
    assert "张伟" in secondary_names


def test_demographic_bias_cleaning_and_dual_track_order():
    raw = "基本信息：女 | 31岁 | 已婚已育。曾参与星辰机密代号研发，签署竞业限制协议。"
    res = desensitize_resume_text(
        raw,
        custom_mask_words=["星辰机密代号"],
        redline_words=["竞业限制协议"],
    )

    assert "<GENDER>" in res.sanitized_text
    assert "<AGE>" in res.sanitized_text
    assert "<MARITAL>" in res.sanitized_text
    assert "[已屏蔽]" in res.sanitized_text
    assert "星辰机密代号" not in res.sanitized_text
    # 风控红线词保留原文并记录命中
    assert "竞业限制协议" in res.sanitized_text
    assert res.risk_redline_hits == ["竞业限制协议"]
