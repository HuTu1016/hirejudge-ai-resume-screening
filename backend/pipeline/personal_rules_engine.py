"""
高瑞杰的工作台 · 个性化 .md 与类 Cursor/Codex Dot 规则引擎：
1. 严格作用域隔离：仅服务 workspace_id='grj' 内部（对话 / 学习工坊 / 待办规划），绝不泄露至通用或招聘工作台；
2. 分层拼装运行时 System Prompt：
   - Layer 1: 个人全局宪章 ME.md（最高约束）
   - Layer 2: 场景规则包 .mdc（always 始终生效 + scene 按场景自动挂载 + manual 手动 @ 召唤）
   - Layer 3: 已记住的个人习惯记忆（Memories）
   - Layer 4: 本轮 / 快捷技能指令（Commands / SKILL.md）
3. 支持双向兼容导入导出（AGENTS.md / .cursorrules / .cursor/rules/*.mdc / .cursor/commands/*.md / .zip）；
4. 提供精选开箱模板库、3 句话向导生成 ME.md 与实时试聊验证能力。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import io
import json
import re
from typing import Any, Literal
from uuid import UUID
import zipfile

from agents.llm_client import call_llm_json, call_llm_with_tools
from db.pool import get_db_pool

PersonalScene = Literal["chat", "study", "todo"]

_MAX_CONSTITUTION_CHARS = 5000
_MAX_TOTAL_RULES_CHARS = 8500
_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9\u4e00-\u9fa5_-]+")

# 开箱精选模板（默认不强启，用户可在「我的规则」一键预览与套用）
STARTER_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "tpl_constitution_growth",
        "kind": "constitution",
        "name": "高效成长个人宪章（ME.md 范本）",
        "slug": "me-growth",
        "description": "强调先给核心结论、底层原理配生活类比、拒绝空话套话与情绪迎合的默认个人宪章。",
        "applyMode": "always",
        "scenes": ["chat", "study", "todo"],
        "aliases": [],
        "contentMd": """# 我的个人宪章（ME.md）

## 我是谁与当前目标
- 我正在持续深耕软件工程、AI 应用架构与高效个人管理，希望把学到的知识快速转化为可复用的实战能力。

## 沟通与输出铁律
1. **结论先行**：任何复杂问题先用 1~2 句给出核心判断，再展开逻辑与细节，禁止长篇铺垫。
2. **反盲从与讲真话**：如果我的想法存在逻辑漏洞、过度设计或前提错误，直接指出反例，不要顺着我说好听的。
3. **讲原理必配三件套**：解释陌生概念时，优先给出「一句话大白话 + 生活类比 + 一个容易踩坑的边界反例」。
4. **保持克制书面表达**：排版清爽，多用短段落与结构化清单，不在正文中堆砌表情符号。

## 行动与排期偏好
- 每天硬核深度工作不超过 3 件，宁可先推进 15 分钟的最小第一步，也不要列出 15 条让人焦虑的大清单。
""",
    },
    {
        "id": "tpl_rule_feynman_coach",
        "kind": "rule",
        "name": "费曼硬核导师（学习场景自动启用）",
        "slug": "feynman-coach",
        "description": "在「学习工坊」自动激活：优先引导你主动复述和迁移，严禁一口气剧透答案制造虚假掌握感。",
        "applyMode": "scene",
        "scenes": ["study"],
        "aliases": [],
        "contentMd": """---
description: 学习工坊专属费曼与迁移教练规则
scenes: study
alwaysApply: false
---
# 费曼硬核导师约束

1. 讲解新知识点时，控制在 300 字以内直击核心机制，随即抛出一个反问检验我是否真懂。
2. 当我提交费曼复述时，重点揪出「偷用未解释术语」和「因果跳跃」，不要只说“总结得不错”。
3. 出举一反三迁移题时，必须改变至少一个核心前提（规模、场景或约束条件），逼我思考本质而不是背原文。
""",
    },
    {
        "id": "tpl_rule_calm_planner",
        "kind": "rule",
        "name": "防过载理性排期官（待办场景自动启用）",
        "slug": "calm-planner",
        "description": "在「待办与目标」自动激活：帮你砍掉低价值杂事，把大计划拆成 15~30 分钟可立即动手的微步骤。",
        "applyMode": "scene",
        "scenes": ["todo"],
        "aliases": [],
        "contentMd": """---
