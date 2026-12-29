"""
OmniWork 聊天内嵌交互式办公作品引擎（核心四大件底座、质检门禁、版本栈持久化与局部补丁自愈）：
1. 形态识别与元数据提取：自动识别网页演示幻灯片（slides）、动态看板/滑块测算器（dashboard）、
   交互式 SOP/流程图（sop）、条件分支表单与自动雷达报告（assessment）及通用交互页（general）；
2. 静态安全与可用性门禁：剥离外部不可控 CDN 外链防内网断网白屏、补全基础文档结构与打印分页 CSS、
   强制执行输出 PII 脱敏校验、检测 JS 脚本基础语法完整性；
3. Markdown 代码块精准定位与回写：与前端围栏解析索引严格一致，支持零新建表将多版本快照栈持久化进
   `agent_runs.steps` JSONB 并同步回写 `final_answer`；
4. 外科手术式局部 AI 微调（Search/Replace Patch）与运行期错误自愈（Self-Heal）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import re
import shutil
import subprocess
from typing import Any, Literal

from agents.runtime.guards import scrub_output_pii

logger = logging.getLogger(__name__)

ArtifactKind = Literal["slides", "dashboard", "sop", "assessment", "general"]

MAX_ARTIFACT_VERSIONS = 20

ARTIFACT_KIND_LABELS: dict[ArtifactKind, str] = {
    "slides": "演示幻灯片",
    "dashboard": "动态测算看板",
    "sop": "交互式流程指引",
    "assessment": "智能测评表单",
    "general": "交互办公页面",
}

_META_KIND_RE = re.compile(
    r"""<meta\s+[^>]*name\s*=\s*["']omni-artifact-kind["'][^>]*content\s*=\s*["']([a-zA-Z0-9_-]+)["']""",
    re.IGNORECASE,
)
_META_KIND_REV_RE = re.compile(
    r"""<meta\s+[^>]*content\s*=\s*["']([a-zA-Z0-9_-]+)["'][^>]*name\s*=\s*["']omni-artifact-kind["']""",
    re.IGNORECASE,
)
_TITLE_TAG_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_H1_TAG_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_STRIP_RE = re.compile(r"<[^>]+>")

# 拦截外部脚本与样式 CDN（离线单文件与企业内网必须 100% 自包含，杜绝外链白屏与外联泄漏）
_EXTERNAL_SCRIPT_TAG_RE = re.compile(
    r"""<script\b[^>]*\bsrc\s*=\s*["']\s*(?:https?:)?//[^"']+["'][^>]*>\s*</script>""",
    re.IGNORECASE | re.DOTALL,
)
_EXTERNAL_LINK_CSS_RE = re.compile(
    r"""<link\b[^>]*\bhref\s*=\s*["']\s*(?:https?:)?//[^"']+["'][^>]*>""",
    re.IGNORECASE,
)
_EXTERNAL_CSS_IMPORT_RE = re.compile(
    r"""@import\s+(?:url\(\s*)?["']?\s*(?:https?:)?//[^"')\s;]+["']?\s*\)?\s*;?""",
    re.IGNORECASE,
)

# 注入至生成页面头部的安全打印与排版兜底样式（不覆盖作者自有样式，仅确保数字对齐与打印防截断）
_PRINT_AND_BASE_STYLE = """<style id="omni-base-guard">
@media print {
  * { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
  [data-omni-no-print], .no-print, .omni-controls, .slide-nav, .slide-controls, .presenter-notes-panel { display: none !important; }
  section, .card, .panel, .chart-card, .kpi-card, .report-card, figure, svg, table { break-inside: avoid; page-break-inside: avoid; }
  .omni-slide, [data-slide] {
    display: flex !important;
    position: relative !important;
    opacity: 1 !important;
    visibility: visible !important;
    transform: none !important;
    width: 100% !important;
    min-height: 170mm !important;
    break-after: page;
    page-break-after: always;
    box-shadow: none !important;
  }
  .omni-slide:last-of-type, [data-slide]:last-of-type { break-after: auto; page-break-after: auto; }
}
</style>"""

