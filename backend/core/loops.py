import asyncio


def selector_loop_factory() -> asyncio.AbstractEventLoop:
    """uvicorn --loop core.loops:selector_loop_factory：在 Windows 下直接返回 SelectorEventLoop 实例以兼容 psycopg 异步连接池。"""
    return asyncio.SelectorEventLoop()
