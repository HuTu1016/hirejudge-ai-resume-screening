"""
阶段 0 能力探测脚本：
1. 探测 ordered_model_slots 中各免费模型是否支持 OpenAI 兼容原生 Tool Calling (tools / tool_calls)；
2. 探测阿里云百炼槽位是否支持内置联网搜索 (enable_search)；
3. 将探测快照写入 Redis 键 hirejudge:llm:capabilities_v1，并输出对照表。
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from openai import AsyncOpenAI
from core.config import ModelSlot, get_settings
from db.cache import cache_client

CAPABILITIES_REDIS_KEY = "hirejudge:llm:capabilities_v1"

_PROBE_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "get_server_clock",
            "description": "查询指定时区的服务器标准时钟",
            "parameters": {
                "type": "object",
                "properties": {
                    "timezone": {
                        "type": "string",
                        "description": "IANA 时区名，例如 Asia/Shanghai",
                    }
                },
                "required": ["timezone"],
            },
        },
    }
]


async def _probe_single_slot(slot: ModelSlot) -> dict:
    client = AsyncOpenAI(
        api_key=slot.api_key,
        base_url=slot.base_url,
        timeout=20.0,
        max_retries=0,
    )
    result = {
        "slot_id": slot.slot_id,
        "provider": slot.provider,
        "model": slot.model,
        "native_tools": False,
        "tool_latency_ms": None,
        "tool_note": "",
        "builtin_search": False,
        "search_note": "N/A",
    }

    # 1. 探测原生 Tool Calling
    t0 = time.perf_counter()
    try:
        kwargs: dict = {
            "model": slot.model,
            "temperature": 0.0,
            "max_tokens": 256,
            "messages": [
                {"role": "system", "content": "你是一个严格调用工具的助手。需要查时间时必须调用 get_server_clock 工具。"},
                {"role": "user", "content": "请调用工具查询 Asia/Shanghai 的服务器时间。"},
            ],
            "tools": _PROBE_TOOL,
            "tool_choice": "auto",
        }
        if slot.thinking_extra_body:
            kwargs["extra_body"] = dict(slot.thinking_extra_body)

        resp = await client.chat.completions.create(**kwargs)
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        result["tool_latency_ms"] = ms
        msg = resp.choices[0].message
        tcalls = getattr(msg, "tool_calls", None) or []
        if tcalls and tcalls[0].function.name == "get_server_clock":
            args = json.loads(tcalls[0].function.arguments or "{}")
            result["native_tools"] = True
            result["tool_note"] = f"OK args={args}"
        else:
            result["tool_note"] = f"No tool_calls (content={(msg.content or '')[:60]})"
    except Exception as exc:
        result["tool_latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        result["tool_note"] = f"ERR: {str(exc)[:100]}"

    # 2. 探测百炼内置联网搜索
    if slot.provider == "dashscope":
        t1 = time.perf_counter()
        try:
            extra = dict(slot.thinking_extra_body or {})
            extra["enable_search"] = True
            extra["search_options"] = {"forced_search": True}
            s_resp = await client.chat.completions.create(
                model=slot.model,
                temperature=0.1,
                max_tokens=200,
                messages=[{"role": "user", "content": "简述 Python FastAPI 框架的主要用途（一句话）。"}],
                extra_body=extra,
            )
            s_ms = round((time.perf_counter() - t1) * 1000.0, 1)
            txt = (s_resp.choices[0].message.content or "").strip()
            if txt:
                result["builtin_search"] = True
                result["search_note"] = f"OK ({s_ms}ms): {txt[:40]}"
            else:
                result["search_note"] = f"Empty response ({s_ms}ms)"
        except Exception as exc:
            result["search_note"] = f"ERR: {str(exc)[:90]}"

    await client.close()
    return result


async def main() -> None:
    settings = get_settings()
    slots = settings.ordered_model_slots
    await cache_client.init()

    if not slots:
        print("未检测到有效 API Key，跳过线上探测。")
        await cache_client.close()
        return

    rows = []
    cap_map: dict[str, dict] = {}
    for slot in slots:
        r = await _probe_single_slot(slot)
        rows.append(r)
        cap_map[slot.slot_id] = {
            "native_tools": r["native_tools"],
            "builtin_search": r["builtin_search"],
            "tool_note": r["tool_note"],
            "search_note": r["search_note"],
        }

    if cache_client.is_available:
        await cache_client.set_json(CAPABILITIES_REDIS_KEY, cap_map, ttl_seconds=86400 * 7)

    out_path = Path(__file__).resolve().parents[1] / "uploads" / ".llm_capabilities.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(cap_map, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n| Slot ID | Native Tools | Latency (ms) | Builtin Search | Notes |")
    print("| :--- | :---: | :---: | :---: | :--- |")
    for r in rows:
        print(
            f"| `{r['slot_id']}` | {'YES' if r['native_tools'] else 'NO (JSON Sim)'} "
            f"| {r['tool_latency_ms']} | {'YES' if r['builtin_search'] else 'NO'} "
            f"| {r['tool_note']} / search: {r['search_note']} |"
        )

    await cache_client.close()


if __name__ == "__main__":
    asyncio.run(main())