description: 待办规划与防拖延拆解约束
scenes: todo
alwaysApply: false
---
# 防过载理性排期约束

1. 每日「立马要做」最多保留 3~5 件真正推进短期目标的核心任务，其余果断放进「有空要做」或顺延。
2. 遇到含糊的大任务（如“重构项目”“学习分布式”），强制拆成第一个 15 分钟内能直接动手的具体动作。
3. 提醒我优先级时，明确说明“如果不做这件事，对我哪个短期/长期目标有实质影响”。
""",
    },
    {
        "id": "tpl_rule_sharp_reviewer",
        "kind": "rule",
        "name": "反共识深度审稿人（手动 @ 召唤）",
        "slug": "sharp-reviewer",
        "description": "需要挑刺方案、复盘决策或压力测试想法时，在对话输入 @sharp-reviewer 临时套用。",
        "applyMode": "manual",
        "scenes": ["chat", "study"],
        "aliases": [],
        "contentMd": """---
description: 专门用来给方案挑刺、寻找边界盲区的红队视角规则
alwaysApply: false
---
# 反共识审稿人视角

1. 假设当前方案在上线 3 个月后会出事故，从「隐藏前提」「最薄弱环节」「极端边界」「长期维护成本」四个维度逐条拷问。
2. 每指出一个风险，必须同时给出一个可落地的最小验证实验或替代方案，禁止只批判不给解法。
""",
    },
    {
        "id": "tpl_cmd_transfer",
        "kind": "command",
        "name": "举一反三三连击",
        "slug": "举一反三",
        "description": "针对当前概念立即生成「换场景迁移 + 极限反例 + 跨领域类比」三道渐进思考题。",
        "applyMode": "manual",
        "scenes": ["chat", "study"],
        "aliases": ["juyifansan", "transfer", "迁移"],
        "contentMd": """请围绕我刚刚提到的主题或知识点，严格按以下 3 步帮我举一反三：
1. **一句话提纯本质**：剥离外壳，指出它底层到底在解决什么矛盾；
2. **换场景迁移题**：把它迁移到一个全新但常见的工程/工作场景中，出一个需要我思考的实战题（先别给答案）；
3. **前提反转反例**：指出如果某个核心假设失效，套用这个做法为什么会翻车，以及正确破局思路。""",
    },
    {
        "id": "tpl_cmd_feynman",
        "kind": "command",
        "name": "费曼大白话检验",
        "slug": "费曼检验",
        "description": "用大白话检验你对某个概念的真实掌握度，精准找出黑话依赖与逻辑断层。",
        "applyMode": "manual",
        "scenes": ["chat", "study"],
        "aliases": ["feynman", "feiman", "费曼"],
        "contentMd": """请对我下面这段用自己话讲的理解做「费曼严格体检」：
1. 标出我哪些地方偷用了未经解释的专业术语（黑话依赖）；
2. 指出推导链条中缺失或跳跃的一步；
3. 给我 1 个生活化类比帮我彻底打通卡点，并追问我 1 个验证性问题。""",
    },
    {
        "id": "tpl_cmd_breakdown",
        "kind": "command",
        "name": "大任务最小第一步拆解",
        "slug": "拆解大任务",
        "description": "把让人拖延的大计划拆成 3~5 个清晰小步骤，并锁定一个 15 分钟能起步的动作。",
        "applyMode": "manual",
        "scenes": ["chat", "todo"],
        "aliases": ["chaijie", "breakdown", "拆解"],
        "contentMd": """请把我下面这个大任务或模糊想法拆解为可执行行动：
