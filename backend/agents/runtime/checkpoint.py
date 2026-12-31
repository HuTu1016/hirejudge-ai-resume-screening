"""
LangGraph 持久化检查点管理器（AsyncPostgresSaver over psycopg_pool + 优雅降级）：
- Windows / Linux 在 SelectorEventLoop 下启用官方 AsyncPostgresSaver，跨进程持久化 interrupt 断点；
- 若使用未带 --loop 的旧命令运行在 ProactorEventLoop 或数据库不可达，自动降级为进程内 MemorySaver 并在 /health 如实报告。
"""

import asyncio
import logging
import sys
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver

from core.config import get_settings

logger = logging.getLogger(__name__)

_pg_pool: Any | None = None
_saver: BaseCheckpointSaver | None = None
_saver_loop: asyncio.AbstractEventLoop | None = None
_saver_backend: str = "uninitialized"
_saver_error: str | None = None


def _is_proactor_loop() -> bool:
    if sys.platform != "win32":
        return False
    try:
        loop = asyncio.get_running_loop()
        return isinstance(loop, asyncio.ProactorEventLoop)
    except RuntimeError:
        return False


def _needs_reinit() -> bool:
    if _saver is None or _saver_loop is None or _saver_loop.is_closed():
        return True
    try:
        return asyncio.get_running_loop() is not _saver_loop
    except RuntimeError:
        return True


async def init_agent_checkpointer() -> BaseCheckpointSaver:
    """初始化 LangGraph PostgreSQL 持久化检查点（失败或事件循环不兼容时平滑回退 MemorySaver）。"""
    global _pg_pool, _saver, _saver_loop, _saver_backend, _saver_error

    loop = asyncio.get_running_loop()
    if _saver is not None and _saver_loop is loop and not loop.is_closed():
        return _saver

    await close_agent_checkpointer()
    _saver_loop = loop

    if _is_proactor_loop():
        _saver = MemorySaver()
        _saver_backend = "memory_proactor_fallback"
        _saver_error = "当前为 Windows ProactorEventLoop，建议通过 --loop core.loops:selector_loop_factory 启动以启用 Postgres 检查点"
        logger.warning("%s", _saver_error)
        return _saver

    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        settings = get_settings()
        pool = AsyncConnectionPool(
            conninfo=settings.psycopg_dsn,
            min_size=1,
            max_size=6,
            timeout=15.0,
            max_idle=120.0,
            max_lifetime=1200.0,
            check=AsyncConnectionPool.check_connection,
            open=False,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
                "keepalives": 1,
                "keepalives_idle": 30,
                "keepalives_interval": 10,
                "keepalives_count": 3,
            },
        )
        await pool.open(wait=True, timeout=15.0)
        saver = AsyncPostgresSaver(pool)
        await saver.setup()

        _pg_pool = pool
        _saver = saver
        _saver_backend = "postgres_psycopg"
        _saver_error = None
        logger.info("LangGraph AsyncPostgresSaver checkpointer initialized.")
        return _saver
    except Exception as exc:
        logger.warning("Postgres checkpointer unavailable, falling back to MemorySaver: %s", exc)
        if _pg_pool is not None:
            try:
                await _pg_pool.close()
            except Exception:
                pass
            _pg_pool = None
        _saver = MemorySaver()
        _saver_backend = "memory_fallback"
        _saver_error = str(exc)[:200]
        return _saver


async def get_agent_checkpointer() -> BaseCheckpointSaver:
    if _needs_reinit():
        return await init_agent_checkpointer()
    assert _saver is not None
    return _saver


async def close_agent_checkpointer() -> None:
    global _pg_pool, _saver, _saver_loop, _saver_backend
    if _pg_pool is not None:
        try:
            if _saver_loop is not None and not _saver_loop.is_closed() and _saver_loop is asyncio.get_running_loop():
                await _pg_pool.close()
        except Exception:
            pass
        _pg_pool = None
    _saver = None
    _saver_loop = None
    _saver_backend = "closed"


def get_checkpointer_status() -> dict[str, Any]:
    return {
        "backend": _saver_backend,
        "persistent": _saver_backend == "postgres_psycopg",
        "error": _saver_error,
    }
