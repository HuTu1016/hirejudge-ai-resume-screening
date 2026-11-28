import asyncio
import logging
from typing import Any
from uuid import UUID

from core.config import get_settings
from db.cache import cache_client
from db.pool import get_db_pool
from pipeline.batch_runner import process_batch_task

logger = logging.getLogger(__name__)

_REDIS_BATCH_QUEUE_KEY = "hirejudge:queue:batch_ingest_v1"

_LOCAL_FALLBACK_QUEUE: asyncio.Queue[dict[str, Any]] | None = None
_WORKER_TASKS: list[asyncio.Task[None]] = []
_STOP_EVENT: asyncio.Event | None = None
_OWNER_LOOP: asyncio.AbstractEventLoop | None = None
_RECOVERED_ON_STARTUP: int = 0


def _reset_if_loop_changed() -> None:
    global _LOCAL_FALLBACK_QUEUE, _WORKER_TASKS, _STOP_EVENT, _OWNER_LOOP
    loop = asyncio.get_running_loop()
    if _OWNER_LOOP is not loop:
        _LOCAL_FALLBACK_QUEUE = None
        _WORKER_TASKS = []
        _STOP_EVENT = None
        _OWNER_LOOP = loop


def _ensure_local_queue() -> asyncio.Queue[dict[str, Any]]:
    global _LOCAL_FALLBACK_QUEUE
    _reset_if_loop_changed()
    if _LOCAL_FALLBACK_QUEUE is None:
        _LOCAL_FALLBACK_QUEUE = asyncio.Queue()
    return _LOCAL_FALLBACK_QUEUE


async def enqueue_batch_task(batch_id: UUID, skip_resume_gate: bool = False) -> str:
    """
    将简历批处理任务投递至持久化队列：
    - 优先写入 Redis List（hirejudge:queue:batch_ingest_v1），与 PostgreSQL background_tasks 状态机双持久化；
    - 若 Redis 暂不可达或未启动后台 Worker，自动回退本地队列并即时拉起消费者，确保单测与离线环境均可靠运行。
    """
    _reset_if_loop_changed()
    payload = {
        "batch_id": str(batch_id),
        "skip_resume_gate": bool(skip_resume_gate),
    }

    # 若运行在 ASGI TestClient 未跑 lifespan 的场景，确保至少有常驻 Worker 存活
    if not _WORKER_TASKS or all(t.done() for t in _WORKER_TASKS):
        await start_batch_workers(run_recovery=False)

    if cache_client.is_available:
        pushed = await cache_client.rpush_json(_REDIS_BATCH_QUEUE_KEY, payload)
        if pushed:
            return "redis_queue"

    await _ensure_local_queue().put(payload)
    return "local_queue"


async def recover_interrupted_batches() -> int:
    """
    服务启动断点自愈：
    扫描 PostgreSQL 中因进程意外重启/中断而滞留在 queued / running 且仍有未终态文件的批处理任务，
    重新投入持久化队列继续执行，彻底避免进程内异步任务丢失。
    """
    global _RECOVERED_ON_STARTUP
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT DISTINCT bt.id AS batch_id
            FROM background_tasks bt
            JOIN batch_task_items bti ON bti.batch_id = bt.id
            WHERE bt.task_type = 'batch_ingest'
              AND bt.status IN ('queued', 'running')
              AND bti.stage IN ('uploading', 'ocr_parsing', 'pii_masking', 'scoring')
            ORDER BY bt.id
            """
        )

    recovered = 0
    for row in rows:
        bid: UUID = row["batch_id"]
        payload = {"batch_id": str(bid), "skip_resume_gate": False}
        pushed = False
        if cache_client.is_available:
            pushed = await cache_client.rpush_json(_REDIS_BATCH_QUEUE_KEY, payload)
        if not pushed:
            await _ensure_local_queue().put(payload)
        recovered += 1
        logger.warning("Recovered interrupted batch_ingest task from PostgreSQL: %s", bid)

    _RECOVERED_ON_STARTUP = recovered
    return recovered


async def _worker_loop(worker_idx: int) -> None:
    stop_ev = _STOP_EVENT
    local_q = _ensure_local_queue()
    logger.info("Batch persistent queue worker-%d started.", worker_idx)

    while stop_ev is None or not stop_ev.is_set():
        job_payload: dict[str, Any] | None = None

        # 1. 优先消费本地队列（非阻塞尝试）
        try:
            job_payload = local_q.get_nowait()
        except asyncio.QueueEmpty:
            job_payload = None

        # 2. 消费 Redis 持久化队列（短超时阻塞弹出，便于优雅响应停机信号）
        if job_payload is None and cache_client.is_available:
            job_payload = await cache_client.blpop_json(_REDIS_BATCH_QUEUE_KEY, timeout=1)

        if job_payload is None:
            # Redis 不可用时短暂等待本地队列
            if not cache_client.is_available:
                try:
                    job_payload = await asyncio.wait_for(local_q.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
            else:
                continue

        raw_bid = job_payload.get("batch_id")
        skip_gate = bool(job_payload.get("skip_resume_gate", False))
        if not raw_bid:
            continue

        try:
            bid = UUID(str(raw_bid))
            await process_batch_task(bid, skip_resume_gate=skip_gate)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Persistent worker-%d failed batch %s: %s", worker_idx, raw_bid, exc)

    logger.info("Batch persistent queue worker-%d stopped.", worker_idx)


async def start_batch_workers(run_recovery: bool = True) -> None:
    global _STOP_EVENT, _WORKER_TASKS
    _reset_if_loop_changed()
    if _WORKER_TASKS and any(not t.done() for t in _WORKER_TASKS):
        return

    _STOP_EVENT = asyncio.Event()
    _ensure_local_queue()

    if run_recovery:
        try:
            await recover_interrupted_batches()
        except Exception as exc:
            logger.warning("Startup batch recovery skipped due to error: %s", exc)

    concurrency = max(1, min(4, int(get_settings().batch_concurrency)))
    _WORKER_TASKS = [
        asyncio.create_task(_worker_loop(i + 1), name=f"hirejudge-batch-worker-{i + 1}")
        for i in range(concurrency)
    ]


async def stop_batch_workers() -> None:
    global _STOP_EVENT, _WORKER_TASKS, _LOCAL_FALLBACK_QUEUE
    if _STOP_EVENT is not None:
        _STOP_EVENT.set()
    for task in _WORKER_TASKS:
        if not task.done():
            task.cancel()
    if _WORKER_TASKS:
        await asyncio.gather(*_WORKER_TASKS, return_exceptions=True)
    _WORKER_TASKS = []
    _STOP_EVENT = None
    _LOCAL_FALLBACK_QUEUE = None


async def get_queue_status() -> dict[str, Any]:
    redis_pending = await cache_client.llen(_REDIS_BATCH_QUEUE_KEY) if cache_client.is_available else 0
    local_pending = _LOCAL_FALLBACK_QUEUE.qsize() if _LOCAL_FALLBACK_QUEUE is not None else 0
    alive_workers = sum(1 for t in _WORKER_TASKS if not t.done())
    return {
        "engine": "redis_persistent_worker" if cache_client.is_available else "local_worker_fallback",
        "workersAlive": alive_workers,
        "pendingDepth": redis_pending + local_pending,
        "recoveredOnStartup": _RECOVERED_ON_STARTUP,
    }