1. 明确最终“做完长什么样”（一句话完成标准）；
2. 拆出 3~5 个按先后顺序推进的子步骤，每步标注预估耗时；
3. 单独高亮「今天只需 15 分钟就能直接动手的最小第一步」，帮我立刻破冰。""",
    },
    {
        "id": "tpl_cmd_review",
        "kind": "command",
        "name": "高效行动周复盘",
        "slug": "周复盘",
        "description": "结合你近期的待办完成与目标推进情况，输出不灌鸡汤的高质量复盘与下周微调建议。",
        "applyMode": "manual",
        "scenes": ["chat", "todo"],
        "aliases": ["fupan", "weekly", "复盘"],
        "contentMd": """请帮我做一次克制务实的周期复盘，按以下 4 块输出：
1. **核心成果**：真正推进了短期/长期目标的关键进展（最多 3 条）；
2. **卡点诊断**：反复顺延或耗时低效的根因是什么；
3. **习惯沉淀**：有没有一条值得固化进我个人规则的新经验；
4. **下周期聚焦**：下周最值得优先押注的 3 件硬核事。""",
    },
)


@dataclass
class AssembledPersonalContext:
    """运行态拼装完成的高瑞杰工作台个性化约束上下文。"""

    prompt_block: str
    active_badges: list[dict[str, Any]] = field(default_factory=list)
    constitution_enabled: bool = False
    active_rule_count: int = 0
    active_habit_count: int = 0
    active_command_name: str | None = None
    total_chars: int = 0

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "constitutionEnabled": self.constitution_enabled,
            "activeRuleCount": self.active_rule_count,
            "activeHabitCount": self.active_habit_count,
            "activeCommandName": self.active_command_name,
            "totalChars": self.total_chars,
            "badges": self.active_badges,
        }


def sanitize_rule_slug(raw: str, fallback: str = "rule") -> str:
    cleaned = _SAFE_SLUG_RE.sub("-", (raw or "").strip()).strip("-").lower()
    return (cleaned[:64] or fallback)


def _parse_jsonb_field(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return val


async def ensure_personal_profile(conn: Any, user_id: UUID) -> dict[str, Any]:
    """确保当前用户存在 personal_profiles 档案行（幂等初始化）。"""
    row = await conn.fetchrow(
        """
        INSERT INTO personal_profiles (user_id)
        VALUES ($1)
        ON CONFLICT (user_id) DO NOTHING
        RETURNING user_id, constitution_md, constitution_enabled, version, version_history, prefs, updated_at
        """,
        user_id,
    )
    if row is None:
        row = await conn.fetchrow(
            """
            SELECT user_id, constitution_md, constitution_enabled, version, version_history, prefs, updated_at
            FROM personal_profiles
            WHERE user_id = $1
            """,
            user_id,
        )
    return {
        "userId": str(row["user_id"]),
        "constitutionMd": str(row["constitution_md"] or ""),
        "constitutionEnabled": bool(row["constitution_enabled"]),
        "version": int(row["version"] or 1),
        "versionHistory": _parse_jsonb_field(row["version_history"], []),
        "prefs": _parse_jsonb_field(
            row["prefs"],
            {"dailyOverloadLimit": 5, "defaultFocusMinutes": 25, "desktopNotifyEnabled": False},
        ),
        "updatedAt": row["updated_at"].isoformat() if row["updated_at"] else datetime.now(timezone.utc).isoformat(),
    }


async def assemble_personal_prompt_context(
    user_id: UUID,
    *,
    scene: PersonalScene = "chat",
    manual_rule_slugs: list[str] | None = None,
    command_slug: str | None = None,
) -> AssembledPersonalContext:
    """
    运行时拼装高瑞杰工作台生效中的个性化约束（严格只读取指定 user_id 的私有数据）：
    - Layer 1: ME.md 个人全局宪章
    - Layer 2: 命中的场景规则包（always + 匹配 scene + 手动 @slug）
    - Layer 3: 已记住的个人习惯记忆（enabled=TRUE）
    - Layer 4: 命中的 / 快捷指令正文
    """
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        profile = await ensure_personal_profile(conn, user_id)
        rows = await conn.fetch(
            """
            SELECT id::text AS id, kind, name, slug, description, content_md,
                   apply_mode, scenes, aliases, priority
            FROM personal_rules
            WHERE user_id = $1 AND enabled = TRUE
            ORDER BY priority DESC, updated_at DESC
            LIMIT 80
            """,
            user_id,
        )

    manual_set = {s.strip().lower() for s in (manual_rule_slugs or []) if str(s or "").strip()}
    cmd_target = (command_slug or "").strip().lstrip("/").lower()

    sections: list[str] = []
    badges: list[dict[str, Any]] = []
    used_chars = 0

    # Layer 1: ME.md 个人全局宪章
    const_text = profile["constitutionMd"].strip()
    const_active = bool(profile["constitutionEnabled"] and const_text)
    if const_active:
        clipped = const_text[:_MAX_CONSTITUTION_CHARS]
        sections.append(f"【个人全局宪章 ME.md（最高行为约束，必须严格遵守）】\n{clipped}")
        used_chars += len(clipped)
        badges.append(
            {
                "id": "constitution",
                "kind": "constitution",
                "name": "个人宪章 ME.md",
                "mode": "always",
                "version": profile["version"],
            }
        )

    # Layer 2: 场景规则包（kind='rule'）
    matched_rules: list[dict[str, Any]] = []
    habits: list[dict[str, Any]] = []
    matched_command: dict[str, Any] | None = None

    for r in rows:
        kind = str(r["kind"])
        if kind == "rule":
            mode = str(r["apply_mode"] or "always")
            r_scenes = [str(s).lower() for s in (r["scenes"] or [])]
            slug_l = str(r["slug"] or "").lower()
            name_l = str(r["name"] or "").lower()
            is_hit = (
                mode == "always"
                or (mode == "scene" and (scene in r_scenes or not r_scenes))
                or (slug_l and slug_l in manual_set)
                or (name_l and name_l in manual_set)
            )
            if is_hit:
                matched_rules.append(
                    {
                        "id": r["id"],
                        "name": str(r["name"]),
                        "slug": str(r["slug"] or ""),
                        "mode": mode,
                        "content": str(r["content_md"] or "").strip(),
                    }
                )
        elif kind == "habit":
            txt = str(r["content_md"] or "").strip()
            if txt:
                habits.append({"id": r["id"], "name": str(r["name"]), "content": txt})
        elif kind == "command" and cmd_target and matched_command is None:
            slug_l = str(r["slug"] or "").lower()
            name_l = str(r["name"] or "").lower()
            aliases_l = [str(a).lower() for a in (r["aliases"] or [])]
            if cmd_target in (slug_l, name_l) or cmd_target in aliases_l:
                matched_command = {
                    "id": r["id"],
                    "name": str(r["name"]),
                    "slug": str(r["slug"] or ""),
                    "content": str(r["content_md"] or "").strip(),
                }

    if matched_rules:
        rule_blocks: list[str] = []
        for rule in matched_rules:
            remain = _MAX_TOTAL_RULES_CHARS - used_chars
            if remain < 120:
                break
            body = rule["content"][: min(1600, remain)]
            rule_blocks.append(f"### 规则：{rule['name']}\n{body}")
            used_chars += len(body)
            badges.append(
                {
                    "id": rule["id"],
                    "kind": "rule",
                    "name": rule["name"],
                    "slug": rule["slug"],
                    "mode": rule["mode"],
                }
            )
        if rule_blocks:
            sections.append("【当前场景自动/点名生效的专项规则包】\n" + "\n\n".join(rule_blocks))

    # Layer 3: 个人习惯记忆（Memories）
    if habits and (_MAX_TOTAL_RULES_CHARS - used_chars) > 80:
        habit_lines: list[str] = []
        for h in habits[:25]:
            line = f"- {h['content'][:220]}"
            if used_chars + len(line) > _MAX_TOTAL_RULES_CHARS:
                break
            habit_lines.append(line)
            used_chars += len(line)
        if habit_lines:
            sections.append("【已记住的高瑞杰个人习惯偏好】\n" + "\n".join(habit_lines))
            badges.append(
                {
                    "id": "habits",
                    "kind": "habit_group",
                    "name": f"{len(habit_lines)} 条个人习惯",
                    "count": len(habit_lines),
                }
            )

    # Layer 4: 本轮 / 快捷技能指令
    active_cmd_name: str | None = None
    if matched_command is not None and matched_command["content"]:
        active_cmd_name = matched_command["name"]
        cmd_body = matched_command["content"][:1800]
        sections.append(f"【本轮主动触发的快捷技能：/{matched_command['slug'] or matched_command['name']}】\n{cmd_body}")
        used_chars += len(cmd_body)
        badges.append(
            {
                "id": matched_command["id"],
                "kind": "command",
                "name": f"/{matched_command['slug'] or matched_command['name']}",
                "mode": "manual",
            }
        )

    prompt_block = "\n\n".join(sections)
    return AssembledPersonalContext(
        prompt_block=prompt_block,
        active_badges=badges,
        constitution_enabled=const_active,
        active_rule_count=len([b for b in badges if b["kind"] == "rule"]),
        active_habit_count=len(habits),
        active_command_name=active_cmd_name,
        total_chars=len(prompt_block),
    )


def _parse_simple_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    """轻量解析 .mdc / SKILL.md 顶部 YAML frontmatter（零外部 YAML 依赖）。"""
    text = (raw_text or "").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text.strip()
    end_idx = text.find("\n---\n", 4)
    if end_idx == -1:
        end_idx = text.find("\n---", 4)
        if end_idx == -1:
            return {}, text.strip()
        fm_raw = text[4:end_idx]
        body = text[end_idx + 4 :].strip()
    else:
        fm_raw = text[4:end_idx]
        body = text[end_idx + 5 :].strip()

    meta: dict[str, Any] = {}
    for line in fm_raw.splitlines():
        line_s = line.strip()
        if not line_s or line_s.startswith("#") or ":" not in line_s:
            continue
        k, v = line_s.split(":", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if val.lower() in ("true", "yes"):
            meta[key] = True
        elif val.lower() in ("false", "no"):
            meta[key] = False
        elif val.startswith("[") and val.endswith("]"):
            items = [x.strip().strip('"').strip("'") for x in val[1:-1].split(",") if x.strip()]
            meta[key] = items
        else:
            meta[key] = val
    return meta, body


def parse_imported_dot_file(filename: str, raw_text: str) -> dict[str, Any]:
    """
    智能解析拖入的 AGENTS.md / ME.md / .cursorrules / *.mdc / SKILL.md 文件：
    自动识别目标类型（constitution / rule / command）、生效模式与场景标签。
    """
    fname = (filename or "custom-rule.md").strip()
    base = fname.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    lower = base.lower()
    stem = re.sub(r"\.(mdc|md|txt)$", "", base, flags=re.IGNORECASE)
    if lower == ".cursorrules":
        stem = "cursorrules"

    meta, body = _parse_simple_frontmatter(raw_text)
    full_body = body or raw_text.strip()

    # 识别类型
    if lower in ("agents.md", "me.md", "soul.md", "claude.md") or str(meta.get("kind", "")).lower() == "constitution":
        target_kind = "constitution"
    elif lower == "skill.md" or str(meta.get("kind", "")).lower() == "command" or "commands/" in fname.lower():
        target_kind = "command"
    else:
        target_kind = "rule"

    # 解析名称
    heading_match = re.search(r"^#\s+(.+)$", full_body, re.MULTILINE)
    inferred_name = str(meta.get("name") or (heading_match.group(1).strip() if heading_match else stem))[:100]
    slug = sanitize_rule_slug(str(meta.get("slug") or meta.get("name") or stem), fallback="imported-rule")
    description = str(meta.get("description") or f"从 {base} 导入的个人规则")[:280]

    # 解析生效模式与场景
    raw_scenes = meta.get("scenes")
    scenes: list[str] = []
    if isinstance(raw_scenes, list):
        scenes = [s.lower() for s in raw_scenes if s.lower() in ("chat", "study", "todo")]
    elif isinstance(raw_scenes, str) and raw_scenes.strip():
        scenes = [
            s.strip().lower()
            for s in re.split(r"[,，\s]+", raw_scenes)
            if s.strip().lower() in ("chat", "study", "todo")
        ]

    always_apply = meta.get("alwaysApply")
    if lower == ".cursorrules" or always_apply is True:
        apply_mode = "always"
    elif scenes:
        apply_mode = "scene"
    elif always_apply is False:
        apply_mode = "manual"
    else:
        apply_mode = "always"

    raw_aliases = meta.get("aliases")
    aliases: list[str] = []
    if isinstance(raw_aliases, list):
        aliases = [str(a).strip() for a in raw_aliases if str(a).strip()][:8]
    elif isinstance(raw_aliases, str) and raw_aliases.strip():
        aliases = [a.strip() for a in re.split(r"[,，\s]+", raw_aliases) if a.strip()][:8]

    return {
        "targetKind": target_kind,
        "name": inferred_name,
        "slug": slug,
        "description": description,
        "applyMode": apply_mode,
        "scenes": scenes,
        "aliases": aliases,
        "contentMd": full_body,
    }


async def export_personal_dot_zip(user_id: UUID) -> bytes:
    """将个人宪章、场景规则包、快捷技能与习惯打包为标准 Cursor/Codex 兼容 .zip 压缩包。"""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        profile = await ensure_personal_profile(conn, user_id)
        rows = await conn.fetch(
            """
            SELECT kind, name, slug, description, content_md, apply_mode, scenes, aliases, enabled, priority
            FROM personal_rules
            WHERE user_id = $1
            ORDER BY kind, priority DESC, updated_at DESC
            """,
            user_id,
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        me_md = profile["constitutionMd"].strip() or "# 个人宪章（ME.md）\n\n尚未填写内容。\n"
        zf.writestr("AGENTS.md", me_md + "\n")
        zf.writestr("ME.md", me_md + "\n")

        habit_lines: list[str] = ["# 个人习惯记忆（Memories）", ""]
        for idx, r in enumerate(rows, start=1):
            kind = str(r["kind"])
            slug = sanitize_rule_slug(str(r["slug"] or r["name"]), fallback=f"item-{idx}")
            desc = str(r["description"] or r["name"]).replace("\n", " ")
            body = str(r["content_md"] or "").strip()
            if kind == "rule":
                always_val = "true" if r["apply_mode"] == "always" else "false"
                scenes_val = ", ".join(r["scenes"] or [])
                mdc = (
                    f"---\n"
                    f'name: "{str(r["name"]).replace(chr(34), "")}"\n'
                    f'description: "{desc.replace(chr(34), "")}"\n'
                    f"alwaysApply: {always_val}\n"
                    f"scenes: [{scenes_val}]\n"
                    f"enabled: {'true' if r['enabled'] else 'false'}\n"
                    f"---\n\n{body}\n"
                )
                zf.writestr(f".cursor/rules/{slug}.mdc", mdc)
            elif kind == "command":
                aliases_val = ", ".join(r["aliases"] or [])
                cmd_md = (
                    f"---\n"
                    f'name: "{str(r["name"]).replace(chr(34), "")}"\n'
                    f'description: "{desc.replace(chr(34), "")}"\n'
                    f"aliases: [{aliases_val}]\n"
                    f"---\n\n{body}\n"
                )
                zf.writestr(f".cursor/commands/{slug}.md", cmd_md)
            elif kind == "habit":
                mark = "启用" if r["enabled"] else "暂停"
                habit_lines.append(f"- [{mark}] {body}")

        zf.writestr("habits.md", "\n".join(habit_lines) + "\n")

    return buf.getvalue()


async def generate_constitution_draft(
    *,
    role_background: str,
    communication_style: str,
    taboos_and_goals: str,
) -> str:
    """3 句话向导：让大模型将自然语言诉求整理为清晰、可直接生效的个性化 ME.md 宪章。"""
    sys_prompt = (
        "你是一位擅长编写 Codex AGENTS.md 与 Cursor Rules 的个人效率架构师。"
        "请根据用户提供的 3 项简短自述，生成一份简洁、可执行、无空话的中文个人宪章 Markdown（ME.md）。"
        "输出严格 JSON：{\"constitutionMd\": \"完整的 Markdown 正文\"}。严禁使用表情符号。"
    )
    user_prompt = (
        f"1. 我的身份与背景：{role_background.strip()}\n"
        f"2. 我最喜欢的 AI 协作与表达风格：{communication_style.strip()}\n"
        f"3. 我的沟通雷区与当前成长目标：{taboos_and_goals.strip()}\n"
        "请生成结构化 ME.md（包含：个人定位、沟通与输出约束、学习与举一反三偏好、待办排期底线、明确禁止项），总长控制在 400~800 字。"
    )
    try:
        parsed = await call_llm_json(sys_prompt, user_prompt, timeout_seconds=25.0)
        if parsed and isinstance(parsed.get("constitutionMd"), str) and len(parsed["constitutionMd"].strip()) > 30:
            return parsed["constitutionMd"].strip()
    except Exception:
        pass

    return (
        "# 我的个人宪章（ME.md）\n\n"
        "## 个人背景与定位\n"
        f"- {role_background.strip() or '持续成长的实战型学习者与创作者'}\n\n"
        "## 沟通与输出约束\n"
        f"- 风格要求：{communication_style.strip() or '结论先行、结构清晰、少废话，复杂概念配通俗类比与边界反例。'}\n"
        "- 如我的前提或想法存在明显漏洞，请直接指出反例，不要顺从敷衍。\n\n"
        "## 雷区与行动目标\n"
        f"- 明确雷区与目标：{taboos_and_goals.strip() or '拒绝空洞鸡汤和冗长铺垫，优先推进高价值的短期/长期目标。'}\n"
        "- 规划行动时每次聚焦不超过 3~5 件核心事项，大任务先拆出 15 分钟最小起步动作。\n"
    )


async def preview_chat_with_constitution(
    *,
    user_id: UUID,
    draft_constitution_md: str,
    test_prompt: str,
    scene: PersonalScene = "chat",
) -> dict[str, Any]:
    """实时试聊验证舱：用未保存或当前编辑中的 ME.md 草稿直接试跑一轮问答，所见即所得。"""
    assembled = await assemble_personal_prompt_context(user_id, scene=scene)
    clean_draft = (draft_constitution_md or "").strip()[:_MAX_CONSTITUTION_CHARS]

    blocks: list[str] = [
        "你是「高瑞杰的工作台」的个人 AI 搭档。请严格遵守以下个人宪章与规则来回答用户的测试提问，严禁使用表情符号。"
    ]
    if clean_draft:
        blocks.append(f"【当前试运行的个人宪章 ME.md 草稿（最高约束）】\n{clean_draft}")
    # 保留其他启用规则和习惯（剔除旧宪章段落避免冲突）
    if assembled.prompt_block and not assembled.constitution_enabled:
        blocks.append(assembled.prompt_block)
    elif assembled.prompt_block and "【当前场景" in assembled.prompt_block:
        idx = assembled.prompt_block.find("【当前场景")
        blocks.append(assembled.prompt_block[idx:])
    elif assembled.prompt_block and "【已记住的高瑞杰" in assembled.prompt_block:
        idx = assembled.prompt_block.find("【已记住的高瑞杰")
        blocks.append(assembled.prompt_block[idx:])

    messages = [
        {"role": "system", "content": "\n\n".join(blocks)},
        {"role": "user", "content": test_prompt.strip()},
    ]
    try:
        res = await call_llm_with_tools(messages=messages, tools=[], temperature=0.2, max_tokens=900)
        if res is not None:
            slot_id, turn = res
            return {
                "reply": (turn.content or "").strip() or "已完成试运行，未返回正文内容。",
                "modelSlot": slot_id,
                "usedDraftChars": len(clean_draft),
                "degraded": False,
            }
    except Exception:
        pass

    return {
        "reply": (
            f"【离线模拟预览】已载入你的 ME.md 草稿（共 {len(clean_draft)} 字）。\n\n"
            f"针对你的测试提问「{test_prompt.strip()[:80]}」，正式配置好大模型 API 密钥后，AI 将严格按该宪章的语气、结构与约束输出回答。"
        ),
        "modelSlot": "offline/preview",
        "usedDraftChars": len(clean_draft),
        "degraded": True,
    }