INTERACTIVE_OFFICE_ARTIFACT_PROMPT = (
    "\n【交互式办公作品生成规范（核心四大件高可用标准）】\n"
    "当用户要求制作汇报演示幻灯片、动态数据看板/滑块测算器、交互式 SOP/流程图、条件分支测评表单/雷达报告，或将已上传文档/表格升维为可交互页面时，请直接输出完整的单个 ```html ... ``` 代码块，并严格遵守以下质量底线：\n"
    "1. 数据先行、严禁心算：若上下文存在已上传附件（Excel/CSV/Word/PDF）或需引用公司制度，必须先调用对应工具获取精确统计数字与原文要点，再以真实数字写入页面，禁止编造数据。\n"
    "2. 100% 离线单文件自包含（零外部 CDN）：严禁引入任何外部 `<script src=\"https://...\">`、`<link href=\"https://...\">` 或 `@import url(https://...)`（如 unpkg、jsdelivr、cdn.tailwindcss.com、Google Fonts），所有样式、原生 SVG 图表与原生 ES6 JavaScript 必须完整内联在单个 HTML 中，确保拔掉网线也能双击秒开。\n"
    "3. 纸面商务美学（克制清晰、零 Emoji）：\n"
    "   - 统一采用清爽企业浅色纸面风（背景 `#ffffff`/`#f8f9fa`，主文字 `#18181b`，次级文字 `#52525b`，细边框 `#e4e5e9`，主强调色 `#18181b` 或 `#2563eb`），禁止使用刺眼蓝紫霓虹渐变、多余花哨动效与任何 Emoji 表情符号；\n"
    "   - 所有数值指标、金额、百分比必须加 `font-variant-numeric: tabular-nums` 防止拖动滑块时数字抖动；\n"
    "   - `<head>` 中务必写上准确的中文业务 `<title>作品标题</title>` 以及 `<meta name=\"omni-artifact-kind\" content=\"slides|dashboard|sop|assessment\">`。\n"
    "4. 四大形态专属交互契约：\n"
    "   - 演示幻灯片（`slides`）：每页使用 `<section class=\"omni-slide\" data-slide=\"1\" data-notes=\"该页口语化演讲提词要点...\">`（5~8 页为宜），采用 `16:9` 清晰留白构图，内建翻页按钮、页码进度与键盘 `ArrowLeft/ArrowRight/Space` 翻页（避免纯大段文字堆砌，用指标卡/对比栏/原生 SVG 示意图表达）；\n"
    "   - 动态看板/滑块测算器（`dashboard`）：提供真实可拖动的 `<input type=\"range\">`/筛选下拉与「重置初始参数」按钮，参数变动立即联动重算 KPI 卡片与原生 SVG 柱状/折线/环形图（支持悬停看数值），做好除零与边界保护；\n"
    "   - 交互式 SOP/流程图（`sop`）：顶部提供实时关键词搜索过滤框、点击阶段展开详情说明、`<input type=\"checkbox\">` 勾选联动顶部完成率进度条，分支节点支持点击高亮对应处置路径；\n"
    "   - 分支表单与雷达报告（`assessment`）：根据前置选项动态显隐后续分支问题，提交后立即基于确定性公式计算多维得分并绘制清晰标注分值的原生 SVG 雷达图与分档改进建议（打印时隐藏答题表单只留干净评估报告）。\n"
    "5. 完整闭合与零报错：脚本使用 `DOMContentLoaded` 或放于 `</body>` 前，所有 DOM 查询做好空值判空，状态保存在内存变量中（严禁调用 `localStorage` / `sessionStorage` / `document.cookie` 以适配无同源安全沙盒），严禁遗留截断代码或占位注释（如 `// TODO`、`...其余省略`）。\n"
    "6. 极简思考、拒绝重复草稿：若当前模型开启思考过程，思考内容只列 3~6 行简洁结构提纲（绝不要在思考链中预先编写 HTML/CSS/JS 代码草稿！），将全部输出篇幅留给最终正文，一次性完整输出可运行代码直到 `</html>` 与闭合代码块标记。\n"
)


@dataclass
class ArtifactBlockSpan:
    """Markdown 正文中定位到的单个 HTML/SVG 围栏代码块区间。"""

    index: int
    lang: str
    code: str
    start_line: int
    end_line: int  # 闭围栏所在行（若未闭合则为最后一行索引）
    closed: bool
    fence_mark: str = "```"


@dataclass
class ArtifactValidationReport:
    """交互式作品静态安全与可用性预检结果。"""

    ok: bool
    kind: ArtifactKind
    title: str
    sanitized_html: str
    stripped_external_urls: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    slide_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "kind": self.kind,
            "kindLabel": ARTIFACT_KIND_LABELS.get(self.kind, "交互办公页面"),
            "title": self.title,
            "strippedExternalCount": len(self.stripped_external_urls),
            "warnings": self.warnings,
            "issues": self.issues,
            "slideCount": self.slide_count,
        }


def detect_artifact_kind(html: str) -> ArtifactKind:
    """根据显式 meta 标记或结构特征识别交互办公作品所属形态。"""
    src = html or ""
    m = _META_KIND_RE.search(src) or _META_KIND_REV_RE.search(src)
    if m:
        val = m.group(1).strip().lower()
        if val in ("slides", "slide", "deck", "ppt"):
            return "slides"
        if val in ("dashboard", "calculator", "calc", "kpi"):
            return "dashboard"
        if val in ("sop", "workflow", "checklist", "decision", "gantt"):
            return "sop"
        if val in ("assessment", "form", "radar", "quiz", "survey"):
            return "assessment"

    lower = src.lower()
    slide_hits = len(re.findall(r'class\s*=\s*["\'][^"\']*\b(?:omni-slide|slide)\b|data-slide\s*=', lower))
    if slide_hits >= 2 or "data-notes=" in lower:
        return "slides"

    has_range = 'type="range"' in lower or "type='range'" in lower
    has_checkbox = 'type="checkbox"' in lower or "type='checkbox'" in lower
    has_radio = 'type="radio"' in lower or "type='radio'" in lower

    if ("雷达" in src or "radar" in lower) and (has_radio or "<form" in lower or "测评" in src or "诊断" in src):
        return "assessment"
    if has_range or any(k in src for k in ("测算器", "滑块", "报价测算", "实时测算", "交互看板", "毛利率")):
        return "dashboard"
    if has_checkbox and any(k in src for k in ("SOP", "sop", "流程", "步骤", "清单", "排查", "决策树", "指引")):
        return "sop"
    if (has_radio or "<form" in lower) and any(k in src for k in ("评估报告", "诊断报告", "测评", "分支", "得分")):
        return "assessment"
    return "general"


