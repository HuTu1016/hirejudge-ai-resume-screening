import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.router import api_router
from core.exceptions import register_exception_handlers
from db.cache import cache_client
from db.pool import close_db_pool, init_db_pool

logger = logging.getLogger(__name__)


async def _background_model_warmup() -> None:
    """AD-9: FastAPI lifespan 非阻塞后台预热钩子（后续接入 bge-small-zh-v1.5 与 RapidOCR）。"""
    logger.info("Background warmup task scheduled (non-blocking).")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db_pool()
    await cache_client.init()
    warmup_task = asyncio.create_task(_background_model_warmup())
    try:
        yield
    finally:
        warmup_task.cancel()
        await cache_client.close()
        await close_db_pool()


app = FastAPI(
    title="智筛 HireJudge API",
    version="2.0.0",
    description="基于大模型智能体的智能简历筛选与岗位匹配系统后端接口服务",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

register_exception_handlers(app)
app.include_router(api_router)
