import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from api.router import api_router
from agents.runtime.checkpoint import close_agent_checkpointer, init_agent_checkpointer
from core.config import get_settings
from core.exceptions import register_exception_handlers
from core.openapi_docs import API_TAGS_METADATA, mount_knife4j_docs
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
    await init_agent_checkpointer()
    await start_batch_workers(run_recovery=True)
    warmup_task = asyncio.create_task(_background_model_warmup())
    try:
        yield
    finally:
        warmup_task.cancel()
        await stop_batch_workers()
        await close_agent_checkpointer()
        await cache_client.close()
        await close_db_pool()


_settings = get_settings()

app = FastAPI(
    title="智筛 HireJudge — 智能简历筛选与岗位匹配系统 API",
    version="2.0.0",
    description="基于大模型智能体的智能简历筛选与岗位匹配系统后端接口服务（Knife4j OpenAPI 3 文档）",
    lifespan=lifespan,
    openapi_tags=API_TAGS_METADATA,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

class _TokenHeaderBridgeMiddleware:
    """将自定义 X-HireJudge-Token 透明桥接为标准 Authorization: Bearer，规避魔搭创空间网关保留 Authorization 头的限制且不缓冲 SSE 流。"""

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            raw_headers = list(scope.get("headers") or [])
            custom_token: bytes | None = None
            for k, v in raw_headers:
                if k.lower() == b"x-hirejudge-token" and v.strip():
                    custom_token = v.strip()
                    break
            if custom_token is not None:
                filtered = [(k, v) for k, v in raw_headers if k.lower() != b"authorization"]
                auth_val = custom_token if custom_token.lower().startswith(b"bearer ") else b"Bearer " + custom_token
                filtered.append((b"authorization", auth_val))
                scope = dict(scope)
                scope["headers"] = filtered
        await self.asgi_app(scope, receive, send)


app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list,
    allow_origin_regex=_settings.cors_allow_origin_regex or None,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "X-HireJudge-Token",
        "Content-Type",
        "X-Role-Mode",
        "X-Admin-Scope",
        "X-View-Epoch",
        "X-Job-Id",
    ],
)
app.add_middleware(_TokenHeaderBridgeMiddleware)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """公网生产安全响应头：防 MIME 嗅探、防点击劫持、防 Referrer 泄露。"""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if _settings.allow_iframe_embed:
        response.headers.setdefault(
            "Content-Security-Policy",
            "frame-ancestors 'self' https://www.modelscope.cn https://modelscope.cn https://*.modelscope.cn https://*.ms.show",
        )
    else:
        response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


register_exception_handlers(app)
app.include_router(api_router)
mount_knife4j_docs(app, enabled=_settings.enable_api_docs)


def _mount_frontend_spa(target_app: FastAPI, dist_dir: str) -> None:
    """单容器一体化部署模式：当配置 FRONTEND_DIST_DIR 且存在 index.html 时，由 FastAPI 同源托管前端 SPA。"""
    raw = (dist_dir or "").strip()
    if not raw:
        return
    static_root = Path(raw).resolve()
    index_html = static_root / "index.html"
    if not index_html.is_file():
        logger.warning("FRONTEND_DIST_DIR=%s 未找到 index.html，跳过静态前端托管。", static_root)
        return

    reserved_exact = {"api", "openapi.json", "docs", "redoc", "doc.html"}

    @target_app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend_spa(full_path: str):
        cleaned = full_path.lstrip("/")
        if (
            cleaned in reserved_exact
            or cleaned.startswith("api/")
            or cleaned.startswith("v3/")
            or cleaned.startswith("webjars/")
        ):
            raise HTTPException(status_code=404, detail="Not Found")

        if cleaned:
            candidate = (static_root / cleaned).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                headers = (
                    {"Cache-Control": "public, max-age=31536000, immutable"}
                    if cleaned.startswith("assets/")
                    else {"Cache-Control": "public, max-age=3600"}
                )
                return FileResponse(candidate, headers=headers)

        return FileResponse(index_html, headers={"Cache-Control": "no-cache"})

    logger.info("已启用同源前端 SPA 托管：%s", static_root)


_mount_frontend_spa(app, _settings.frontend_dist_dir)
