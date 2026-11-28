import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from api.router import api_router
from core.config import get_settings
from core.exceptions import register_exception_handlers
from db.cache import cache_client
from db.pool import close_db_pool, init_db_pool
from pipeline.task_queue import start_batch_workers, stop_batch_workers

logger = logging.getLogger(__name__)


async def _background_model_warmup() -> None:
    """AD-9: FastAPI lifespan 非阻塞后台预热钩子（后续接入 bge-small-zh-v1.5 与 RapidOCR）。"""
    logger.info("Background warmup task scheduled (non-blocking).")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db_pool()
    await cache_client.init()
    await start_batch_workers(run_recovery=True)
    warmup_task = asyncio.create_task(_background_model_warmup())
    try:
        yield
    finally:
        warmup_task.cancel()
        await stop_batch_workers()
        await cache_client.close()
        await close_db_pool()


_settings = get_settings()

app = FastAPI(
    title="智筛 HireJudge API",
    version="2.0.0",
    description="基于大模型智能体的智能简历筛选与岗位匹配系统后端接口服务",
    lifespan=lifespan,
    docs_url="/docs" if _settings.enable_api_docs else None,
    redoc_url="/redoc" if _settings.enable_api_docs else None,
    openapi_url="/openapi.json" if _settings.enable_api_docs else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Role-Mode", "X-Admin-Scope", "X-View-Epoch", "X-Job-Id"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """公网生产安全响应头：防 MIME 嗅探、防点击劫持、防 Referrer 泄露。"""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


register_exception_handlers(app)
app.include_router(api_router)
