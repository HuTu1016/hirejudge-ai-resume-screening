import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.openapi_docs import API_TAGS_METADATA, mount_knife4j_docs
from main import app


def _assert_no_openapi31_null_anyof(node: object, path: str = "$") -> None:
    """断言转换后的 OpenAPI 3.0.3 Schema 中不存在未折叠的 OpenAPI 3.1 null anyOf。"""
    if isinstance(node, list):
        for idx, item in enumerate(node):
            _assert_no_openapi31_null_anyof(item, f"{path}[{idx}]")
    elif isinstance(node, dict):
        any_of = node.get("anyOf")
        if isinstance(any_of, list) and {"type": "null"} in any_of:
            raise AssertionError(f"检测到未转换的 OpenAPI 3.1 nullable anyOf：{path}")
        for k, v in node.items():
            _assert_no_openapi31_null_anyof(v, f"{path}.{k}")


@pytest.mark.asyncio
async def test_knife4j_ui_routes_and_openapi30_documentation_completeness():
    """验证 Knife4j 入口、重定向、分组发现、静态资源及全部 27 个接口文档完整性。"""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Knife4j 主入口与原 /docs 兼容重定向
        r_doc = await client.get("/doc.html")
        assert r_doc.status_code == 200
        assert "Knife4j" in r_doc.text
        assert "webjars/js/app.c31badf5.js" in r_doc.text

        r_redirect = await client.get("/docs", follow_redirects=False)
        assert r_redirect.status_code == 307
        assert r_redirect.headers.get("location") == "/doc.html"

        # 2. Knife4j 静态资源与浏览器 favicon 可离线直接加载
        r_js = await client.get("/webjars/js/app.c31badf5.js")
        assert r_js.status_code == 200
        assert len(r_js.content) > 100_000

        r_fav = await client.get("/favicon.ico")
        assert r_fav.status_code == 200

        # 3. swagger-config 分组发现协议
        r_cfg = await client.get("/v3/api-docs/swagger-config")
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        assert cfg["urls"][0]["url"] == "/v3/api-docs/default"

        # 4. OpenAPI 3.0.3 + Knife4j x-openapi 增强 Schema 校验
        r_spec = await client.get("/v3/api-docs/default")
        assert r_spec.status_code == 200
        spec = r_spec.json()
        assert spec["openapi"] == "3.0.3"
        assert "BearerAuth" in spec["components"]["securitySchemes"]
        assert "ErrorResponse" in spec["components"]["schemas"]
        assert spec["x-openapi"]["x-setting"]["language"] == "zh-CN"
        assert len(spec["x-openapi"]["x-markdownFiles"][0]["children"]) == 3

        # 5. 所有 7 大业务分组齐全，且每个业务接口均具备非空中文 summary 与 description
        tag_names = {t["name"] for t in spec["tags"]}
        assert tag_names == {t["name"] for t in API_TAGS_METADATA}

        op_count = 0
        for path, methods in spec["paths"].items():
            for method, op in methods.items():
                if method.lower() not in {"get", "post", "put", "delete", "patch"}:
                    continue
                op_count += 1
                assert op.get("summary"), f"{method.upper()} {path} 缺少 summary"
                assert op.get("description"), f"{method.upper()} {path} 缺少 description"
                assert op.get("tags"), f"{method.upper()} {path} 缺少分组 tags"
        assert op_count >= 25

        # 6. 确保 OpenAPI 3.1 的 anyOf null 已全部降级为 OpenAPI 3.0 nullable
        _assert_no_openapi31_null_anyof(spec)


@pytest.mark.asyncio
async def test_knife4j_disabled_in_production_mode():
    """验证当 ENABLE_API_DOCS=false 时不注册任何 Knife4j 文档路由。"""
    prod_app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    mount_knife4j_docs(prod_app, enabled=False)

    transport = ASGITransport(app=prod_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for path in ("/doc.html", "/docs", "/openapi.json", "/v3/api-docs/swagger-config"):
            resp = await client.get(path)
            assert resp.status_code == 404
