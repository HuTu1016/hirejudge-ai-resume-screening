"""
会话界面元数据持久化工具（置顶顺序 + 异步生成/手动重命名标题）：
复用现有 agent_memories 表的保留作用域（零 DDL 变更），按 role_mode 严格隔离，
并在 GET / PUT /api/v1/agent/memories 中全面过滤与保护。
"""

import json
import re
from typing import Any

UI_PINS_SCOPE = "__ui_pins__"
UI_TITLES_SCOPE = "__ui_titles__"
RESERVED_MEMORY_SCOPES: tuple[str, ...] = (UI_PINS_SCOPE, UI_TITLES_SCOPE)

_TRIM_WRAP_RE = re.compile(r"^[\s「」『』《》\"'“”‘’#*\-\d\.、:：]+|[\s「」『』《》\"'“”‘’。！!？?；;，,]+$")


def sanitize_thread_title(raw: str, fallback: str = "未命名会话") -> str:
    """清洗模型生成或用户输入的会话标题，去除多余引号、换行与末尾标点。"""
    cleaned = " ".join((raw or "").replace("\r", " ").replace("\n", " ").split())
    cleaned = _TRIM_WRAP_RE.sub("", cleaned).strip()
    if len(cleaned) < 2:
        cleaned = " ".join((fallback or "未命名会话").split())
    if len(cleaned) > 36:
        cleaned = cleaned[:36].rstrip() + "…"
    return cleaned or "未命名会话"


async def load_pinned_thread_ids(
    conn: Any,
    role_mode: str,
    workspace_id: str | None = None,
) -> list[str]:
    """读取当前视角与工作台下的置顶会话 ID 列表（按置顶先后倒序）。"""
    key = f"pinned_threads:{role_mode}:{workspace_id}" if workspace_id else f"pinned_threads:{role_mode}"
    raw = await conn.fetchval(
        "SELECT mem_value FROM agent_memories WHERE scope = $1 AND mem_key = $2",
        UI_PINS_SCOPE,
        key,
    )
    if not raw and workspace_id == "hiring":
        raw = await conn.fetchval(
            "SELECT mem_value FROM agent_memories WHERE scope = $1 AND mem_key = $2",
            UI_PINS_SCOPE,
            f"pinned_threads:{role_mode}",
        )
    if not raw:
        return []
    try:
        parsed = json.loads(str(raw))
        if isinstance(parsed, list):
            return [str(x) for x in parsed if isinstance(x, str) and x]
    except Exception:
        pass
    return []


async def save_pinned_thread_ids(
    conn: Any,
    role_mode: str,
    thread_ids: list[str],
    workspace_id: str | None = None,
) -> None:
    """持久化当前视角与工作台下的置顶会话 ID 列表。"""
    deduped: list[str] = []
    for tid in thread_ids:
        if tid and tid not in deduped:
            deduped.append(tid)
    key = f"pinned_threads:{role_mode}:{workspace_id}" if workspace_id else f"pinned_threads:{role_mode}"
    await conn.execute(
        """
        INSERT INTO agent_memories (scope, mem_key, mem_value, updated_by)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (scope, mem_key)
        DO UPDATE SET mem_value = EXCLUDED.mem_value, updated_by = EXCLUDED.updated_by, updated_at = NOW()
        """,
        UI_PINS_SCOPE,
        key,
        json.dumps(deduped[:50], ensure_ascii=False),
        role_mode,
    )


async def load_thread_titles(conn: Any, role_mode: str) -> dict[str, dict[str, Any]]:
    """读取当前视角下已保存的会话标题映射：{thread_id: {title, manual}}。"""
    raw = await conn.fetchval(
        "SELECT mem_value FROM agent_memories WHERE scope = $1 AND mem_key = $2",
        UI_TITLES_SCOPE,
        f"thread_titles:{role_mode}",
    )
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
        if isinstance(parsed, dict):
            result: dict[str, dict[str, Any]] = {}
            for k, v in parsed.items():
                if not isinstance(k, str) or not k:
                    continue
                if isinstance(v, dict) and isinstance(v.get("title"), str) and v["title"].strip():
                    result[k] = {"title": v["title"].strip(), "manual": bool(v.get("manual"))}
                elif isinstance(v, str) and v.strip():
                    result[k] = {"title": v.strip(), "manual": False}
            return result
    except Exception:
        pass
    return {}


async def _write_thread_titles(conn: Any, role_mode: str, titles_map: dict[str, dict[str, Any]]) -> None:
    # 最多保留最近 300 条标题映射，防止单条 JSON 无限膨胀
    if len(titles_map) > 300:
        keys = list(titles_map.keys())[-300:]
        titles_map = {k: titles_map[k] for k in keys}
    await conn.execute(
        """
        INSERT INTO agent_memories (scope, mem_key, mem_value, updated_by)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (scope, mem_key)
        DO UPDATE SET mem_value = EXCLUDED.mem_value, updated_by = EXCLUDED.updated_by, updated_at = NOW()
        """,
        UI_TITLES_SCOPE,
        f"thread_titles:{role_mode}",
        json.dumps(titles_map, ensure_ascii=False),
        role_mode,
    )


async def save_thread_title(
    conn: Any,
    role_mode: str,
    thread_id: str,
    title: str,
    *,
    manual: bool,
) -> tuple[bool, str]:
    """
    保存或更新单个会话标题：
    - 当 manual=False（异步模型自动命名）且已有用户手动重命名记录时，尊重用户修改不覆盖；
    - 返回 (是否写入成功, 最终生效标题)。
    """
    titles_map = await load_thread_titles(conn, role_mode)
    existing = titles_map.get(thread_id)
    if not manual and existing and existing.get("manual"):
        return False, str(existing["title"])

    clean = sanitize_thread_title(title, fallback=title)
    titles_map[thread_id] = {"title": clean, "manual": manual}
    await _write_thread_titles(conn, role_mode, titles_map)
    return True, clean


async def delete_thread_title(conn: Any, role_mode: str, thread_id: str) -> None:
    """删除会话时同步移除其自定义/生成标题记录。"""
    titles_map = await load_thread_titles(conn, role_mode)
    if thread_id in titles_map:
        titles_map.pop(thread_id, None)
        await _write_thread_titles(conn, role_mode, titles_map)