def count_slides(html: str) -> int:
    """统计幻灯片作品中的页数。"""
    if not html:
        return 0
    hits = re.findall(r"<(?:section|div|article)\b[^>]*(?:\bdata-slide\s*=|\bclass\s*=\s*[\"'][^\"']*\bomni-slide\b)", html, re.IGNORECASE)
    if hits:
        return len(hits)
    fallback = re.findall(r"<section\b[^>]*\bclass\s*=\s*[\"'][^\"']*\bslide\b", html, re.IGNORECASE)
    return len(fallback)


def extract_artifact_title(html: str, fallback: str = "交互办公作品") -> str:
    """提取作品的干净中文业务标题（用于气泡卡片标题与离线下载文件名）。"""
    src = html or ""
    raw = ""
    m_title = _TITLE_TAG_RE.search(src)
    if m_title:
        raw = m_title.group(1)
    if not raw.strip():
        m_h1 = _H1_TAG_RE.search(src)
        if m_h1:
            raw = _HTML_TAG_STRIP_RE.sub("", m_h1.group(1))
    cleaned = " ".join(raw.split()).strip()
    # 移除常见无意义工程默认标题
    if cleaned.lower() in ("", "document", "untitled", "index", "html", "page", "app"):
        kind = detect_artifact_kind(src)
        return ARTIFACT_KIND_LABELS.get(kind, fallback)
    return cleaned[:48]


_NODE_BIN: str | None = shutil.which("node")


