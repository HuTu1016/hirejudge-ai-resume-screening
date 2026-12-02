import asyncio
import logging
from pathlib import Path
import asyncpg
from core.config import get_settings
from core.exceptions import HireJudgeError

logger = logging.getLogger(__name__)

_pool: asyncpg.Pool | None = None
_pool_loop: asyncio.AbstractEventLoop | None = None
_migrations_applied: bool = False


async def _apply_idempotent_migrations(pool: asyncpg.Pool) -> None:
    """在连接池就绪后幂等执行 backend/db/migrations/*.sql，保证存量数据卷平滑升级。"""
    global _migrations_applied
    if _migrations_applied:
        return
    mig_dir = Path(__file__).resolve().parent / "migrations"
    if not mig_dir.exists():
        _migrations_applied = True
        return
    sql_files = sorted(mig_dir.glob("*.sql"))
    if not sql_files:
        _migrations_applied = True
        return
    async with pool.acquire() as conn:
        for sql_file in sql_files:
            sql_text = sql_file.read_text(encoding="utf-8")
            await conn.execute(sql_text)
            logger.info("Applied idempotent DB migration: %s", sql_file.name)
    _migrations_applied = True


def _needs_reinit() -> bool:
    if _pool is None or _pool_loop is None or _pool_loop.is_closed():
        return True
    try:
        current_loop = asyncio.get_running_loop()
        return current_loop is not _pool_loop
    except RuntimeError:
        return True


async def init_db_pool() -> asyncpg.Pool | None:
    """初始化 PostgreSQL 异步连接池；若数据库暂未启动则记录告警并允许健康检查接口可用。"""
    global _pool, _pool_loop
    settings = get_settings()
    try:
        _pool_loop = asyncio.get_running_loop()
        _pool = await asyncpg.create_pool(
            dsn=settings.asyncpg_dsn,
            min_size=1,
            max_size=10,
            timeout=5.0,
        )
        await _apply_idempotent_migrations(_pool)
        logger.info("PostgreSQL asyncpg pool initialized.")
        return _pool
    except Exception as exc:
        logger.warning("PostgreSQL 暂不可达（将在后续请求或重启后重连）: %s", exc)
        _pool = None
        _pool_loop = None
        return None


async def close_db_pool() -> None:
    global _pool, _pool_loop
    if _pool is not None:
        try:
            if _pool_loop is not None and not _pool_loop.is_closed() and _pool_loop is asyncio.get_running_loop():
                await _pool.close()
            else:
                _pool.terminate()
        except Exception:
            pass
        _pool = None
        _pool_loop = None


async def get_db_pool() -> asyncpg.Pool:
    global _pool
    if _needs_reinit():
        await init_db_pool()
    if _pool is None:
        raise HireJudgeError(
            status_code=503,
            detail="PostgreSQL 数据库未连接，请先启动 Docker Compose (docker compose up -d)",
            code="DATABASE_UNAVAILABLE",
        )
    return _pool


async def check_db_health() -> dict[str, object]:
    global _pool
    if _needs_reinit():
        await init_db_pool()
    if _pool is None:
        return {"connected": False, "pgvector": False}
    try:
        async with _pool.acquire() as conn:
            has_vec = await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')"
            )
            table_count = await conn.fetchval(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'"
            )
        return {
            "connected": True,
            "pgvector": bool(has_vec),
            "tables": int(table_count or 0),
        }
    except Exception as exc:
        return {"connected": False, "pgvector": False, "error": str(exc)}
