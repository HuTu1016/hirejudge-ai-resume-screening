"""
进程内接口执行器（In-Process API Executor）：
智能体通过写操作闸门执行真实业务写操作时，统一使用当前调用者的 Bearer JWT 与视角头，
经 httpx.ASGITransport 直接调用本进程既有 /api/v1 路由。
- 复用原有接口的鉴权、乐观锁、防重发与不可篡改审计逻辑；
- 物理保证智能体不可能获得高于当前登录用户的权限。
"""

from typing import Any

import httpx

from agents.runtime.context import RunContext


def _resolve_fastapi_app() -> Any:
    from main import app

    return app


async def call_internal_api(
    method: str,
    path: str,
    ctx: RunContext,
    json_body: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    """携带当前用户身份在进程内调用 /api/v1/* 接口，返回 (status_code, parsed_json_or_text)。"""
    headers: dict[str, str] = {
        "X-Role-Mode": ctx.role_mode,
        "X-View-Epoch": str(ctx.view_epoch),
        "X-Admin-Scope": "true" if ctx.is_admin else "false",
    }
    if ctx.bearer_token:
        headers["Authorization"] = f"Bearer {ctx.bearer_token}"

    full_path = path if path.startswith("/api/") else f"/api/v1{path if path.startswith('/') else '/' + path}"
    transport = httpx.ASGITransport(app=_resolve_fastapi_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://internal", timeout=90.0) as client:
        resp = await client.request(
            method=method.upper(),
            url=full_path,
            headers=headers,
            json=json_body,
        )

    content_type = resp.headers.get("content-type", "")
    if "application/json" in content_type:
        try:
            return resp.status_code, resp.json()
        except Exception:
            return resp.status_code, {"raw": resp.text}
    return resp.status_code, {"raw": resp.text[:1000]}