def _check_js_syntax_with_node(scripts: list[str]) -> list[str] | None:
    """
    若宿主环境安装有 Node.js，利用 `vm.Script` 对所有内联 JS 做零执行纯编译期语法检查（<40ms），
    100% 精准检出 SyntaxError / Unexpected token / Unterminated string；无 Node 时返回 None 回退 Python 词法检查。
    """
    if not _NODE_BIN or not scripts:
        return None
    checker_js = (
        "const vm = require('node:vm');"
        "let raw = '';"
        "process.stdin.setEncoding('utf8');"
        "process.stdin.on('data', c => raw += c);"
        "process.stdin.on('end', () => {"
        "  const list = JSON.parse(raw);"
        "  const errs = [];"
        "  list.forEach((code, idx) => {"
        "    try { new vm.Script(code, { filename: 'script_' + (idx + 1) + '.js' }); }"
        "    catch (e) { errs.push('脚本块 #' + (idx + 1) + ' 存在语法错误：' + String(e && e.message ? e.message : e)); }"
        "  });"
        "  process.stdout.write(JSON.stringify(errs));"
        "});"
    )
    try:
        proc = subprocess.run(
            [_NODE_BIN, "-e", checker_js],
            input=json.dumps(scripts, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=3.0,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parsed = json.loads(proc.stdout.strip())
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
    except Exception as exc:
        logger.debug("Node JS syntax check skipped: %s", exc)
    return None


def _check_js_brace_balance(html: str) -> list[str]:
    """对内联 `<script>` 做完整语法与闭合校验，及时发现模型截断、漏闭合或 SyntaxError 导致的页面失效。"""
    issues: list[str] = []

    # 1. 先检查未闭合的 <script> / <style> 标签（防止模型被 max_tokens 截断在脚本或样式中途）
    open_scripts = len(re.findall(r"<script\b", html, re.IGNORECASE))
    close_scripts = len(re.findall(r"</script\s*>", html, re.IGNORECASE))
    if open_scripts > close_scripts:
        issues.append("检测到未闭合的 <script> 标签（输出可能被截断）")

    open_styles = len(re.findall(r"<style\b", html, re.IGNORECASE))
    close_styles = len(re.findall(r"</style\s*>", html, re.IGNORECASE))
    if open_styles > close_styles:
        issues.append("检测到未闭合的 <style> 标签（输出可能被截断）")

    scripts = re.findall(r"<script\b[^>]*>(.*?)</script\s*>", html, re.IGNORECASE | re.DOTALL)
    non_empty_scripts = [s for s in scripts if s.strip()]

    # 2. 优先走 Node vm.Script 精确语法编译检查（零执行，只做静态语法树编译）
    node_errs = _check_js_syntax_with_node(non_empty_scripts)
    if node_errs is not None:
        issues.extend(node_errs)
        return issues

    # 3. 无 Node 环境回退纯 Python 括号/字符串词法配对检查
    for idx, code in enumerate(non_empty_scripts, start=1):
        brace_stack: list[str] = []
        in_single = False
        in_double = False
        in_template = False
        in_line_comment = False
        in_block_comment = False
        escaped = False
        pairs = {"}": "{", ")": "(", "]": "["}

        i = 0
        n = len(code)
        while i < n:
            ch = code[i]
            nxt = code[i + 1] if i + 1 < n else ""

            if in_line_comment:
                if ch == "\n":
                    in_line_comment = False
                i += 1
                continue
            if in_block_comment:
                if ch == "*" and nxt == "/":
                    in_block_comment = False
                    i += 2
                    continue
                i += 1
                continue

            if in_single or in_double or in_template:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif in_single and ch == "'":
                    in_single = False
                elif in_double and ch == '"':
                    in_double = False
                elif in_template and ch == "`":
                    in_template = False
                elif (in_single or in_double) and ch == "\n":
                    in_single = False
                    in_double = False
                i += 1
                continue

            if ch == "/" and nxt == "/":
                in_line_comment = True
                i += 2
                continue
            if ch == "/" and nxt == "*":
                in_block_comment = True
                i += 2
                continue
            if ch == "'":
                in_single = True
                i += 1
                continue
            if ch == '"':
                in_double = True
                i += 1
                continue
            if ch == "`":
                in_template = True
                i += 1
                continue

            if ch in "{([":
                brace_stack.append(ch)
            elif ch in "})]":
                if not brace_stack or brace_stack[-1] != pairs[ch]:
                    issues.append(f"脚本块 #{idx} 存在不匹配的闭合符号 '{ch}'")
                    break
                brace_stack.pop()
            i += 1

        if in_template:
            issues.append(f"脚本块 #{idx} 模板字符串反引号未闭合（可能被截断）")
        elif brace_stack:
            issues.append(f"脚本块 #{idx} 存在 {len(brace_stack)} 处未闭合括号（可能被截断）")

    return issues


def sanitize_and_validate_artifact_html(raw_html: str) -> ArtifactValidationReport:
    """
    对 AI 生成或用户编辑的交互办公 HTML 执行静态安全净化与可用性门禁校验：
    1. 强制剥离外部 CDN 脚本与样式链接（杜绝企业内网白屏及外联泄露）；
    2. 补齐缺失的 DOCTYPE / charset / viewport / 闭合标签与打印分页保护样式；
    3. 对正文执行 PII 输出脱敏（不破坏标签结构）；
    4. 校验内联脚本括号闭合完整性与形态元数据识别。
    """
    html = (raw_html or "").strip()
    stripped_urls: list[str] = []
    warnings: list[str] = []
    issues: list[str] = []

    if not html:
        return ArtifactValidationReport(
            ok=False,
            kind="general",
            title="空白交互作品",
            sanitized_html="",
            issues=["HTML 内容为空"],
        )

    # 1. 剥离外部脚本与样式链接，确保 100% 离线自包含与严格 CSP 合规
    def _strip_script(match: re.Match[str]) -> str:
        snippet = match.group(0)
        url_m = re.search(r"""src\s*=\s*["']([^"']+)["']""", snippet, re.IGNORECASE)
        if url_m:
            stripped_urls.append(url_m.group(1).strip())
        return ""

    def _strip_link(match: re.Match[str]) -> str:
        snippet = match.group(0)
        url_m = re.search(r"""href\s*=\s*["']([^"']+)["']""", snippet, re.IGNORECASE)
        if url_m:
            stripped_urls.append(url_m.group(1).strip())
        return ""

    def _strip_import(match: re.Match[str]) -> str:
        stripped_urls.append(match.group(0).strip()[:120])
        return ""

    html = _EXTERNAL_SCRIPT_TAG_RE.sub(_strip_script, html)
    html = _EXTERNAL_LINK_CSS_RE.sub(_strip_link, html)
    html = _EXTERNAL_CSS_IMPORT_RE.sub(_strip_import, html)
    if stripped_urls:
        warnings.append(f"已自动移除 {len(stripped_urls)} 处外部外链依赖，保障企业内网与离线单文件 100% 可用")

    # 2. 若只是 HTML 片段（缺少 <html>），自动包裹完整离线文档骨架
    if not re.search(r"<html\b", html, re.IGNORECASE):
        html = (
            "<!DOCTYPE html>\n"
            '<html lang="zh-CN">\n'
            "<head>\n"
            '  <meta charset="utf-8">\n'
            '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
            "  <title>交互办公作品</title>\n"
            f"  {_PRINT_AND_BASE_STYLE}\n"
            "</head>\n"
            "<body>\n"
            f"{html}\n"
            "</body>\n"
            "</html>"
        )
    else:
        if not re.search(r"<!doctype\s+html", html, re.IGNORECASE):
            html = "<!DOCTYPE html>\n" + html
        if not re.search(r"<meta\s+[^>]*charset", html, re.IGNORECASE):
            if re.search(r"<head\b[^>]*>", html, re.IGNORECASE):
                html = re.sub(
                    r"(<head\b[^>]*>)",
                    r'\1\n  <meta charset="utf-8">',
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )
        if 'id="omni-base-guard"' not in html:
            if re.search(r"</head\s*>", html, re.IGNORECASE):
                html = re.sub(
                    r"(</head\s*>)",
                    f"{_PRINT_AND_BASE_STYLE}\n\\1",
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )
            elif re.search(r"<body\b", html, re.IGNORECASE):
                html = re.sub(
                    r"(<body\b)",
                    f"{_PRINT_AND_BASE_STYLE}\n\\1",
                    html,
                    count=1,
                    flags=re.IGNORECASE,
                )

        # 先检测是否存在未闭合的 <script>/<style>（严禁在截断脚本内部硬拼 </body></html> 把结束标签吞进 JS！）
        has_unclosed_script = len(re.findall(r"<script\b", html, re.IGNORECASE)) > len(
            re.findall(r"</script\s*>", html, re.IGNORECASE)
        )
        has_unclosed_style = len(re.findall(r"<style\b", html, re.IGNORECASE)) > len(
            re.findall(r"</style\s*>", html, re.IGNORECASE)
        )

        # 仅在不存在未闭合脚本/样式块时，才安全补齐缺失的尾部 </body></html> 标签
        if not has_unclosed_script and not has_unclosed_style:
            if not re.search(r"</body\s*>", html, re.IGNORECASE):
                warnings.append("已自动补全缺失的 </body> 结束标签")
                html = html.rstrip() + "\n</body>"
            if not re.search(r"</html\s*>", html, re.IGNORECASE):
                warnings.append("已自动补全缺失的 </html> 结束标签")
                html = html.rstrip() + "\n</html>"

    # 3. 轻量 PII 输出脱敏（跳过 <script>/<style> 避免误改代码标识，仅扫描可见文本与标题）
    html = scrub_output_pii(html)

    # 4. 内联脚本语法配对检查（忽略 application/json 块）
    script_check_src = re.sub(
        r"""<script\b[^>]*type\s*=\s*["']application/json["'][^>]*>.*?</script>""",
        "",
        html,
        flags=re.IGNORECASE | re.DOTALL,
    )
    js_issues = _check_js_brace_balance(script_check_src)
    issues.extend(js_issues)

    kind = detect_artifact_kind(html)
    title = extract_artifact_title(html)
    slides_n = count_slides(html) if kind == "slides" else 0

    return ArtifactValidationReport(
        ok=len(issues) == 0,
        kind=kind,
        title=title,
        sanitized_html=html,
        stripped_external_urls=stripped_urls,
        warnings=warnings,
        issues=issues,
        slide_count=slides_n,
    )


def extract_html_blocks_from_markdown(content: str) -> list[ArtifactBlockSpan]:
    """
    与前端 `CopilotMarkdown` 保持完全一致的围栏代码块扫描规则，
    按出现顺序返回所有 HTML/SVG 代码块（blockIndex 从 0 开始递增）。
    """
    lines = (content or "").splitlines()
    blocks: list[ArtifactBlockSpan] = []
    i = 0
    html_idx = 0
    fence_re = re.compile(r"^(`{3,}|~{3,})\s*([a-zA-Z0-9_+-]*)\s*$")

    while i < len(lines):
        trimmed = lines[i].strip()
        m = fence_re.match(trimmed)
        if not m:
            i += 1
            continue
        fence_mark = m.group(1)
        lang = (m.group(2) or "").lower().strip()
        start_line = i
        i += 1
        code_lines: list[str] = []
        closed = False
        end_line = len(lines) - 1
        while i < len(lines):
            t_cur = lines[i].strip()
            if t_cur.startswith(fence_mark) and len(t_cur) >= len(fence_mark):
                closed = True
                end_line = i
                i += 1
                break
            code_lines.append(lines[i])
            i += 1

        code_text = "\n".join(code_lines)
        is_html = (
            lang in ("html", "htm", "svg")
            or (not lang and bool(re.search(r"<!doctype\s+html|<html[\s>]", code_text, re.IGNORECASE)))
        )
        if is_html:
            blocks.append(
                ArtifactBlockSpan(
                    index=html_idx,
                    lang=lang or "html",
                    code=code_text,
                    start_line=start_line,
                    end_line=end_line,
                    closed=closed,
                    fence_mark=fence_mark,
                )
            )
            html_idx += 1

    return blocks


def sanitize_markdown_html_artifacts(content: str) -> tuple[str, list[dict[str, Any]]]:
    """
    扫描最终回复中的全部 HTML 围栏代码块并统一通过静态安全与离线可用门禁，
    返回净化后的 Markdown 正文及各作品质检摘要列表。
    """
    blocks = extract_html_blocks_from_markdown(content)
    if not blocks:
        return content, []

    lines = content.splitlines()
    reports: list[dict[str, Any]] = []
    # 从后往前替换避免行号偏移
    for blk in reversed(blocks):
        if blk.lang == "svg":
            continue
        rep = sanitize_and_validate_artifact_html(blk.code)
        reports.append({"blockIndex": blk.index, **rep.to_dict()})
        replacement_lines = [
            f"{blk.fence_mark}{blk.lang or 'html'}",
            *rep.sanitized_html.splitlines(),
            blk.fence_mark,
        ]
        lines[blk.start_line : blk.end_line + 1] = replacement_lines

    reports.reverse()
    return "\n".join(lines), reports


def replace_html_block_in_markdown(content: str, block_index: int, new_html: str) -> str:
    """精准替换 Markdown 正文中第 `block_index` 个 HTML 代码块内容，保留其余文字完好无损。"""
    blocks = extract_html_blocks_from_markdown(content)
    target = next((b for b in blocks if b.index == block_index), None)
    if target is None:
        raise ValueError(f"未在当前回复中找到编号为 {block_index} 的交互作品代码块")
    lines = (content or "").splitlines()
    replacement_lines = [
        f"{target.fence_mark}{target.lang or 'html'}",
        *(new_html or "").splitlines(),
        target.fence_mark,
    ]
    lines[target.start_line : target.end_line + 1] = replacement_lines
    return "\n".join(lines)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def extract_artifact_versions_from_steps(raw_steps: Any) -> dict[str, Any]:
    """从 `agent_runs.steps` JSONB 列表中提取多版本快照结构 `{blockIndexStr: {activeVersion, versions}}`。"""
    if not isinstance(raw_steps, list):
        return {}
    for st in reversed(raw_steps):
        if isinstance(st, dict) and st.get("kind") == "artifact_versions":
            blocks = st.get("blocks")
            if isinstance(blocks, dict):
                return blocks
    return {}


def _clone_steps_without_artifact_meta(raw_steps: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_steps, list):
        return []
    return [
        dict(st)
        for st in raw_steps
        if isinstance(st, dict) and st.get("kind") != "artifact_versions"
    ]


def upsert_artifact_version_in_steps(
    raw_steps: Any,
    *,
    block_index: int,
    new_html: str,
    initial_html: str,
    label: str,
    source: Literal["inline_edit", "ai_patch", "self_heal", "switch"],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """
    向 `agent_runs.steps` 写入新版本快照（零建表持久化）：
    - 首次修改时自动保留原始生成版为 `v1`，本次改动递增为 `v2`；
    - 返回 `(更新后的 steps 列表, 当前 block 的版本快照状态)`。
    """
    existing_blocks = json.loads(json.dumps(extract_artifact_versions_from_steps(raw_steps), ensure_ascii=False))
    key = str(block_index)
    entry = existing_blocks.get(key)
    if not isinstance(entry, dict) or not isinstance(entry.get("versions"), list) or not entry["versions"]:
        init_rep = sanitize_and_validate_artifact_html(initial_html)
        entry = {
            "activeVersion": 1,
            "versions": [
                {
                    "version": 1,
                    "label": "初始生成",
                    "source": "initial",
                    "title": init_rep.title,
                    "kind": init_rep.kind,
                    "html": initial_html,
                    "createdAt": _now_iso(),
                }
            ],
        }

    versions: list[dict[str, Any]] = list(entry["versions"])
    next_ver = max((int(v.get("version") or 0) for v in versions), default=0) + 1
    rep = sanitize_and_validate_artifact_html(new_html)
    versions.append(
        {
            "version": next_ver,
            "label": (label or "已更新")[:60],
            "source": source,
            "title": rep.title,
            "kind": rep.kind,
            "html": rep.sanitized_html,
            "createdAt": _now_iso(),
        }
    )
    # 超过上限时保留 v1（初始基线）+ 最新 N-1 个版本
    if len(versions) > MAX_ARTIFACT_VERSIONS:
        versions = [versions[0], *versions[-(MAX_ARTIFACT_VERSIONS - 1) :]]

    block_state = {
        "activeVersion": next_ver,
        "versions": versions,
    }
    existing_blocks[key] = block_state

    clean_steps = _clone_steps_without_artifact_meta(raw_steps)
    clean_steps.append(
        {
            "kind": "artifact_versions",
            "blocks": existing_blocks,
        }
    )
    return clean_steps, block_state


def switch_artifact_version_in_steps(
    raw_steps: Any,
    *,
    block_index: int,
    target_version: int,
) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """切换指定代码块的激活历史版本，返回 `(新 steps, block 状态, 目标版本 HTML)`。"""
    existing_blocks = json.loads(json.dumps(extract_artifact_versions_from_steps(raw_steps), ensure_ascii=False))
    key = str(block_index)
    entry = existing_blocks.get(key)
    if not isinstance(entry, dict) or not isinstance(entry.get("versions"), list):
        raise ValueError("当前作品暂无可切换的历史版本")
    versions: list[dict[str, Any]] = list(entry["versions"])
    hit = next((v for v in versions if int(v.get("version") or 0) == target_version), None)
    if hit is None:
        raise ValueError(f"未找到第 {target_version} 版历史快照")

    block_state = {
        "activeVersion": target_version,
        "versions": versions,
    }
    existing_blocks[key] = block_state
    clean_steps = _clone_steps_without_artifact_meta(raw_steps)
    clean_steps.append(
        {
            "kind": "artifact_versions",
            "blocks": existing_blocks,
        }
    )
    return clean_steps, block_state, str(hit.get("html") or "")


def apply_search_replace_edits(
    source_html: str,
    edits: list[dict[str, str]],
) -> tuple[str, int]:
    """
    执行外科手术式局部精确替换：
    - 优先精确匹配 `target`；若遇换行/首尾空白轻微差异，做行级空白归一化容错匹配；
    - 返回 `(替换后 HTML, 实际命中条数)`。
    """
    updated = source_html
    applied = 0
    for item in edits:
        if not isinstance(item, dict):
            continue
        target = str(item.get("target") or "")
        replacement = str(item.get("replacement") or "")
        if not target.strip():
            continue
        if target in updated:
            updated = updated.replace(target, replacement, 1)
            applied += 1
            continue
        # 容忍首尾空白微差
        trimmed = target.strip()
        if trimmed and trimmed in updated:
            updated = updated.replace(trimmed, replacement.strip(), 1)
            applied += 1
            continue
    return updated, applied


async def patch_artifact_with_llm(
    *,
    current_html: str,
    instruction: str,
    mode: Literal["edit", "heal"] = "edit",
    selected_selector: str | None = None,
    selected_snippet: str | None = None,
    error_message: str | None = None,
) -> dict[str, Any]:
    """
    使用外科手术式局部补丁协议对交互式作品进行极速微调或运行时异常自愈：
    - 优先要求模型输出极简 JSON `{summary, edits: [{target, replacement}]}`（3~5 秒完成，保留其他部分完好无损）；
    - 若局部搜索未命中，支持退回模型输出的 `fullHtml` 或明确提示重试；
    - 所有产物必须经 `sanitize_and_validate_artifact_html` 质量门禁复检。
    """
    from agents.llm_client import call_llm_json_for_artifact_patch

    clean_inst = (instruction or "").strip()
    if mode == "heal":
        sys_prompt = (
            "你是前端沙盒运行异常与截断修复专家。当前交互式 HTML 在无外网沙盒运行时发生语法错误、脚本被截断或交互失效。\n"
            "请精准定位根因并输出严格 JSON：\n"
            '{"summary": "一句简明中文修复说明（不超过24字，禁止技术黑话）", '
            '"edits": [{"target": "原文中精确连续片段", "replacement": "修复后的片段"}]}\n'
            "规则：\n"
            "1. 若是局部语法/空值错误，用最少、最精准的 `edits` 局部替换修复（`target` 必须与原 HTML 逐字匹配）；\n"
            "2. 若原 HTML 末尾脚本被截断（如缺少 `</script>` / 括号未闭合 / 半截函数），请用 `edits` 将末尾截断片段替换为完整补全后的剩余 JS 逻辑与 `</script>\\n</body>\\n</html>`，或直接返回 `fullHtml` 字段输出完整可运行 HTML；\n"
            "3. 严禁引入任何外部 CDN 链接，严禁使用 localStorage/sessionStorage/cookie，保留原有业务数据与纸面视觉风格，确保所有按钮与交互 100% 真实可用。"
        )
        user_prompt = (
            f"【报错或截断诊断】\n{(error_message or clean_inst)[:1000]}\n\n"
            f"【当前完整 HTML】\n```html\n{current_html[:28000]}\n```"
        )
    else:
        sys_prompt = (
            "你是 OmniWork 交互办公作品局部精修助手。用户正在画布中直接点选了页面某个区块并提出微调意见。\n"
            "请严格只修改与用户指令相关的局部内容/样式/图表/交互逻辑，保留页面其余已调好的部分原封不动！\n"
            "请输出严格 JSON：\n"
            '{"summary": "一句简明中文改动说明（如：已将柱状图改为横向排行条形图）", '
            '"edits": [{"target": "原 HTML 中精确连续子串（含足够上下文确保唯一）", "replacement": "修改后的替换内容"}]}\n'
            "规则：\n"
            "1. 尽量使用 1~4 个精准 `edits` 局部替换，速度快且不破坏其他区块；`target` 必须与原 HTML 逐字一致；\n"
            "2. 保持 100% 离线单文件（禁止引入任何外部 CDN），保持浅色纸面企业风、数字 `tabular-nums` 与无 Emoji；\n"
            "3. 仅当改动涉及整体结构重构、无法用局部替换表达时，才返回 `fullHtml` 完整 HTML 字符串。"
        )
        sel_ctx = ""
        if selected_selector or selected_snippet:
            sel_ctx = (
                f"【用户点选的目标区块】\n"
                f"选择器定位：{selected_selector or '未提供'}\n"
                f"区块片段：\n```html\n{(selected_snippet or '')[:2200]}\n```\n\n"
            )
        user_prompt = (
            f"{sel_ctx}【用户微调指令】\n{clean_inst[:1000]}\n\n"
            f"【当前完整 HTML】\n```html\n{current_html[:28000]}\n```"
        )

    parsed = await call_llm_json_for_artifact_patch(sys_prompt, user_prompt)
    if not isinstance(parsed, dict):
        return {
            "ok": False,
            "error": "当前智能精修模型暂不可用，请稍后重试，或直接使用「直接改字」手动修改。",
        }

    summary = str(parsed.get("summary") or ("已完成交互组件自动校准" if mode == "heal" else "已完成局部微调")).strip()[:60]
    edits = parsed.get("edits")
    full_html = parsed.get("fullHtml") or parsed.get("full_html")

    candidate_html = ""
    patch_strategy = "none"

    if isinstance(edits, list) and edits:
        patched, applied_cnt = apply_search_replace_edits(current_html, edits)
        if applied_cnt > 0 and patched != current_html:
            candidate_html = patched
            patch_strategy = f"diff:{applied_cnt}"

    if not candidate_html and isinstance(full_html, str) and len(full_html.strip()) > 80:
        candidate_html = full_html.strip()
        patch_strategy = "full"

    if not candidate_html:
        return {
            "ok": False,
            "error": "未能精准定位到需要调整的区块，请补充更具体的修改要求或点选更外层容器后重试。",
        }

    report = sanitize_and_validate_artifact_html(candidate_html)
    if not report.ok:
        return {
            "ok": False,
            "error": f"自动修复后的页面脚本仍存在结构异常（{'；'.join(report.issues[:2])}），请点击重试校准或重新生成。",
            "validation": report.to_dict(),
        }
    return {
        "ok": True,
        "html": report.sanitized_html,
        "summary": summary,
        "strategy": patch_strategy,
        "validation": report.to_dict(),
    }


def detect_truncated_html_in_markdown(markdown_text: str, finish_reason: str | None = None) -> tuple[bool, str]:
    """
    检测本轮回复中的 HTML 代码块是否发生输出截断（用于触发自动无感续写）：
    1. 存在未闭合的 ```html 代码围栏；
    2. finish_reason == 'length' 且包含 HTML 代码；
    3. 最后一个 HTML 块存在未闭合的 <script> / <style> 或缺少 </html>。
    """
    text = (markdown_text or "").strip()
    if not text:
        return False, ""
    blocks = extract_html_blocks_from_markdown(text)
    if not blocks:
        if finish_reason == "length" and ("<html" in text.lower() or "<!doctype" in text.lower()):
            return True, "finish_reason=length 且 HTML 正文未闭合"
        return False, ""

    last_blk = blocks[-1]
    if last_blk.lang == "svg":
        return (not last_blk.closed), ("SVG 围栏未闭合" if not last_blk.closed else "")
    if not last_blk.closed:
        return True, "HTML 代码块围栏未闭合"
    if finish_reason == "length":
        return True, "finish_reason=length 触发长度截断"

    rep = sanitize_and_validate_artifact_html(last_blk.code)
    if not rep.ok and any("截断" in iss or "未闭合" in iss for iss in rep.issues):
        return True, "；".join(rep.issues[:2])
    return False, ""


async def heal_broken_markdown_artifacts(markdown_text: str) -> tuple[str, list[dict[str, Any]], bool]:
    """
    在最终落盘前对回复中的所有 HTML 交互作品执行强制门禁校验：
    - 若全部通过校验，直接返回净化后的正文；
    - 若任一 HTML 作品检出截断、未闭合 <script> 或 JS 语法错误（report.ok == False），
      自动触发 1 次后端静默自愈修复（mode='heal'），确保交付给用户的作品 100% 语法完整可运行。
    返回 `(最终正文, 各作品校验报告列表, 是否触发了修复或正文变动)`。
    """
    cleaned, reports = sanitize_markdown_html_artifacts(markdown_text)
    if not reports:
        return cleaned, reports, cleaned != markdown_text

    changed = cleaned != markdown_text
    updated_md = cleaned
    final_reports: list[dict[str, Any]] = []

    for rep in reports:
        if rep.get("ok"):
            final_reports.append(rep)
            continue

        blk_idx = int(rep.get("blockIndex", 0))
        issues_txt = "；".join(str(x) for x in (rep.get("issues") or []))
        logger.warning("HTML artifact #%d failed validation gate (%s); attempting auto-heal", blk_idx, issues_txt)
        blocks = extract_html_blocks_from_markdown(updated_md)
        cur_blk = next((b for b in blocks if b.index == blk_idx), None)
        if cur_blk is None:
            final_reports.append(rep)
            continue

        heal_res = await patch_artifact_with_llm(
            current_html=cur_blk.code,
            instruction=f"修复以下静态质检发现的严重问题，补全被截断的脚本并确保所有按钮和交互真实可用：{issues_txt}",
            mode="heal",
            error_message=issues_txt,
        )
        if heal_res.get("ok") and heal_res.get("html"):
            updated_md = replace_html_block_in_markdown(updated_md, blk_idx, str(heal_res["html"]))
            healed_val = dict(heal_res.get("validation") or {})
            final_reports.append({"blockIndex": blk_idx, "healed": True, **healed_val})
            changed = True
            logger.info("HTML artifact #%d auto-healed successfully before persistence", blk_idx)
        else:
            final_reports.append(rep)
            logger.warning("HTML artifact #%d auto-heal failed: %s", blk_idx, heal_res.get("error"))

    return updated_md, final_reports, changed
