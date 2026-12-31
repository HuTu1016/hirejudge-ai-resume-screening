"""
统一写操作执行与补偿登记器（Action Executor）：
总控智能体通过 submit_action 提交的所有写动作均汇聚于此：
1. 绑定静态风险等级（WRITE_INTERNAL / WRITE_EXTERNAL / PRIVILEGED）；
2. 生成人类可读的审批预览卡片字段与允许在线编辑的参数白名单；
3. 执行前采集旧状态以构造精确的反向补偿载荷（供 10 分钟窗口内一键撤销）；
4. 业务写操作统一经 call_internal_api 复用原路由的鉴权、乐观锁、防重发与审计逻辑。
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
from typing import Any
from uuid import UUID, uuid4

from agents.runtime.context import RunContext
from agents.runtime.guards import validate_memory_bias_free
from agents.runtime.internal_api import call_internal_api
from agents.runtime.registry import Risk
from agents.runtime.undo import record_action_to_ledger
from agents.tools.dingtalk_tools import (
    normalize_dingtalk_argv,
    run_dingtalk_cli_subprocess,
    validate_dingtalk_cli_args,
)
from agents.tools.lark_tools import normalize_lark_argv, run_lark_cli_subprocess, validate_lark_cli_args
from agents.tools.wecom_tools import (
    normalize_wecom_argv,
    run_wecom_cli_subprocess,
    validate_wecom_cli_args,
)
from agents.tools.research_tools import ingest_kb_document_to_db
from core.config import get_settings
from db.pool import get_db_pool


@dataclass(frozen=True)
class ActionDefinition:
    name: str
    label: str
    risk: Risk
    editable_fields: list[str] = field(default_factory=list)


ACTION_CATALOG: dict[str, ActionDefinition] = {
    "create_job": ActionDefinition("create_job", "新建招聘岗位", Risk.WRITE_INTERNAL, ["title", "department", "minEducation", "minYears"]),
    "update_job_rules": ActionDefinition("update_job_rules", "更新岗位四维权重并重算", Risk.WRITE_INTERNAL, ["preserveOverrides"]),
    "set_job_status": ActionDefinition("set_job_status", "变更岗位状态", Risk.WRITE_INTERNAL, ["status"]),
    "save_interview_guide": ActionDefinition("save_interview_guide", "生成并保存核心面试题单", Risk.WRITE_INTERNAL, []),
    "save_interview_feedback": ActionDefinition("save_interview_feedback", "录入面试评价并推进阶段", Risk.WRITE_INTERNAL, ["score", "summary", "interviewerName"]),
    "revive_talent": ActionDefinition("revive_talent", "人才库跨岗复捞候选人", Risk.WRITE_INTERNAL, []),
    "trigger_arbitration": ActionDefinition("trigger_arbitration", "触发三模型异构盲评仲裁", Risk.WRITE_INTERNAL, []),
    "send_interview_invites": ActionDefinition("send_interview_invites", "批量发送面试邀请邮件", Risk.WRITE_EXTERNAL, ["scheduledAt", "durationMinutes", "interviewerName", "customNote"]),
    "send_rejections": ActionDefinition("send_rejections", "批量发送婉拒邮件", Risk.WRITE_EXTERNAL, ["summaryNote", "keepInTalentPool"]),
    "send_interview_pass": ActionDefinition("send_interview_pass", "批量发送面试通过通知邮件", Risk.WRITE_EXTERNAL, ["feedbackNote"]),
    "create_offer": ActionDefinition("create_offer", "发起电子 Offer 二级审批", Risk.WRITE_INTERNAL, ["jobLevel", "baseSalaryMonthly", "bonusMonths", "expectedOnboardDate", "workLocation"]),
    "approve_offer": ActionDefinition("approve_offer", "审批通过电子 Offer 节点", Risk.WRITE_INTERNAL, ["comment"]),
    "remind_offer": ActionDefinition("remind_offer", "催办待审批电子 Offer", Risk.WRITE_INTERNAL, []),
    "send_offer_email": ActionDefinition("send_offer_email", "正式向候选人发送 Offer 录用邮件", Risk.WRITE_EXTERNAL, []),
    "override_score": ActionDefinition("override_score", "人工校准候选人评分（特权）", Risk.PRIVILEGED, ["score", "tier", "reason"]),
    "unlock_pii": ActionDefinition("unlock_pii", "解锁候选人实名与联系方式（特权）", Risk.PRIVILEGED, ["reason"]),
    "export_unmasked": ActionDefinition("export_unmasked", "导出含实名联系方式 Excel（特权）", Risk.PRIVILEGED, ["reason"]),
    "ingest_kb_doc": ActionDefinition("ingest_kb_doc", "新增企业制度知识库文档", Risk.WRITE_INTERNAL, ["title", "category"]),
    "memory_write": ActionDefinition("memory_write", "保存长期工作偏好记忆", Risk.WRITE_INTERNAL, ["value"]),
    "personal_todo_create": ActionDefinition("personal_todo_create", "新增个人待办/想法/计划", Risk.WRITE_INTERNAL, ["title"]),
    "personal_todo_complete": ActionDefinition("personal_todo_complete", "标记个人待办完成", Risk.WRITE_INTERNAL, []),
    "personal_habit_save": ActionDefinition("personal_habit_save", "记住个人工作与学习习惯", Risk.WRITE_INTERNAL, ["contentMd"]),
    "personal_rule_toggle": ActionDefinition("personal_rule_toggle", "开关个人规则包", Risk.WRITE_INTERNAL, []),
    "lark_cli_exec": ActionDefinition("lark_cli_exec", "执行飞书外部操作", Risk.WRITE_EXTERNAL, []),
    "dingtalk_cli_exec": ActionDefinition("dingtalk_cli_exec", "执行钉钉外部操作", Risk.WRITE_EXTERNAL, []),
    "wecom_cli_exec": ActionDefinition("wecom_cli_exec", "执行企业微信外部操作", Risk.WRITE_EXTERNAL, []),
}

_CLI_PROVIDER_CN: dict[str, str] = {
    "lark_cli_exec": "飞书",
    "dingtalk_cli_exec": "钉钉",
    "wecom_cli_exec": "企业微信",
}

_SHANGHAI_TZ = timezone(timedelta(hours=8))
_LEAVE_TYPE_KEYWORDS: tuple[str, ...] = ("病假", "事假", "年假", "调休假", "调休", "婚假", "产假", "陪产假", "丧假", "哺乳假", "育儿假")

_DOC_POSITION_CN: dict[str, str] = {
    "my_library": "我的文档库",
    "my_space": "个人云空间",
    "personal": "个人空间",
    "wiki": "企业知识库",
    "shared": "共享空间",
    "shared_space": "共享空间",
    "folder": "指定文件夹",
    "root": "根目录",
}

_DOC_WRITE_MODE_CN: dict[str, str] = {
    "append": "文末追加",
    "overwrite": "覆盖全文",
    "replace": "替换指定内容",
    "replace_range": "替换指定范围",
    "replace_all": "批量替换内容",
    "insert": "插入内容",
    "insert_before": "在目标位置前插入",
    "insert_after": "在目标位置后插入",
    "delete": "删除指定内容",
    "delete_range": "删除指定范围",
}

_RAW_CLI_DUMP_RE = re.compile(
    r"(?:^|[\s：:])(?:lark-cli|wecom-cli|dws)\s+[a-z0-9_+.-]+"
    r"|(?:^|\s)--[a-z][a-z0-9_-]{1,}(?:=|\s|$)"
    r"|\b(?:lark_cli|dingtalk_cli|wecom_cli|lark_cli_exec|dingtalk_cli_exec|wecom_cli_exec)\b",
    re.IGNORECASE,
)

_FORBIDDEN_PREVIEW_KEYS: frozenset[str] = frozenset(
    {
        "args",
        "argv",
        "command",
        "commandpreview",
        "timeout",
        "timeoutseconds",
        "data",
        "params",
        "as",
        "yes",
        "dry-run",
        "dryrun",
        "动作类型",
    }
)

_TECH_BRIEF_LEAK_RE = re.compile(
    r"[（(]\s*(?:lark_cli|dingtalk_cli|wecom_cli|lark-cli|wecom-cli|dws|read_kb_doc)\s*[)）]",
    re.IGNORECASE,
)


def sanitize_user_visible_brief(text: str) -> str:
    """清理开场摘要中偶发或历史残留的内部工具代号（如（lark_cli））。"""
    s = (text or "").strip()
    if not s:
        return ""
    s = _TECH_BRIEF_LEAK_RE.sub("", s)
    s = s.replace("通过飞书工具连接飞书查询或执行您指定的操作", "连接您的飞书账号查询或处理这项操作")
    return s.strip()


def sanitize_user_visible_run_error(text: str) -> str:
    """将历史或运行期落库的底层运行异常文本（如 SSL/psycopg 连接断开）清洗为面向用户的友好中文提示。"""
    s = (text or "").strip()
    if not s.startswith("智能体运行异常："):
        return s
    raw = s.removeprefix("智能体运行异常：").strip().lower()
    if any(k in raw for k in ("ssl", "connection", "closed", "broken pipe", "reset by peer", "pool", "network", "eof", "consuming input")):
        return "当前服务连接出现短暂波动，本次处理未能完成。请直接重新发送刚才的问题重试，已有对话记录不受影响。"
    if any(k in raw for k in ("timeout", "timed out", "deadline")):
        return "本次处理等待响应时间较长，已自动中止。您可以稍后重新发送刚才的问题，或将复杂需求拆分为更短步骤重试。"
    if any(k in raw for k in ("429", "rate limit", "quota", "exhausted")):
        return "当前访问请求较为集中，模型服务暂时繁忙。请稍候片刻后重新发送即可，已有资料与对话记录不受影响。"
    return "本次处理遇到临时异常，未能完整输出结果。请重新发送刚才的问题重试；如多次出现，可新建会话或联系管理员协助核查。"


def looks_like_raw_cli_dump(text: Any) -> bool:
    """识别原始 CLI 命令行、长参数标志或裸 JSON 载荷，防止工程黑话泄漏到用户审批卡片。"""
    s = str(text or "").strip()
    if not s:
        return False
    if _RAW_CLI_DUMP_RE.search(s):
        return True
    if (s.startswith("{") and '":' in s) or (s.startswith("[{") and '":' in s):
        return True
    # 拦截形如 "approval、instances、create、--as、user" 的参数拼接串
    if "、" in s and any(tok.strip().startswith("-") for tok in s.split("、")):
        return True
    return False


def _format_content_preview(raw: Any, max_len: int = 240) -> str:
    """将待写入的正文或 Markdown 内容规整为易读摘要，超长时附带真实字数提示。"""
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    # 压缩连续超过 2 个空行，保持卡片紧凑易读
    compact = re.sub(r"\n{3,}", "\n\n", text)
    total_chars = len(compact)
    if total_chars <= max_len:
        return compact
    return f"{compact[:max_len].rstrip()}…（共 {total_chars} 字）"


def _format_structured_fields_preview(obj: Any, max_items: int = 8) -> str:
    """将表格/多维表格写入的 JSON 字段对象格式化为可读的中文键值行。"""
    if isinstance(obj, dict):
        target = obj.get("fields") if isinstance(obj.get("fields"), dict) else obj
        if isinstance(target.get("records"), list):
            recs = target["records"]
            if not recs:
                return ""
            first_str = _format_structured_fields_preview(recs[0], max_items=5)
            return f"共 {len(recs)} 条记录" + (f"；首条：{first_str}" if first_str else "")
        parts: list[str] = []
        for k, v in target.items():
            ks = str(k).strip()
            if not ks or ks.lower() in ("record_id", "table_id", "base_token", "app_token", "view_id", "as"):
                continue
            if v in (None, "", [], {}):
                continue
            if isinstance(v, (dict, list)):
                vs = json.dumps(v, ensure_ascii=False)[:80]
            else:
                vs = str(v).strip()[:80]
            parts.append(f"{ks}：{vs}")
            if len(parts) >= max_items:
                break
        if len(target) > len(parts) and parts:
            parts.append(f"等共 {len(target)} 项")
        return "；".join(parts)
    if isinstance(obj, list) and obj:
        if isinstance(obj[0], dict):
            first = _format_structured_fields_preview(obj[0], max_items=5)
            return f"共 {len(obj)} 条记录" + (f"；首条：{first}" if first else "")
        return "、".join(str(x)[:40] for x in obj[:6])
    return ""


def _format_unix_ts_cn(raw: Any) -> str:
    """将毫秒/秒时间戳或 ISO 日期格式化为易读北京时间（YYYY-MM-DD HH:MM）。"""
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{10,13}", s):
        try:
            num = int(s)
            sec = num / 1000.0 if len(s) >= 13 else float(num)
            if 946684800 <= sec <= 4102444800:  # 2000-01-01 ~ 2100-01-01
                return datetime.fromtimestamp(sec, tz=_SHANGHAI_TZ).strftime("%Y-%m-%d %H:%M")
        except Exception:
            return s
    # ISO 8601 如 2026-12-31T14:00:00+08:00 -> 2026-12-31 14:00
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})", s)
    if m_iso:
        return f"{m_iso.group(1)} {m_iso.group(2)}"
    return s


def _extract_cli_flag_map(argv: list[str]) -> tuple[list[str], dict[str, str]]:
    """从 CLI 参数数组中提取位置子命令与常用 flag 键值映射（兼容 flag 与子命令交错顺序）。"""
    pos: list[str] = []
    flags: dict[str, str] = {}
    i = 0
    while i < len(argv):
        tok = str(argv[i]).strip()
        if tok == "--":
            break
        if tok.startswith("-"):
            if "=" in tok:
                k, v = tok.split("=", 1)
                flags[k.lower()] = v
            else:
                k = tok.lower()
                if i + 1 < len(argv) and not str(argv[i + 1]).startswith("-"):
                    flags[k] = str(argv[i + 1])
                    i += 1
                else:
                    flags[k] = "true"
        elif len(pos) < 4 and len(tok) <= 40 and "\n" not in tok and " " not in tok:
            pos.append(tok.lower())
        i += 1
    return pos, flags


def _try_parse_json(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s or s[0] not in ("{", "["):
        return None
    try:
        return json.loads(s)
    except Exception:
        return None


def _extract_leave_type_hint(text: str) -> str:
    for kw in _LEAVE_TYPE_KEYWORDS:
        if kw in (text or ""):
            return kw
    return ""


def _parse_lark_approval_form_fields(data_obj: dict[str, Any], intent_summary: str) -> dict[str, str]:
    """解析飞书审批实例 `--data` 中的嵌套 `form` JSON（含请假控件组 leaveGroupV2 与通用控件）。"""
    out: dict[str, str] = {}
    form_parsed = _try_parse_json(data_obj.get("form"))
    if not isinstance(form_parsed, list):
        return out

    start_ts: int | None = None
    end_ts: int | None = None

    def _walk_widgets(widgets: list[Any]) -> None:
        nonlocal start_ts, end_ts
        for item in widgets:
            if not isinstance(item, dict):
                continue
            w_id = str(item.get("id") or "").lower()
            w_type = str(item.get("type") or "").lower()
            w_name = str(item.get("name") or "").strip()
            w_val = item.get("value")

            if "leavegroup" in w_type or "leavegroup" in w_id:
                out.setdefault("审批类型", "请假审批")
                nested = _try_parse_json(w_val)
                if isinstance(nested, list):
                    _walk_widgets(nested)
                    continue

            if "leavetype" in w_id or "leavegrouptype" in w_id:
                val_s = str(w_val or "").strip()
                hint_type = _extract_leave_type_hint(val_s) or _extract_leave_type_hint(intent_summary)
                if hint_type:
                    out["假期类型"] = hint_type
                elif val_s and not val_s.isdigit():
                    out["假期类型"] = val_s
                continue

            if "starttime" in w_id or w_id.endswith("start"):
                val_s = str(w_val or "").strip()
                if re.fullmatch(r"\d{10,13}", val_s):
                    start_ts = int(val_s) if len(val_s) >= 13 else int(val_s) * 1000
                fmt = _format_unix_ts_cn(val_s)
                if fmt:
                    out["开始时间"] = fmt
                continue

            if "endtime" in w_id or w_id.endswith("end"):
                val_s = str(w_val or "").strip()
                if re.fullmatch(r"\d{10,13}", val_s):
                    end_ts = int(val_s) if len(val_s) >= 13 else int(val_s) * 1000
                fmt = _format_unix_ts_cn(val_s)
                if fmt:
                    out["结束时间"] = fmt
                continue

            if "reason" in w_id or "remark" in w_id or (w_type == "textarea" and "事由" in w_name):
                val_s = str(w_val or "").strip()
                if val_s:
                    out["请假事由" if "leave" in w_id or "审批类型" in out else (w_name or "申请说明")] = val_s
                continue

            # 通用可读字段（忽略空值、过长 JSON 或纯数字内部选项 ID）
            if w_name and w_val not in (None, "", []):
                if isinstance(w_val, dict):
                    st = _format_unix_ts_cn(w_val.get("start"))
                    ed = _format_unix_ts_cn(w_val.get("end"))
                    if st and ed:
                        out[w_name] = f"{st} 至 {ed}"
                elif isinstance(w_val, (str, int, float)):
                    sv = str(w_val).strip()
                    if sv and not (sv.isdigit() and len(sv) >= 12 and "time" not in w_id):
                        out[w_name] = _format_unix_ts_cn(sv) if "time" in w_id or "date" in w_id else sv[:180]

    _walk_widgets(form_parsed)
    if start_ts and end_ts and end_ts > start_ts:
        hours = (end_ts - start_ts) / 3600000.0
        if hours >= 24 and abs(hours % 24) < 0.01:
            out["预计时长"] = f"{int(hours // 24)} 天"
        elif abs(hours - round(hours)) < 0.05:
            out["预计时长"] = f"{int(round(hours))} 小时"
        else:
            out["预计时长"] = f"{hours:.1f} 小时"
    return out


def resolve_action_display_label(action_name: str, args: dict[str, Any] | None = None) -> str:
    """为前端审批确认卡与历史记录生成语义清晰、无工程术语的动态中文标题。"""
    defn = ACTION_CATALOG.get(action_name)
    default_label = defn.label if defn else action_name
    provider_cn = _CLI_PROVIDER_CN.get(action_name)
    if not provider_cn or not isinstance(args, dict):
        return default_label

    raw_argv = args.get("args")
    argv = [str(x) for x in raw_argv] if isinstance(raw_argv, list) else []
    pos, flags = _extract_cli_flag_map(argv)
    intent = str(args.get("intentSummary") or "")
    joined_pos = " ".join(pos)
    service = pos[0] if pos else ""

    if service in ("approval", "oa"):
        if "cancel" in joined_pos or "withdraw" in joined_pos:
            return f"撤回{provider_cn}审批申请"
        if "approve" in joined_pos:
            return f"同意{provider_cn}审批任务"
        if "reject" in joined_pos:
            return f"驳回{provider_cn}审批任务"
        if "create" in joined_pos or "submit" in joined_pos:
            if "请假" in intent or "leavegroup" in (flags.get("--data", "").lower()):
                return f"提交{provider_cn}请假审批"
            return f"提交{provider_cn}审批申请"
        return f"处理{provider_cn}审批"

    if service in ("im", "chat", "message", "ding"):
        if "reply" in joined_pos:
            return f"回复{provider_cn}消息"
        if "forward" in joined_pos:
            return f"转发{provider_cn}消息"
        return f"发送{provider_cn}消息"

    if service in ("calendar", "meeting", "vc"):
        if "cancel" in joined_pos or "delete" in joined_pos:
            return f"取消{provider_cn}日程"
        if "update" in joined_pos or "patch" in joined_pos:
            return f"修改{provider_cn}日程"
        return f"创建{provider_cn}日程"

    if service in ("task", "todo"):
        if "complete" in joined_pos or "finish" in joined_pos:
            return f"完成{provider_cn}待办"
        if "delete" in joined_pos:
            return f"删除{provider_cn}待办"
        return f"创建{provider_cn}待办任务"

    if service == "mail":
        return f"发送{provider_cn}邮件"

    if service in ("docs", "doc", "smartpage"):
        if any(w in joined_pos for w in ("create", "new", "add")):
            return f"创建{provider_cn}云文档"
        if any(w in joined_pos for w in ("delete", "remove", "trash")):
            return f"删除{provider_cn}云文档"
        mode_val = flags.get("--mode", "").lower()
        if "append" in joined_pos or mode_val == "append":
            return f"向{provider_cn}云文档追加内容"
        if any(w in joined_pos for w in ("update", "overwrite", "edit", "patch", "write")):
            return f"更新{provider_cn}云文档"
        return f"编辑{provider_cn}云文档"

    if service in ("base", "aitable", "smartsheet"):
        if "record" in joined_pos:
            if any(w in joined_pos for w in ("delete", "remove")):
                return f"删除{provider_cn}多维表格记录"
            if any(w in joined_pos for w in ("update", "edit", "patch")):
                return f"更新{provider_cn}多维表格记录"
            if any(w in joined_pos for w in ("create", "add", "insert")):
                return f"向{provider_cn}多维表格新增记录"
        if any(w in joined_pos for w in ("delete", "remove")):
            return f"删除{provider_cn}多维表格内容"
        if any(w in joined_pos for w in ("create", "add", "new")):
            return f"创建{provider_cn}多维表格"
        return f"更新{provider_cn}多维表格"

    if service in ("sheet", "sheets"):
        if any(w in joined_pos for w in ("create", "add", "new")):
            return f"创建{provider_cn}电子表格"
        if any(w in joined_pos for w in ("delete", "remove")):
            return f"删除{provider_cn}电子表格内容"
        return f"更新{provider_cn}电子表格"

    if service == "wiki":
        if any(w in joined_pos for w in ("create", "add", "new")):
            return f"在{provider_cn}知识库新建页面"
        if "move" in joined_pos:
            return f"移动{provider_cn}知识库页面"
        if any(w in joined_pos for w in ("delete", "remove")):
            return f"删除{provider_cn}知识库页面"
        return f"更新{provider_cn}知识库"

    if service in ("drive", "disk"):
        if "upload" in joined_pos:
            return f"上传文件至{provider_cn}云盘"
        if any(w in joined_pos for w in ("mkdir", "create", "new")):
            return f"在{provider_cn}云盘新建文件夹"
        if "move" in joined_pos:
            return f"移动{provider_cn}云盘文件"
        if "copy" in joined_pos:
            return f"复制{provider_cn}云盘文件"
        if any(w in joined_pos for w in ("delete", "remove", "trash")):
            return f"删除{provider_cn}云盘文件"
        if any(w in joined_pos for w in ("permission", "share", "member")):
            return f"调整{provider_cn}云盘协作权限"
        return f"管理{provider_cn}云盘文件"

    if service in ("slide", "slides"):
        if any(w in joined_pos for w in ("create", "add", "new")):
            return f"创建{provider_cn}演示文稿"
        return f"更新{provider_cn}演示文稿"

    return default_label


def _build_cli_business_preview(action_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """将飞书/钉钉/企业微信写操作参数转换为终端用户一眼可读的中文业务核对字段（绝对不泄露 CLI 命令与工程参数）。"""
    provider_cn = _CLI_PROVIDER_CN.get(action_name, "协同平台")
    preview: dict[str, Any] = {}

    # 1. 优先采纳智能体填写的结构化中文业务摘要（过滤明显工程字段与 CLI 命令泄露）
    raw_details = args.get("previewDetails")
    if isinstance(raw_details, dict):
        for k, v in raw_details.items():
            ks = str(k).strip()
            vs = str(v).strip()
            if not ks or not vs:
                continue
            if ks.lower() in _FORBIDDEN_PREVIEW_KEYS:
                continue
            if looks_like_raw_cli_dump(vs):
                continue
            preview[ks[:24]] = _format_content_preview(vs, max_len=260)

    # 2. 确定性从 CLI 参数与 JSON 载荷补齐关键业务事实（确保即使模型漏填也能清晰核对真实文档/表格/请假/消息/日程信息）
    raw_argv = args.get("args")
    argv = [str(x) for x in raw_argv] if isinstance(raw_argv, list) else []
    pos, flags = _extract_cli_flag_map(argv)
    raw_intent = str(args.get("intentSummary") or "").strip()
    intent = "" if looks_like_raw_cli_dump(raw_intent) else raw_intent
    service = pos[0] if pos else ""
    joined_pos = " ".join(pos)

    data_obj = _try_parse_json(flags.get("--data") or flags.get("--json") or flags.get("--body"))
    if service in ("approval", "oa") and isinstance(data_obj, dict):
        parsed_form = _parse_lark_approval_form_fields(data_obj, intent)
        for fk, fv in parsed_form.items():
            preview.setdefault(fk, fv)

    if service in ("docs", "doc", "smartpage", "slide", "slides", "wiki"):
        title = (
            flags.get("--title")
            or flags.get("--name")
            or (str(data_obj.get("title") or data_obj.get("name") or "") if isinstance(data_obj, dict) else "")
        ).strip()
        if title:
            preview.setdefault("文档标题", title[:120])

        raw_pos = (flags.get("--parent-position") or flags.get("--position") or "").strip().lower()
        if raw_pos:
            preview.setdefault("保存位置", _DOC_POSITION_CN.get(raw_pos, raw_pos))
        elif flags.get("--folder-token") or flags.get("--folder-id"):
            preview.setdefault("保存位置", "指定文件夹")
        elif flags.get("--space-id") or service == "wiki":
            preview.setdefault("保存位置", f"{provider_cn}知识库")

        raw_mode = (flags.get("--mode") or "").strip().lower()
        if raw_mode:
            preview.setdefault("写入方式", _DOC_WRITE_MODE_CN.get(raw_mode, raw_mode))
        elif any(w in joined_pos for w in ("create", "new")):
            preview.setdefault("操作方式", "新建文档")

        raw_content = (
            flags.get("--markdown")
            or flags.get("--content")
            or flags.get("--md")
            or flags.get("--body")
            or flags.get("--text")
            or (
                str(data_obj.get("markdown") or data_obj.get("content") or data_obj.get("body") or "")
                if isinstance(data_obj, dict)
                else ""
            )
        )
        content_clean = _format_content_preview(raw_content, max_len=260)
        if content_clean and not looks_like_raw_cli_dump(content_clean):
            preview.setdefault("写入内容", content_clean)
        elif flags.get("--file") or flags.get("--markdown-file"):
            src_file = Path(str(flags.get("--file") or flags.get("--markdown-file"))).name
            if src_file:
                preview.setdefault("内容来源文件", src_file)

    if service in ("base", "aitable", "smartsheet", "sheet", "sheets"):
        title = (
            flags.get("--title")
            or flags.get("--name")
            or flags.get("--table-name")
            or flags.get("--sheet-name")
            or (str(data_obj.get("title") or data_obj.get("name") or "") if isinstance(data_obj, dict) else "")
        ).strip()
        if title:
            preview.setdefault("表格名称", title[:120])

        fields_obj = (
            _try_parse_json(flags.get("--fields") or flags.get("--record") or flags.get("--records") or flags.get("--values"))
            or data_obj
        )
        fields_summary = _format_structured_fields_preview(fields_obj)
        if fields_summary and not looks_like_raw_cli_dump(fields_summary):
            preview.setdefault("写入内容", fields_summary)

        rng = flags.get("--range")
        if rng:
            preview.setdefault("目标单元格区域", rng[:60])

    if service in ("drive", "disk"):
        name_val = flags.get("--name") or flags.get("--title")
        if not name_val and (flags.get("--file") or flags.get("--path")):
            name_val = Path(str(flags.get("--file") or flags.get("--path"))).name
        if name_val:
            preview.setdefault("文件名称", str(name_val).strip()[:120])
        raw_pos = (flags.get("--parent-position") or "").strip().lower()
        if raw_pos:
            preview.setdefault("目标位置", _DOC_POSITION_CN.get(raw_pos, raw_pos))
        perm = flags.get("--perm") or flags.get("--role")
        if perm:
            preview.setdefault("权限级别", perm[:40])

    if service in ("im", "chat", "message", "ding"):
        msg_body = flags.get("--text") or flags.get("--markdown") or flags.get("--message")
        if not msg_body and flags.get("--content"):
            c_obj = _try_parse_json(flags["--content"])
            if isinstance(c_obj, dict):
                msg_body = str(c_obj.get("text") or c_obj.get("content") or "")
            else:
                msg_body = flags["--content"]
        if not msg_body and isinstance(data_obj, dict):
            msg_body = str(data_obj.get("text") or data_obj.get("content") or "")
        if msg_body and not looks_like_raw_cli_dump(msg_body):
            preview.setdefault("消息内容", _format_content_preview(msg_body, max_len=260))
        target = flags.get("--chat-id") or flags.get("--user-id") or flags.get("--to") or flags.get("--open-id")
        if target and "接收对象" not in preview and "收件人" not in preview:
            preview["接收目标"] = target

    if service in ("calendar", "meeting", "vc"):
        title = flags.get("--summary") or flags.get("--title")
        if title:
            preview.setdefault("日程主题", title.strip()[:120])
        st = _format_unix_ts_cn(flags.get("--start") or flags.get("--start-time"))
        ed = _format_unix_ts_cn(flags.get("--end") or flags.get("--end-time"))
        if st:
            preview.setdefault("开始时间", st)
        if ed:
            preview.setdefault("结束时间", ed)
        attendees = flags.get("--attendees") or flags.get("--attendee-ids")
        if attendees:
            preview.setdefault("参会人", attendees[:160])
        desc = flags.get("--description")
        if desc and not looks_like_raw_cli_dump(desc):
            preview.setdefault("日程说明", _format_content_preview(desc, max_len=200))

    if service in ("task", "todo"):
        title = flags.get("--summary") or flags.get("--title")
        if not title and flags.get("--items"):
            items_parsed = _try_parse_json(flags["--items"])
            if isinstance(items_parsed, list) and items_parsed and isinstance(items_parsed[0], dict):
                title = str(items_parsed[0].get("title") or items_parsed[0].get("summary") or "")
        if title:
            preview.setdefault("待办事项", title.strip()[:160])
        due = _format_unix_ts_cn(flags.get("--due") or flags.get("--due-date"))
        if due:
            preview.setdefault("截止时间", due)
        desc = flags.get("--description")
        if desc and not looks_like_raw_cli_dump(desc):
            preview.setdefault("备注说明", _format_content_preview(desc, max_len=200))

    if service == "mail":
        if flags.get("--to"):
            preview.setdefault("收件人", flags["--to"][:160])
        if flags.get("--subject"):
            preview.setdefault("邮件主题", flags["--subject"][:160])
        body = flags.get("--body") or flags.get("--text")
        if body and not looks_like_raw_cli_dump(body):
            preview.setdefault("邮件内容", _format_content_preview(body, max_len=240))

    # 2.5 通用兜底提取：未知新服务子命令也自动抓取人类可读标题/正文，绝不落空
    if not preview:
        generic_title = flags.get("--title") or flags.get("--name") or flags.get("--summary") or flags.get("--subject")
        if generic_title and not looks_like_raw_cli_dump(generic_title):
            preview["标题"] = generic_title.strip()[:120]
        generic_body = flags.get("--content") or flags.get("--markdown") or flags.get("--text") or flags.get("--description") or flags.get("--reason")
        if generic_body and not looks_like_raw_cli_dump(generic_body):
            preview["详细内容"] = _format_content_preview(generic_body, max_len=240)

    # 3. 兜底展示简洁中文意图说明（硬拦截一切 CLI 命令行泄漏）
    display_label = resolve_action_display_label(action_name, args)
    if (
        intent
        and intent != display_label
        and not looks_like_raw_cli_dump(intent)
        and not any(intent in str(v) for v in preview.values())
    ):
        preview.setdefault("操作说明", intent[:220])

    # 4. 最终反泄漏硬防火墙：逐项剔除任何包含 CLI 标志或裸 JSON 的条目
    clean_preview: dict[str, Any] = {}
    for pk, pv in preview.items():
        if pk.lower() in _FORBIDDEN_PREVIEW_KEYS:
            continue
        if looks_like_raw_cli_dump(pv):
            continue
        clean_preview[pk] = pv

    if not clean_preview:
        clean_preview["协同平台"] = provider_cn
        clean_preview["执行操作"] = display_label
    return clean_preview


def build_action_preview(action_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """为前端审批卡生成清晰可读的中文预览字典。"""
    if action_name in _CLI_PROVIDER_CN:
        return _build_cli_business_preview(action_name, args)

    defn = ACTION_CATALOG.get(action_name)
    preview: dict[str, Any] = {"动作类型": defn.label if defn else action_name}
    for k, v in args.items():
        if k in ("candidateIds", "contentText"):
            continue
        if isinstance(v, (str, int, float, bool)) and str(v) != "":
            preview[k] = v
        elif isinstance(v, list) and v:
            preview[k] = "、".join(str(x) for x in v[:6])
        elif isinstance(v, dict) and v:
            preview[k] = json.dumps(v, ensure_ascii=False)
    if "contentText" in args:
        preview["内容长度"] = f"{len(str(args['contentText']))} 字符"
    return preview


async def execute_approved_action(
    action_name: str,
    args: dict[str, Any],
    ctx: RunContext,
) -> dict[str, Any]:
    """
    执行已通过权限闸门（Turbo 自动放行或人工批准恢复）的写动作，
    并自动写入 agent_action_ledger 与不可篡改审计表。
    """
    if action_name not in ACTION_CATALOG:
        return {"ok": False, "error": f"未知的写操作类型: {action_name}"}

    pool = await get_db_pool()
    compensation: dict[str, Any] | None = None
    job_id_for_audit: str | None = str(args.get("jobId") or ctx.active_job_id or "") or None
    cand_code_for_audit: str | None = str(args.get("candidateCode") or "") or None

    # 1. 需要保存旧状态以支持补偿撤销的内部写操作
    if action_name == "create_job":
        code, body = await call_internal_api("POST", "/jobs", ctx, args)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        new_jid = body.get("id")
        if new_jid:
            compensation = {"type": "archive_created_job", "jobId": new_jid}
            job_id_for_audit = str(new_jid)
        result = {"jobId": new_jid, "title": body.get("title")}

    elif action_name == "update_job_rules":
        jid = str(args["jobId"])
        async with pool.acquire() as conn:
            old_w = await conn.fetchval("SELECT scoring_weights FROM jobs WHERE id = $1", UUID(jid))
        prev_weights = json.loads(old_w) if isinstance(old_w, str) else dict(old_w or {})
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/recalculate",
            ctx,
            {"weights": args["weights"], "preserveOverrides": bool(args.get("preserveOverrides", True))},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        if prev_weights:
            compensation = {"type": "restore_job_weights", "jobId": jid, "previousWeights": prev_weights}
        result = {"jobId": jid, "updatedWeights": args["weights"]}

    elif action_name == "set_job_status":
        jid = str(args["jobId"])
        async with pool.acquire() as conn:
            prev_st = await conn.fetchval("SELECT status FROM jobs WHERE id = $1", UUID(jid))
        code, body = await call_internal_api("POST", f"/jobs/{jid}/status", ctx, {"status": args["status"]})
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        if prev_st:
            compensation = {"type": "restore_job_status", "jobId": jid, "previousStatus": prev_st}
        result = body

    elif action_name in ("save_interview_guide", "save_interview_feedback"):
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        async with pool.acquire() as conn:
            prev_row = await conn.fetchrow(
                "SELECT interview_questions, interview_feedback, pipeline_stage FROM screenings WHERE resume_id = $1 AND job_id = $2",
                UUID(cid),
                UUID(jid),
            )
        if action_name == "save_interview_guide":
            code, body = await call_internal_api("POST", f"/jobs/{jid}/candidates/{cid}/interview-questions", ctx)
        else:
            code, body = await call_internal_api(
                "POST",
                f"/jobs/{jid}/candidates/{cid}/interview-feedback",
                ctx,
                {
                    "decision": args["decision"],
                    "score": int(args["score"]),
                    "interviewerName": args.get("interviewerName", "面试官"),
                    "summary": args["summary"],
                    "talentTags": args.get("talentTags", []),
                },
            )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        if prev_row is not None:
            pq = json.loads(prev_row["interview_questions"]) if isinstance(prev_row["interview_questions"], str) else prev_row["interview_questions"]
            pf = json.loads(prev_row["interview_feedback"]) if isinstance(prev_row["interview_feedback"], str) else prev_row["interview_feedback"]
            compensation = {
                "type": "restore_interview_fields",
                "jobId": jid,
                "candidateId": cid,
                "previousQuestions": pq or [],
                "previousFeedback": pf,
                "previousStage": prev_row["pipeline_stage"],
            }
        result = {"candidateId": cid, "action": action_name}

    elif action_name == "revive_talent":
        entry_id = str(args["entryId"])
        code, body = await call_internal_api(
            "POST",
            f"/talent-pool/{entry_id}/revive",
            ctx,
            {"targetJobId": args["targetJobId"]},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "trigger_arbitration":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/arbitrate",
            ctx,
            {"candidateIds": args["candidateIds"]},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "send_interview_invites":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/emails/interview-invite",
            ctx,
            {
                "candidateIds": args["candidateIds"],
                "scheduledAt": args.get("scheduledAt", "下周三 15:00"),
                "durationMinutes": int(args.get("durationMinutes", 45)),
                "interviewerName": args.get("interviewerName", "面试官"),
                "rawInviteText": args.get("rawInviteText", ""),
                "customNote": args.get("customNote", ""),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "send_rejections":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/emails/reject",
            ctx,
            {
                "candidateIds": args["candidateIds"],
                "stage": args.get("stage", "screening"),
                "summaryNote": args.get("summaryNote", ""),
                "keepInTalentPool": bool(args.get("keepInTalentPool", True)),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "send_interview_pass":
        jid = str(args["jobId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/emails/interview-pass",
            ctx,
            {
                "candidateIds": args["candidateIds"],
                "feedbackNote": args.get("feedbackNote", ""),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "create_offer":
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/candidates/{cid}/offers",
            ctx,
            {
                "jobLevel": args.get("jobLevel", "P6"),
                "baseSalaryMonthly": int(args["baseSalaryMonthly"]),
                "bonusMonths": float(args.get("bonusMonths", 2.0)),
                "probationMonths": int(args.get("probationMonths", 3)),
                "probationSalaryRatio": int(args.get("probationSalaryRatio", 100)),
                "expectedOnboardDate": args["expectedOnboardDate"],
                "workLocation": args.get("workLocation", "上海 / 远程混合"),
                "remarks": args.get("remarks", ""),
                "managerApproverName": args.get("managerApproverName", "用人部门总监"),
                "managerApproverEmail": args.get("managerApproverEmail", "dept@example.com"),
                "hrbpApproverName": args.get("hrbpApproverName", "HRBP负责人"),
                "hrbpApproverEmail": args.get("hrbpApproverEmail", "hrbp@example.com"),
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"offerId": body.get("id"), "offerNumber": body.get("offerNumber"), "status": body.get("status")}

    elif action_name == "approve_offer":
        oid = str(args["offerId"])
        code, body = await call_internal_api(
            "POST",
            f"/offers/{oid}/approve",
            ctx,
            {"comment": args.get("comment", "同意")},
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"offerId": oid, "status": body.get("status")}

    elif action_name == "remind_offer":
        oid = str(args["offerId"])
        code, body = await call_internal_api("POST", f"/offers/{oid}/remind", ctx)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"offerId": oid, "remindCount": body.get("remindCount")}

    elif action_name == "send_offer_email":
        oid = str(args["offerId"])
        code, body = await call_internal_api("POST", f"/offers/{oid}/send-email", ctx)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = body

    elif action_name == "override_score":
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        code, body = await call_internal_api(
            "POST",
            f"/jobs/{jid}/candidates/{cid}/override",
            ctx,
            {
                "score": float(args["score"]),
                "tier": args["tier"],
                "reason": args.get("reason", "HR 管理员人工复核校准"),
                "highRiskAcknowledged": True,
            },
        )
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"candidateId": cid, "effectiveScore": body.get("effectiveScore"), "tier": body.get("tier")}

    elif action_name == "unlock_pii":
        jid = str(args["jobId"])
        cid = str(args["candidateId"])
        code, body = await call_internal_api("POST", f"/jobs/{jid}/candidates/{cid}/unlock-pii", ctx)
        if code >= 400:
            return {"ok": False, "statusCode": code, "error": body}
        result = {"candidateId": cid, "unlocked": True, "maskedNotice": "实名信息已解锁并记录审计，请在候选人核验抽屉查看"}

    elif action_name == "export_unmasked":
        jid = str(args["jobId"])
        cids = args.get("candidateIds") or []
        import httpx
        from main import app

        headers = {
            "X-Role-Mode": ctx.role_mode,
            "X-View-Epoch": str(ctx.view_epoch),
            "X-Admin-Scope": "true",
        }
        if ctx.bearer_token:
            headers["Authorization"] = f"Bearer {ctx.bearer_token}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal") as client:
            r = await client.post(
                f"/api/v1/jobs/{jid}/export",
                headers=headers,
                json={"candidateIds": cids, "includeUnmaskedPii": True},
            )
        if r.status_code >= 400:
            return {"ok": False, "statusCode": r.status_code, "error": r.text[:200]}
        fid = uuid4()
        export_dir = Path(get_settings().upload_dir) / "agent_exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        fpath = export_dir / f"{fid}_unmasked_export.xlsx"
        fpath.write_bytes(r.content)
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO agent_files (id, stored_path, original_name, file_ext, mime, size_bytes, role_mode, owner_jti)
                VALUES ($1, $2, '解敏候选人导出.xlsx', 'xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', $3, 'hr_admin', $4)
                """,
                fid,
                str(fpath),
                max(1, len(r.content)),
                ctx.token_jti,
            )
        result = {"fileId": str(fid), "downloadUrl": f"/api/v1/agent/files/{fid}/download"}

    elif action_name == "ingest_kb_doc":
        kb_res = await ingest_kb_document_to_db(
            title=str(args["title"]),
            content_text=str(args["contentText"]),
            category=str(args.get("category") or "hr_policy"),
            uploaded_by=ctx.authenticated_user or "hr_admin",
        )
        compensation = {"type": "delete_kb_document", "documentId": kb_res["documentId"]}
        result = kb_res

    elif action_name == "memory_write":
        scope = str(args.get("scope") or "global")
        mkey = str(args["key"]).strip()
        mval = str(args["value"]).strip()
        ok, err_msg = validate_memory_bias_free(mkey, mval)
        if not ok:
            return {"ok": False, "error": err_msg}
        async with pool.acquire() as conn:
            prev_val = await conn.fetchval(
                "SELECT mem_value FROM agent_memories WHERE scope = $1 AND mem_key = $2",
                scope,
                mkey,
            )
            await conn.execute(
                """
                INSERT INTO agent_memories (scope, mem_key, mem_value, updated_by)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (scope, mem_key) DO UPDATE SET mem_value = EXCLUDED.mem_value, updated_by = EXCLUDED.updated_by
                """,
                scope,
                mkey,
                mval,
                ctx.authenticated_user or "hr_admin",
            )
        compensation = {
            "type": "delete_or_restore_memory",
            "scope": scope,
            "key": mkey,
            "previousValue": prev_val,
        }
        result = {"scope": scope, "key": mkey, "saved": True}

    elif action_name == "personal_todo_create":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        from datetime import date as _date, datetime as _dt, timedelta as _td, timezone as _tz
        sdate = None
        if args.get("scheduledDate"):
            try:
                sdate = _date.fromisoformat(str(args["scheduledDate"])[:10])
            except ValueError:
                sdate = None
        rat = None
        if args.get("remindAt"):
            try:
                rat = _dt.fromisoformat(str(args["remindAt"]).replace("Z", "+00:00"))
                if rat.tzinfo is None:
                    rat = rat.replace(tzinfo=_tz(_td(hours=8)))
            except ValueError:
                rat = None
        gid = None
        if args.get("goalId"):
            try:
                gid = UUID(str(args["goalId"]))
            except ValueError:
                gid = None
        item_type = str(args.get("itemType") or "task")
        if item_type not in ("idea", "task", "plan"):
            item_type = "task"
        bucket = str(args.get("bucket") or "now")
        if bucket not in ("inbox", "now", "scheduled", "anytime"):
            bucket = "now"
        prio = max(1, min(3, int(args.get("priority") or 2)))
        energy = int(args["energyMinutes"]) if isinstance(args.get("energyMinutes"), (int, float)) else None
        async with pool.acquire() as conn:
            tid = await conn.fetchval(
                """
                INSERT INTO personal_todos (
                    user_id, goal_id, title, notes, item_type, bucket, priority,
                    energy_minutes, scheduled_date, remind_at
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                RETURNING id
                """,
                uid,
                gid,
                str(args["title"]).strip()[:220],
                str(args.get("notes") or "").strip()[:1000],
                item_type,
                bucket,
                prio,
                energy,
                sdate,
                rat,
            )
        compensation = {"type": "delete_personal_todo", "todoId": str(tid), "userId": str(uid)}
        result = {"todoId": str(tid), "title": str(args["title"]).strip(), "bucket": bucket}

    elif action_name == "personal_todo_complete":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        tid = UUID(str(args["todoId"]))
        async with pool.acquire() as conn:
            prev_status = await conn.fetchval(
                "SELECT status FROM personal_todos WHERE id = $1 AND user_id = $2", tid, uid
            )
            if not prev_status:
                return {"ok": False, "error": "待办事项不存在"}
            await conn.execute(
                "UPDATE personal_todos SET status = 'done', completed_at = NOW() WHERE id = $1 AND user_id = $2",
                tid,
                uid,
            )
        compensation = {
            "type": "restore_personal_todo_status",
            "todoId": str(tid),
            "userId": str(uid),
            "previousStatus": str(prev_status),
        }
        result = {"todoId": str(tid), "status": "done"}

    elif action_name == "personal_habit_save":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        content_md = str(args.get("contentMd") or args.get("content") or "").strip()
        if len(content_md) < 4:
            return {"ok": False, "error": "习惯内容过短"}
        h_name = str(args.get("name") or content_md[:28]).strip()
        src = str(args.get("source") or "explicit_chat")
        if src not in ("manual", "template", "imported", "explicit_chat", "suggested_accepted"):
            src = "explicit_chat"
        async with pool.acquire() as conn:
            rid = await conn.fetchval(
                """
                INSERT INTO personal_rules (
                    user_id, kind, name, slug, description, content_md,
                    apply_mode, source, priority, enabled
                )
                VALUES ($1, 'habit', $2, '', $3, $4, 'always', $5, 60, TRUE)
                RETURNING id
                """,
                uid,
                h_name[:120],
                "对话中直接记住的个人习惯",
                content_md[:1000],
                src,
            )
        compensation = {"type": "delete_personal_rule", "ruleId": str(rid), "userId": str(uid)}
        result = {"ruleId": str(rid), "name": h_name, "contentMd": content_md}

    elif action_name == "personal_rule_toggle":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "无法确认当前个人账号身份"}
        uid = UUID(ctx.operator_user_id)
        rid = UUID(str(args["ruleId"]))
        enabled = bool(args.get("enabled", True))
        async with pool.acquire() as conn:
            prev_en = await conn.fetchval(
                "SELECT enabled FROM personal_rules WHERE id = $1 AND user_id = $2", rid, uid
            )
            if prev_en is None:
                return {"ok": False, "error": "规则项不存在"}
            await conn.execute(
                "UPDATE personal_rules SET enabled = $3 WHERE id = $1 AND user_id = $2",
                rid,
                uid,
                enabled,
            )
        compensation = {
            "type": "restore_personal_rule_enabled",
            "ruleId": str(rid),
            "userId": str(uid),
            "previousEnabled": bool(prev_en),
        }
        result = {"ruleId": str(rid), "enabled": enabled}

    elif action_name == "lark_cli_exec":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "缺少已登录用户身份，拒绝执行飞书个人隔离写入操作"}
        raw_args = args.get("args")
        raw_cmd = args.get("command")
        argv = normalize_lark_argv(
            args=raw_args if isinstance(raw_args, list) else None,
            command=str(raw_cmd) if raw_cmd else None,
        )
        ok_args, err_msg = validate_lark_cli_args(argv)
        if not ok_args:
            return {"ok": False, "error": err_msg}
        cli_res = await run_lark_cli_subprocess(
            ctx.operator_user_id,
            argv,
            timeout_seconds=args.get("timeoutSeconds"),
        )
        if not cli_res.get("ok"):
            return {"ok": False, "error": cli_res.get("error") or "飞书命令执行失败", "details": cli_res}
        result = cli_res

    elif action_name == "dingtalk_cli_exec":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "缺少已登录用户身份，拒绝执行钉钉个人隔离写入操作"}
        raw_args = args.get("args")
        raw_cmd = args.get("command")
        argv = normalize_dingtalk_argv(
            args=raw_args if isinstance(raw_args, list) else None,
            command=str(raw_cmd) if raw_cmd else None,
        )
        ok_args, err_msg = validate_dingtalk_cli_args(argv, allow_yes=False)
        if not ok_args:
            return {"ok": False, "error": err_msg}
        cli_res = await run_dingtalk_cli_subprocess(
            ctx.operator_user_id,
            argv,
            timeout_seconds=args.get("timeoutSeconds"),
            allow_yes=True,
            auto_inject_yes=True,
        )
        if not cli_res.get("ok"):
            return {"ok": False, "error": cli_res.get("error") or "钉钉命令执行失败", "details": cli_res}
        result = cli_res

    elif action_name == "wecom_cli_exec":
        if not ctx.operator_user_id:
            return {"ok": False, "error": "缺少已登录用户身份，拒绝执行企业微信个人隔离写入操作"}
        raw_args = args.get("args")
        raw_cmd = args.get("command")
        argv = normalize_wecom_argv(
            args=raw_args if isinstance(raw_args, list) else None,
            command=str(raw_cmd) if raw_cmd else None,
        )
        ok_args, err_msg = validate_wecom_cli_args(argv)
        if not ok_args:
            return {"ok": False, "error": err_msg}
        cli_res = await run_wecom_cli_subprocess(
            ctx.operator_user_id,
            argv,
            timeout_seconds=args.get("timeoutSeconds"),
        )
        if not cli_res.get("ok"):
            return {"ok": False, "error": cli_res.get("error") or "企业微信命令执行失败", "details": cli_res}
        result = cli_res

    else:
        return {"ok": False, "error": f"未实现的动作处理器: {action_name}"}

    ledger_meta = await record_action_to_ledger(
        ctx=ctx,
        action_name=action_name,
        args=args,
        result=result,
        compensation=compensation,
        job_id=job_id_for_audit,
        candidate_code=cand_code_for_audit,
    )
    record_item = {
        "action": action_name,
        "label": resolve_action_display_label(action_name, args),
        "result": result,
        **ledger_meta,
    }
    ctx.executed_actions.append(record_item)
    return {"ok": True, **record_item}
