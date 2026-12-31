import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import httpx
from openai import AsyncOpenAI
from agents.runtime.guards import TaintState, scrub_outbound_llm_messages, scrub_output_pii
from core.config import ModelSlot, get_settings
from core.exceptions import AllFreeModelsExhaustedError
from db.cache import cache_client

logger = logging.getLogger(__name__)

_REDIS_EXHAUSTED_KEY = "hirejudge:llm:exhausted_free_models_v2"
_REDIS_EXHAUSTED_TTL_SECONDS = 86400

# 进程级免费额度熔断表（key 为 slot_id 如 "teleai/Xing4.1-Preview" 或 "dashscope/qwen3.8-omni-flash"）
_EXHAUSTED_MODELS: dict[str, str] = {}
_LAST_ACTIVE_SLOT: str | None = None
_CLIENT_CACHE: dict[tuple[int, str, str, float], AsyncOpenAI] = {}

# 天翼 AI / 阿里云百炼 / OpenAI 兼容接口在免费额度耗尽或余额不足时的特征标识
_QUOTA_CODE_MARKERS: tuple[str, ...] = (
    "allocationquota.freetieronly",
    "freetieronly",
    "throttling.allocationquota",
    "quotaexceeded",
    "quota_exceeded",
    "insufficient_quota",
    "arrearage",
    "insufficientbalance",
    "insufficient_balance",
    "balance_not_enough",
    "free_tier_exhausted",
    "token_quota_exceeded",
)

_QUOTA_MESSAGE_MARKERS: tuple[str, ...] = (
    "free quota exhausted",
    "free tier of the model has been exhausted",
    "use free tier only",
    "allocationquota.freetieronly",
    "quota exceeded",
    "insufficient quota",
    "insufficient balance",
    "account is in arrears",
    "arrearage",
    "magicubes are unavailable",
    "magicubes exhausted",
    "magicube is insufficient",
    "免费额度已用完",
    "免费额度已耗尽",
    "免费额度不足",
    "额度已用完",
    "额度已耗尽",
    "额度不足",
    "魔粒不足",
    "余额不足",
    "欠费",
)


def is_llm_configured() -> bool:
    """检查当前环境是否配置了至少一个有效的跨平台 API Key（魔搭 / 天翼 AI / 阿里云百炼）。"""
    return len(get_settings().ordered_model_slots) > 0


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    m_fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m_fence:
        text = m_fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        # 容忍大模型偶发在 JSON 对象或数组末尾多写尾逗号（如 ["A", "B",]）
        repaired = re.sub(r",\s*([}\]])", r"\1", text)
        try:
            parsed = json.loads(repaired)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None


def _extract_error_code_and_message(exc: Exception) -> tuple[str, str]:
    code_parts: list[str] = []
    msg_parts: list[str] = [str(exc)]

    direct_code = getattr(exc, "code", None)
    if direct_code:
        code_parts.append(str(direct_code))

    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        for k in ("code", "type"):
            if body.get(k):
                code_parts.append(str(body[k]))
        if body.get("message"):
            msg_parts.append(str(body["message"]))
        err_obj = body.get("error")
        if isinstance(err_obj, dict):
            for k in ("code", "type"):
                if err_obj.get(k):
                    code_parts.append(str(err_obj[k]))
            if err_obj.get("message"):
                msg_parts.append(str(err_obj["message"]))

    return " ".join(code_parts).lower(), " ".join(msg_parts).lower()


def is_quota_exhausted_error(exc: Exception) -> bool:
    """
    精准判定异常是否为「单个模型免费额度用尽 / 余额不足 / 欠费」：
    - HTTP 402（Payment Required）或命中天翼 AI / 阿里云额度耗尽错误码与提示文案 -> True（永久熔断并切换下一免费模型）；
    - 普通临时 RPM 限流（Throttling.RateQuota）、5xx 或网络超时 -> False（本次顺延但不永久拉黑）。
    """
    status_code = getattr(exc, "status_code", None)
    if status_code == 402:
        return True
    code_lower, msg_lower = _extract_error_code_and_message(exc)
    if any(marker in code_lower for marker in _QUOTA_CODE_MARKERS):
        return True
    if any(marker in msg_lower for marker in _QUOTA_MESSAGE_MARKERS):
        return True
    return False


async def _sync_exhausted_from_redis() -> dict[str, str]:
    cached = await cache_client.get_json(_REDIS_EXHAUSTED_KEY)
    if isinstance(cached, dict):
        for slot_id, reason in cached.items():
            if isinstance(slot_id, str) and slot_id not in _EXHAUSTED_MODELS:
                _EXHAUSTED_MODELS[slot_id] = str(reason)
    return dict(_EXHAUSTED_MODELS)


async def mark_model_exhausted(slot_id: str, reason: str) -> None:
    _EXHAUSTED_MODELS[slot_id] = reason[:300]
    await cache_client.set_json(
        _REDIS_EXHAUSTED_KEY,
        _EXHAUSTED_MODELS,
        ttl_seconds=_REDIS_EXHAUSTED_TTL_SECONDS,
    )


async def reset_exhausted_free_models() -> dict[str, Any]:
    global _LAST_ACTIVE_SLOT
    cleared = list(_EXHAUSTED_MODELS.keys())
    _EXHAUSTED_MODELS.clear()
    _LAST_ACTIVE_SLOT = None
    await cache_client.delete(_REDIS_EXHAUSTED_KEY)
    return {
        "clearedModels": cleared,
        "availableFreeModels": [s.slot_id for s in get_settings().ordered_model_slots],
    }


async def get_free_quota_status() -> dict[str, Any]:
    """供 /api/v1/health 与工作台顶栏展示的跨平台免费模型池实时健康快照。"""
    settings = get_settings()
    slots = settings.ordered_model_slots
    pool_ids = [s.slot_id for s in slots]
    exhausted_map = await _sync_exhausted_from_redis()
    exhausted_in_pool = [sid for sid in pool_ids if sid in exhausted_map]
    available = [sid for sid in pool_ids if sid not in exhausted_map]
    active_slot = (
        _LAST_ACTIVE_SLOT
        if _LAST_ACTIVE_SLOT in available
        else (available[0] if available else None)
    )
    return {
        "freeModelPool": pool_ids,
        "availableFreeModels": available,
        "exhaustedFreeModels": exhausted_in_pool,
        "activeModel": active_slot,
        "allFreeQuotaExhausted": bool(pool_ids) and len(available) == 0,
    }


def _get_openai_client(slot: ModelSlot, timeout_seconds: float | None = None) -> AsyncOpenAI:
    timeout = float(timeout_seconds if timeout_seconds is not None else get_settings().llm_timeout_seconds)
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    cache_key = (loop_id, slot.api_key, slot.base_url, timeout)
    client = _CLIENT_CACHE.get(cache_key)
    if client is None:
        # 防止跨事件循环累积过旧客户端
        if len(_CLIENT_CACHE) > 16:
            _CLIENT_CACHE.clear()
        client = AsyncOpenAI(
            api_key=slot.api_key,
            base_url=slot.base_url,
            timeout=httpx.Timeout(
                timeout=timeout,
                connect=10.0,
                read=30.0 if timeout_seconds is None else timeout,
                write=15.0,
                pool=10.0,
            ),
            max_retries=0,
        )
        _CLIENT_CACHE[cache_key] = client
    return client


async def _invoke_single_slot_json(
    client: AsyncOpenAI,
    slot: ModelSlot,
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any] | None:
    t0 = time.perf_counter()
    kwargs: dict[str, Any] = {
        "model": slot.model,
        "temperature": 0.0,
        "max_tokens": 2048,
        "messages": scrub_outbound_llm_messages(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
        ),
    }
    extra_body = slot.thinking_extra_body
    if extra_body:
        kwargs["extra_body"] = extra_body

    resp = await client.chat.completions.create(**kwargs)
    msg = resp.choices[0].message
    content = msg.content or ""
    parsed = _extract_json_object(content)
    if parsed is None:
        reasoning_text = getattr(msg, "reasoning_content", None) or ""
        if reasoning_text:
            parsed = _extract_json_object(reasoning_text)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    if parsed is not None:
        logger.info("LLM call succeeded [slot=%s, latency_ms=%s]", slot.slot_id, elapsed_ms)
        return parsed
    logger.warning(
        "LLM returned non-JSON response [slot=%s, latency_ms=%s, preview=%s]",
        slot.slot_id,
        elapsed_ms,
        content[:120],
    )
    return None


def _match_preferred_slot(slots: list[ModelSlot], preferred: str) -> ModelSlot | None:
    for s in slots:
        if s.slot_id == preferred or s.model == preferred:
            return s
    return None


async def call_llm_json_with_model(
    system_prompt: str,
    user_prompt: str,
    preferred_model: str | None = None,
    exclude_models: set[str] | None = None,
    allow_rotation: bool = True,
    timeout_seconds: float | None = None,
) -> tuple[str, dict[str, Any]] | None:
    """
    跨平台免费模型池有序轮换调用（返回 (命中的 slot_id, JSON结果)）：
    1. 第一优先：天翼 AI 开放平台（teleai/Xing4.1-Preview）；
    2. 第二优先：阿里云百炼免费池（dashscope/qwen3.8-omni-flash -> kimi-k3.1-pro -> qwen4-max）；
    3. 任一槽位额度耗尽立即熔断并无缝切换至下一槽位；
    4. 仅当全部免费槽位均耗尽时抛出 AllFreeModelsExhaustedError（HTTP 402）报「额度不够」。
    """
    global _LAST_ACTIVE_SLOT

    slots = get_settings().ordered_model_slots
    if not slots:
        logger.debug("No LLM API keys configured; using deterministic rule engine.")
        return None

    pool_ids = [s.slot_id for s in slots]
    exhausted_map = await _sync_exhausted_from_redis()
    excluded = exclude_models or set()

    if all(sid in exhausted_map for sid in pool_ids):
        raise AllFreeModelsExhaustedError(pool_ids)

    ordered_candidates: list[ModelSlot] = []
    if preferred_model:
        matched = _match_preferred_slot(slots, preferred_model)
        if matched is not None:
            ordered_candidates.append(matched)
    if allow_rotation or not preferred_model:
        for s in slots:
            if all(existing.slot_id != s.slot_id for existing in ordered_candidates):
                ordered_candidates.append(s)

    candidates = [
        s
        for s in ordered_candidates
        if s.slot_id not in exhausted_map
        and s.slot_id not in excluded
        and s.model not in excluded
    ]
    if not candidates:
        return None

    for slot in candidates:
        t0 = time.perf_counter()
        client = _get_openai_client(slot, timeout_seconds=timeout_seconds)
        try:
            parsed = await _invoke_single_slot_json(
                client=client,
                slot=slot,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
            if parsed is not None:
                _LAST_ACTIVE_SLOT = slot.slot_id
                return slot.slot_id, parsed
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if is_quota_exhausted_error(exc):
                reason = str(exc)
                await mark_model_exhausted(slot.slot_id, reason)
                exhausted_map[slot.slot_id] = reason
                remaining_after = [sid for sid in pool_ids if sid not in exhausted_map]
                logger.warning(
                    "免费模型 [%s] 额度已耗尽（latency_ms=%s），已自动熔断并切换下一免费模型；剩余池：%s",
                    slot.slot_id,
                    elapsed_ms,
                    remaining_after,
                )
                continue

            logger.warning(
                "LLM call failed with non-quota error [slot=%s, latency_ms=%s]: %s",
                slot.slot_id,
                elapsed_ms,
                exc,
            )
            continue

    if all(sid in exhausted_map for sid in pool_ids):
        raise AllFreeModelsExhaustedError(pool_ids)

    return None


async def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any] | None:
    """兼容原有签名：返回解析后的 JSON 字典；全部免费额度耗尽时抛出 AllFreeModelsExhaustedError。"""
    res = await call_llm_json_with_model(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        preferred_model=model,
        allow_rotation=True,
        timeout_seconds=timeout_seconds,
    )
    return res[1] if res is not None else None


async def stream_llm_chat_with_model(
    messages: list[dict[str, str]],
    temperature: float = 0.2,
    max_tokens: int = 1800,
    preferred_model: str | None = None,
) -> AsyncIterator[tuple[str, str]]:
    """
    跨平台免费模型池有序流式对话调用（供 Copilot SSE 实时输出）：
    - 产出二元组事件：("slot", slot_id) 表示首包就绪，随后连续产出 ("delta", text_chunk)；
    - 若某槽位在产出首包前触发额度耗尽或异常，自动熔断并无感切换至下一可用槽位；
    - 若未配置任何 Key 则直接结束（由上层触发确定性降级）；
    - 若全部免费模型均已耗尽则抛出 AllFreeModelsExhaustedError。
    """
    global _LAST_ACTIVE_SLOT

    slots = get_settings().ordered_model_slots
    if not slots:
        logger.debug("No LLM API keys configured; Copilot streaming will use deterministic fallback.")
        return

    pool_ids = [s.slot_id for s in slots]
    exhausted_map = await _sync_exhausted_from_redis()
    if all(sid in exhausted_map for sid in pool_ids):
        raise AllFreeModelsExhaustedError(pool_ids)

    ordered_candidates: list[ModelSlot] = []
    if preferred_model:
        matched = _match_preferred_slot(slots, preferred_model)
        if matched is not None:
            ordered_candidates.append(matched)
    for s in slots:
        if all(existing.slot_id != s.slot_id for existing in ordered_candidates):
            ordered_candidates.append(s)

    candidates = [s for s in ordered_candidates if s.slot_id not in exhausted_map]
    if not candidates:
        raise AllFreeModelsExhaustedError(pool_ids)

    for slot in candidates:
        t0 = time.perf_counter()
        client = _get_openai_client(slot)
        yielded_any = False
        try:
            safe_temperature = 0.0 if "kimi" in slot.model.lower() else temperature
            kwargs: dict[str, Any] = {
                "model": slot.model,
                "temperature": safe_temperature,
                "max_tokens": max_tokens,
                "messages": scrub_outbound_llm_messages(messages),
                "stream": True,
            }
            extra_body = slot.thinking_extra_body
            if extra_body:
                kwargs["extra_body"] = extra_body

            stream = await client.chat.completions.create(**kwargs)
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                text_piece = getattr(delta, "content", None) or ""
                if not text_piece:
                    continue
                if not yielded_any:
                    yielded_any = True
                    _LAST_ACTIVE_SLOT = slot.slot_id
                    yield ("slot", slot.slot_id)
                yield ("delta", text_piece)

            if yielded_any:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                logger.info("LLM stream succeeded [slot=%s, latency_ms=%s]", slot.slot_id, elapsed_ms)
                return
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if is_quota_exhausted_error(exc):
                reason = str(exc)
                await mark_model_exhausted(slot.slot_id, reason)
                exhausted_map[slot.slot_id] = reason
                logger.warning(
                    "流式模型 [%s] 额度已耗尽（latency_ms=%s），切换下一槽位",
                    slot.slot_id,
                    elapsed_ms,
                )
            else:
                logger.warning(
                    "LLM stream failed [slot=%s, latency_ms=%s]: %s",
                    slot.slot_id,
                    elapsed_ms,
                    exc,
                )
            # 若已向前端输出部分内容，则停止重试避免拼接断裂
            if yielded_any:
                return
            continue

    if all(sid in exhausted_map for sid in pool_ids):
        raise AllFreeModelsExhaustedError(pool_ids)


# =============================================================================
# 多智能体原生 Tool Calling + JSON 协议模拟兼容层 + 百炼内置联网检索
# =============================================================================

_CAPABILITIES_REDIS_KEY = "hirejudge:llm:capabilities_v1"
_CAPABILITIES_MEM_CACHE: dict[str, dict[str, Any]] | None = None


@dataclass
class ToolCallItem:
    id: str
    name: str
    arguments: dict[str, Any]
    parse_error: str | None = None


@dataclass
class AssistantTurn:
    content: str = ""
    reasoning: str = ""
    tool_calls: list[ToolCallItem] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    streamed: bool = False
    finish_reason: str | None = None


MockToolLlmHandler = Callable[
    [list[dict[str, Any]], list[dict[str, Any]]],
    Awaitable[AssistantTurn] | AssistantTurn,
]
_MOCK_TOOL_LLM_HANDLER: MockToolLlmHandler | None = None


def set_mock_tool_llm_handler(handler: MockToolLlmHandler | None) -> None:
    """仅供自动化单元与安全测试注入确定性假模型响应。"""
    global _MOCK_TOOL_LLM_HANDLER
    _MOCK_TOOL_LLM_HANDLER = handler


async def get_model_capabilities_map() -> dict[str, dict[str, Any]]:
    global _CAPABILITIES_MEM_CACHE
    if _CAPABILITIES_MEM_CACHE is not None:
        return _CAPABILITIES_MEM_CACHE

    if cache_client.is_available:
        cached = await cache_client.get_json(_CAPABILITIES_REDIS_KEY)
        if isinstance(cached, dict) and cached:
            _CAPABILITIES_MEM_CACHE = cached
            return cached

    local_file = Path(__file__).resolve().parents[1] / "uploads" / ".llm_capabilities.json"
    if local_file.exists():
        try:
            loaded = json.loads(local_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                _CAPABILITIES_MEM_CACHE = loaded
                return loaded
        except Exception:
            pass

    _CAPABILITIES_MEM_CACHE = {}
    return _CAPABILITIES_MEM_CACHE


def _parse_json_tool_simulation(raw_content: str) -> AssistantTurn | None:
    """解析 JSON 模拟工具调用响应：支持 {"tool_calls": [...]} 或 {"final": "..."}。"""
    parsed = _extract_json_object(raw_content)
    if parsed is None:
        text = (raw_content or "").strip()
        if text:
            return AssistantTurn(content=text, tool_calls=[])
        return None

    raw_calls = parsed.get("tool_calls")
    if isinstance(raw_calls, list) and raw_calls:
        items: list[ToolCallItem] = []
        for idx, item in enumerate(raw_calls, start=1):
            if not isinstance(item, dict) or not item.get("name"):
                continue
            raw_args = item.get("arguments", item.get("args", {}))
            if isinstance(raw_args, dict):
                items.append(
                    ToolCallItem(
                        id=str(item.get("id") or f"sim_call_{idx}"),
                        name=str(item["name"]).strip(),
                        arguments=raw_args,
                    )
                )
            elif isinstance(raw_args, str):
                try:
                    arg_dict = json.loads(raw_args)
                    items.append(
                        ToolCallItem(
                            id=str(item.get("id") or f"sim_call_{idx}"),
                            name=str(item["name"]).strip(),
                            arguments=arg_dict if isinstance(arg_dict, dict) else {},
                        )
                    )
                except Exception as exc:
                    items.append(
                        ToolCallItem(
                            id=str(item.get("id") or f"sim_call_{idx}"),
                            name=str(item["name"]).strip(),
                            arguments={},
                            parse_error=f"JSON 参数解析失败: {exc}",
                        )
                    )
        if items:
            return AssistantTurn(content=str(parsed.get("thought") or ""), tool_calls=items)

    final_txt = parsed.get("final") or parsed.get("answer") or parsed.get("content")
    if isinstance(final_txt, str):
        return AssistantTurn(content=final_txt, tool_calls=[])
    return AssistantTurn(content=json.dumps(parsed, ensure_ascii=False), tool_calls=[])


def _build_simulation_messages(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """将含 tool 角色与 tool_calls 的消息序列折叠为纯 system/user/assistant JSON 模拟协议。"""
    tools_json = json.dumps(tools, ensure_ascii=False)
    sim_instruction = (
        "\n\n【工具调用 JSON 协议】\n"
        f"可用工具定义：{tools_json}\n"
        "若需调用工具，请仅输出 JSON：{\"tool_calls\": [{\"name\": \"工具名\", \"arguments\": {...}}]}；\n"
        "若已完成分析可直接回答，请仅输出 JSON：{\"final\": \"你的最终 Markdown 回复\"}。"
    )
    converted: list[dict[str, str]] = []
    for idx, m in enumerate(messages):
        role = m.get("role", "user")
        content = str(m.get("content") or "")
        if role == "system":
            converted.append({"role": "system", "content": content + (sim_instruction if idx == 0 and tools else "")})
        elif role == "tool":
            converted.append(
                {
                    "role": "user",
                    "content": f"[工具执行结果 call_id={m.get('tool_call_id', '')}]: {content}",
                }
            )
        elif role == "assistant" and m.get("tool_calls"):
            converted.append(
                {
                    "role": "assistant",
                    "content": json.dumps({"tool_calls": m["tool_calls"]}, ensure_ascii=False),
                }
            )
        else:
            converted.append({"role": role if role in ("user", "assistant") else "user", "content": content})
    return converted


_STREAM_PII_GUARD_WINDOW = 28


def _parse_raw_tool_call_arguments(call_id: str, fn_name: str, raw_args: Any) -> ToolCallItem:
    try:
        loaded_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        if not isinstance(loaded_args, dict):
            return ToolCallItem(
                id=call_id,
                name=fn_name,
                arguments={},
                parse_error="工具参数必须是 JSON Object",
            )
        return ToolCallItem(id=call_id, name=fn_name, arguments=loaded_args)
    except Exception as parse_exc:
        return ToolCallItem(
            id=call_id,
            name=fn_name,
            arguments={},
            parse_error=f"工具参数 JSON 解析错误: {parse_exc}",
        )


async def call_llm_with_tools(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    *,
    temperature: float = 0.0,
    max_tokens: int = 1600,
    preferred_model: str | None = None,
    force_json_simulation: bool = False,
    taint: TaintState | None = None,
    enable_thinking: bool = False,
    on_text_delta: Callable[[str], Awaitable[None]] | None = None,
    on_thinking_delta: Callable[[str], Awaitable[None]] | None = None,
    on_tool_calls_started: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[str, AssistantTurn] | None:
    """
    多智能体循环专用工具调用入口：
    1. 出网前强制执行 scrub_outbound_llm_messages 隐私断言（AGENT-3）；
    2. 兼容测试桩（set_mock_tool_llm_handler）；
    3. 按探测能力优先走原生 OpenAI tools / tool_calls，不支持时无缝回退 JSON 模拟协议；
    4. 沿用天翼 AI -> 阿里云百炼免费额度有序轮换与 402 自动熔断。
    """
    global _LAST_ACTIVE_SLOT

    safe_messages = scrub_outbound_llm_messages(messages, taint=taint)
    tool_list = list(tools or [])

    if _MOCK_TOOL_LLM_HANDLER is not None:
        res = _MOCK_TOOL_LLM_HANDLER(safe_messages, tool_list)
        turn = await res if asyncio.iscoroutine(res) else res
        if turn.prompt_tokens == 0:
            turn.prompt_tokens = max(10, sum(len(str(m.get("content") or "")) for m in safe_messages) // 3)
            turn.completion_tokens = max(5, len(turn.content) // 3 + len(turn.tool_calls) * 24)
        return ("mock/tool-llm", turn)

    slots = get_settings().ordered_model_slots
    if not slots:
        return None

    pool_ids = [s.slot_id for s in slots]
    exhausted_map = await _sync_exhausted_from_redis()
    if all(sid in exhausted_map for sid in pool_ids):
        raise AllFreeModelsExhaustedError(pool_ids)

    ordered_candidates: list[ModelSlot] = []
    if preferred_model:
        matched = _match_preferred_slot(slots, preferred_model)
        if matched is not None:
            ordered_candidates.append(matched)
    for s in slots:
        if all(existing.slot_id != s.slot_id for existing in ordered_candidates):
            ordered_candidates.append(s)

    candidates = [s for s in ordered_candidates if s.slot_id not in exhausted_map]
    if not candidates:
        raise AllFreeModelsExhaustedError(pool_ids)

    cap_map = await get_model_capabilities_map()

    for _attempt_round in range(2):
        saw_transient_429 = False
        active_candidates = [s for s in candidates if s.slot_id not in exhausted_map]
        if not active_candidates:
            break
        for slot in active_candidates:
            t0 = time.perf_counter()
            client = _get_openai_client(slot)
            slot_cap = cap_map.get(slot.slot_id, {})
            use_native = (not force_json_simulation) and bool(slot_cap.get("native_tools", True))
            safe_temp = 0.0 if "kimi" in slot.model.lower() else temperature

            emitted_any_text = False
            try:
                if use_native:
                    kwargs: dict[str, Any] = {
                        "model": slot.model,
                        "temperature": safe_temp,
                        "max_tokens": max_tokens,
                        "messages": safe_messages,
                    }
                    if tool_list:
                        kwargs["tools"] = tool_list
                        kwargs["tool_choice"] = "auto"
                    if not enable_thinking:
                        extra_body = slot.thinking_extra_body
                        if extra_body:
                            kwargs["extra_body"] = dict(extra_body)

                    if on_text_delta is not None or on_thinking_delta is not None:
                        kwargs["stream"] = True
                        stream = await client.chat.completions.create(**kwargs)
                        content_parts: list[str] = []
                        reasoning_parts: list[str] = []
                        tc_builders: dict[int, dict[str, str]] = {}
                        pending_buf = ""
                        tool_calls_notified = False
                        p_tok = 0
                        c_tok = 0
                        finish_reason: str | None = None

                        async for chunk in stream:
                            usage = getattr(chunk, "usage", None)
                            if usage is not None:
                                p_tok = int(getattr(usage, "prompt_tokens", 0) or p_tok)
                                c_tok = int(getattr(usage, "completion_tokens", 0) or c_tok)
                            if not chunk.choices:
                                continue
                            choice0 = chunk.choices[0]
                            fr = getattr(choice0, "finish_reason", None)
                            if fr:
                                finish_reason = str(fr)
                            delta = choice0.delta

                            r_piece = getattr(delta, "reasoning_content", None) or ""
                            if r_piece:
                                reasoning_parts.append(r_piece)
                                if on_thinking_delta is not None:
                                    safe_r = scrub_output_pii(r_piece)
                                    if safe_r:
                                        await on_thinking_delta(safe_r)

                            delta_tcs = getattr(delta, "tool_calls", None) or []
                            if delta_tcs:
                                if not tool_calls_notified:
                                    tool_calls_notified = True
                                    if emitted_any_text and on_tool_calls_started is not None:
                                        await on_tool_calls_started("".join(content_parts))
                                    pending_buf = ""
                                for dtc in delta_tcs:
                                    tc_idx = int(getattr(dtc, "index", 0) or 0)
                                    entry = tc_builders.setdefault(tc_idx, {"id": "", "name": "", "arguments": ""})
                                    dtc_id = getattr(dtc, "id", None)
                                    if dtc_id:
                                        entry["id"] = str(dtc_id)
                                    fn = getattr(dtc, "function", None)
                                    if fn is not None:
                                        fn_name = getattr(fn, "name", None)
                                        if fn_name:
                                            entry["name"] += str(fn_name)
                                        fn_args = getattr(fn, "arguments", None)
                                        if fn_args:
                                            entry["arguments"] += str(fn_args)

                            piece = getattr(delta, "content", None) or ""
                            if piece:
                                content_parts.append(piece)
                                if not tc_builders and on_text_delta is not None:
                                    pending_buf += piece
                                    if len(pending_buf) > _STREAM_PII_GUARD_WINDOW:
                                        safe_buf = scrub_output_pii(pending_buf)
                                        if len(safe_buf) > _STREAM_PII_GUARD_WINDOW:
                                            emit_part = safe_buf[:-_STREAM_PII_GUARD_WINDOW]
                                            pending_buf = safe_buf[-_STREAM_PII_GUARD_WINDOW:]
                                            if emit_part:
                                                emitted_any_text = True
                                                await on_text_delta(emit_part)
                                        else:
                                            pending_buf = safe_buf

                        parsed_calls: list[ToolCallItem] = []
                        for pos, tc_idx in enumerate(sorted(tc_builders.keys()), start=1):
                            entry = tc_builders[tc_idx]
                            fn_name = entry["name"].strip()
                            if not fn_name:
                                continue
                            call_id = entry["id"] or f"call_{pos}"
                            raw_args = entry["arguments"] or "{}"
                            parsed_calls.append(_parse_raw_tool_call_arguments(call_id, fn_name, raw_args))

                        if not parsed_calls and pending_buf and on_text_delta is not None:
                            tail = scrub_output_pii(pending_buf)
                            if tail:
                                emitted_any_text = True
                                await on_text_delta(tail)

                        full_text = "".join(content_parts)
                        full_reasoning = "".join(reasoning_parts)
                        if p_tok == 0:
                            p_tok = max(10, sum(len(str(m.get("content") or "")) for m in safe_messages) // 3)
                        if c_tok == 0:
                            c_tok = max(5, (len(full_text) + len(full_reasoning)) // 3 + len(parsed_calls) * 20)

                        _LAST_ACTIVE_SLOT = slot.slot_id
                        return (
                            slot.slot_id,
                            AssistantTurn(
                                content=full_text,
                                reasoning=full_reasoning,
                                tool_calls=parsed_calls,
                                prompt_tokens=p_tok,
                                completion_tokens=c_tok,
                                streamed=(not parsed_calls and emitted_any_text),
                                finish_reason=finish_reason,
                            ),
                        )

                    resp = await client.chat.completions.create(**kwargs)
                    choice0 = resp.choices[0]
                    msg = choice0.message
                    resp_finish = str(getattr(choice0, "finish_reason", "") or "") or None
                    raw_tcs = getattr(msg, "tool_calls", None) or []
                    parsed_calls = []
                    for idx, tc in enumerate(raw_tcs, start=1):
                        fn = getattr(tc, "function", None)
                        if fn is None:
                            continue
                        fn_name = str(getattr(fn, "name", "") or "").strip()
                        raw_args = getattr(fn, "arguments", "") or "{}"
                        parsed_calls.append(
                            _parse_raw_tool_call_arguments(
                                str(getattr(tc, "id", None) or f"call_{idx}"),
                                fn_name,
                                raw_args,
                            )
                        )

                    usage = getattr(resp, "usage", None)
                    p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
                    c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
                    if p_tok == 0:
                        p_tok = max(10, sum(len(str(m.get("content") or "")) for m in safe_messages) // 3)
                    if c_tok == 0:
                        c_tok = max(5, len(msg.content or "") // 3 + len(parsed_calls) * 20)

                    _LAST_ACTIVE_SLOT = slot.slot_id
                    return (
                        slot.slot_id,
                        AssistantTurn(
                            content=msg.content or "",
                            reasoning=str(getattr(msg, "reasoning_content", None) or ""),
                            tool_calls=parsed_calls,
                            prompt_tokens=p_tok,
                            completion_tokens=c_tok,
                            finish_reason=resp_finish,
                        ),
                    )
                else:
                    sim_msgs = _build_simulation_messages(safe_messages, tool_list)
                    kwargs = {
                        "model": slot.model,
                        "temperature": safe_temp,
                        "max_tokens": max_tokens,
                        "messages": sim_msgs,
                    }
                    extra_body = slot.thinking_extra_body
                    if extra_body:
                        kwargs["extra_body"] = dict(extra_body)
                    resp = await client.chat.completions.create(**kwargs)
                    raw_txt = resp.choices[0].message.content or ""
                    sim_turn = _parse_json_tool_simulation(raw_txt)
                    if sim_turn is not None:
                        usage = getattr(resp, "usage", None)
                        sim_turn.prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 100)
                        sim_turn.completion_tokens = int(getattr(usage, "completion_tokens", 0) or 50)
                        _LAST_ACTIVE_SLOT = slot.slot_id
                        return (slot.slot_id, sim_turn)
            except Exception as exc:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                status_code = getattr(exc, "status_code", None)
                err_str = str(exc)
                # 若部分模型槽位不支持大 max_tokens（如 >8192 报 400），自动回落到 8000 重试本槽位一次
                if (
                    status_code == 400
                    and max_tokens > 8000
                    and not emitted_any_text
                    and "max_tokens" in err_str.lower()
                ):
                    logger.info("Slot %s rejected max_tokens=%s, retrying with 8000", slot.slot_id, max_tokens)
                    retry_out = await call_llm_with_tools(
                        messages=messages,
                        tools=tools,
                        temperature=temperature,
                        max_tokens=8000,
                        preferred_model=slot.model,
                        force_json_simulation=force_json_simulation,
                        taint=taint,
                        enable_thinking=enable_thinking,
                        on_text_delta=on_text_delta,
                        on_thinking_delta=on_thinking_delta,
                        on_tool_calls_started=on_tool_calls_started,
                    )
                    if retry_out is not None:
                        return retry_out
                if is_quota_exhausted_error(exc):
                    reason = err_str
                    await mark_model_exhausted(slot.slot_id, reason)
                    exhausted_map[slot.slot_id] = reason
                    logger.warning(
                        "Tool-calling 模型 [%s] 额度已耗尽（latency_ms=%s），已自动熔断切换下一槽位: %s",
                        slot.slot_id,
                        elapsed_ms,
                        reason[:160],
                    )
                    continue
                if status_code == 429:
                    saw_transient_429 = True
                if status_code == 403 and ("无模型" in err_str or "访问权限" in err_str or "permission" in err_str.lower()):
                    # 仅当池内存在其他可用槽位时才熔断该 403 无权槽位；若是唯一配置槽位，不永久锁死 24h 以便权限恢复后即时可用
                    if len(active_candidates) > 1:
                        await mark_model_exhausted(slot.slot_id, err_str)
                        exhausted_map[slot.slot_id] = err_str
                    logger.warning(
                        "Tool-calling 模型 [%s] 返回 HTTP 403 无模型访问权限（latency_ms=%s）: %s",
                        slot.slot_id,
                        elapsed_ms,
                        err_str[:160],
                    )
                    continue
                logger.warning(
                    "Tool-calling failed on slot [%s, latency_ms=%s]: %s",
                    slot.slot_id,
                    elapsed_ms,
                    exc,
                )
                if emitted_any_text:
                    return None
                continue
        if saw_transient_429 and _attempt_round == 0:
            await asyncio.sleep(2.0)
            continue
        break

    if all(sid in exhausted_map for sid in pool_ids):
        raise AllFreeModelsExhaustedError(pool_ids)
    return None


async def call_dashscope_builtin_search(
    query: str,
    *,
    taint: TaintState | None = None,
) -> dict[str, Any] | None:
    """
    调用支持 enable_search 的百炼槽位（如 dashscope/qwen4-max）执行内置联网检索。
    检索词出网前强制通过 scrub_outbound_llm_messages 隐私断言。
    """
    slots = [s for s in get_settings().ordered_model_slots if s.provider == "dashscope"]
    if not slots:
        return None

    exhausted_map = await _sync_exhausted_from_redis()
    cap_map = await get_model_capabilities_map()

    preferred = sorted(
        [s for s in slots if s.slot_id not in exhausted_map],
        key=lambda s: (
            0 if cap_map.get(s.slot_id, {}).get("builtin_search") or "qwen4-max" in s.model else 1
        ),
    )
    safe_msgs = scrub_outbound_llm_messages(
        [
            {
                "role": "system",
                "content": (
                    "请基于最新联网检索结果客观回答用户查询，列出关键数据与信息来源名称。"
                    "严禁在输出中使用任何表情符号（Emoji）、图标符号或颜文字，保持正式客观的书面表达。"
                ),
            },
            {"role": "user", "content": query},
        ],
        taint=taint,
    )

    for slot in preferred:
        if "kimi" in slot.model.lower() or "omni" in slot.model.lower():
            if not cap_map.get(slot.slot_id, {}).get("builtin_search"):
                continue
        client = _get_openai_client(slot)
        extra = dict(slot.thinking_extra_body or {})
        extra["enable_search"] = True
        extra["search_options"] = {"forced_search": True}
        try:
            resp = await client.chat.completions.create(
                model=slot.model,
                temperature=0.1,
                max_tokens=900,
                messages=safe_msgs,
                extra_body=extra,
            )
            answer = (resp.choices[0].message.content or "").strip()
            if answer:
                return {
                    "provider": slot.slot_id,
                    "answer": answer,
                    "sourcesNote": "百炼内置联网检索（模型聚合摘要，未返回独立 URL 列表）",
                }
        except Exception as exc:
            if is_quota_exhausted_error(exc):
                await mark_model_exhausted(slot.slot_id, str(exc))
            logger.warning("DashScope builtin search failed on %s: %s", slot.slot_id, exc)
            continue
    return None


async def generate_thread_title_llm(user_message: str, assistant_answer: str) -> str | None:
    """
    轻量异步生成会话标题（关闭思考模式，低延迟 1~2s）：
    将用户首轮提问与助手回答提炼为 6~16 字的清晰中文标题，不带引号或末尾标点。
    """
    slots = get_settings().ordered_model_slots
    if not slots:
        return None
    exhausted_map = await _sync_exhausted_from_redis()
    candidates = [s for s in slots if s.slot_id not in exhausted_map]
    if not candidates:
        return None

    safe_q = scrub_output_pii((user_message or "").strip()[:400])
    safe_a = scrub_output_pii((assistant_answer or "").strip()[:500])
    prompt_messages = scrub_outbound_llm_messages(
        [
            {
                "role": "system",
                "content": (
                    "你是会话标题命名助手。请根据用户提问与助手回复，提炼一个简洁、自然、高信息密度的中文会话标题。\n"
                    "规则：\n"
                    "1. 长度严格控制在 6~16 个汉字（含英文/数字术语总长不超过 22 字符）；\n"
                    "2. 直击核心任务或主题（如「AI产品经理候选人横向对比」「个人简历 HTML 页面生成」「试用期社保政策查询」）；\n"
                    "3. 若用户输入存在乱码、误触或意图不清，请概括核心意图或澄清主题（如「套餐取消意图澄清」）；\n"
                    "4. 只输出标题纯文本本身，禁止包含任何表情符号（Emoji）、图标符号、颜文字、引号、书名号、序号、前缀（如「标题：」）或结尾句号。"
                ),
            },
            {
                "role": "user",
                "content": f"【用户提问】\n{safe_q}\n\n【助手回复摘要】\n{safe_a}",
            },
        ]
    )

    for slot in candidates:
        client = _get_openai_client(slot)
        kwargs: dict[str, Any] = {
            "model": slot.model,
            "temperature": 0.2,
            "max_tokens": 48,
            "messages": prompt_messages,
        }
        extra_body = slot.thinking_extra_body
        if extra_body:
            kwargs["extra_body"] = dict(extra_body)
        try:
            resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=8.0)
            raw = (resp.choices[0].message.content or "").strip()
            if raw:
                return raw.splitlines()[0].strip()
        except Exception as exc:
            if is_quota_exhausted_error(exc):
                await mark_model_exhausted(slot.slot_id, str(exc))
            logger.debug("Async thread title generation failed on %s: %s", slot.slot_id, exc)
            continue
    return None


async def analyze_image_with_vision_llm(
    image_bytes: bytes,
    mime: str = "image/png",
    hint: str = "",
) -> tuple[str, str] | None:
    """
    调用支持视觉输入的多模态模型提取图片中的文字、表格与关键信息。
    优先选择名称包含 omni / vl / vision 的槽位；若当前槽位不支持图片输入则自动尝试下一个槽位。
    """
    import base64

    settings = get_settings()
    slots = list(settings.ordered_model_slots)
    if not slots or not image_bytes:
        return None

    exhausted_map = await _sync_exhausted_from_redis()
    candidates = [s for s in slots if s.slot_id not in exhausted_map]
    if not candidates:
        return None

    def _vision_rank(s: ModelSlot) -> int:
        m = s.model.lower()
        if any(k in m for k in ("omni", "-vl", "vision", "gpt-4o", "gemini", "deepseek-v4")):
            return 0
        return 1

    ordered = sorted(candidates, key=_vision_rank)
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime};base64,{b64}"

    instruction = (
        "请准确识别并提取这张图片中的所有可见文字、表格数据、数字指标及核心信息，"
        "按清晰结构化的中文纯文本输出。严禁编造图中不存在的内容，严禁使用任何表情符号（Emoji）或颜文字。"
    )
    if hint:
        instruction += f"\n补充说明：{hint[:200]}"

    _NO_IMAGE_MARKERS = (
        "未附上图片",
        "没有附上图片",
        "无法看到该图片",
        "无法看到图片",
        "看不到图片",
        "不支持图片",
        "无法查看图片",
        "请您重新上传该图片",
        "cannot see the image",
        "no image attached",
    )

    for slot in ordered:
        client = _get_openai_client(slot)
        kwargs: dict[str, Any] = {
            "model": slot.model,
            "temperature": 0.1,
            "max_tokens": 1400,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": instruction},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
        }
        if slot.thinking_extra_body:
            kwargs["extra_body"] = dict(slot.thinking_extra_body)
        try:
            resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=25.0)
            raw = (resp.choices[0].message.content or "").strip()
            if not raw:
                continue
            lowered = raw.lower()
            if any(marker in raw or marker in lowered for marker in _NO_IMAGE_MARKERS):
                logger.info("Slot %s ignored image_url input, falling through to next slot", slot.slot_id)
                continue
            return slot.slot_id, scrub_output_pii(raw)
        except Exception as exc:
            if is_quota_exhausted_error(exc):
                await mark_model_exhausted(slot.slot_id, str(exc))
            logger.info("Vision image parse skipped on %s: %s", slot.slot_id, exc)
            continue
    return None


async def call_llm_json_for_artifact_patch(
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any] | None:
    """
    面向交互式办公作品「局部精修」与「运行期自愈」的 JSON 调用封装：
    复用跨平台免费模型槽位轮换、额度耗尽自动熔断及出网 PII 清洗中间件。
    """
    slots = get_settings().ordered_model_slots
    if not slots:
        return None
    exhausted_map = await _sync_exhausted_from_redis()
    candidates = [s for s in slots if s.slot_id not in exhausted_map]
    if not candidates:
        return None

    safe_messages = scrub_outbound_llm_messages(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
    )

    for slot in candidates:
        client = _get_openai_client(slot, timeout_seconds=55.0)
        kwargs: dict[str, Any] = {
            "model": slot.model,
            "temperature": 0.1,
            "max_tokens": 8000,
            "messages": safe_messages,
        }
        if slot.thinking_extra_body:
            kwargs["extra_body"] = dict(slot.thinking_extra_body)
        try:
            resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=60.0)
            msg = resp.choices[0].message
            content = msg.content or ""
            parsed = _extract_json_object(content)
            if parsed is None:
                reasoning_text = getattr(msg, "reasoning_content", None) or ""
                if reasoning_text:
                    parsed = _extract_json_object(reasoning_text)
            if parsed is not None:
                return parsed
        except Exception as exc:
            if is_quota_exhausted_error(exc):
                await mark_model_exhausted(slot.slot_id, str(exc))
            logger.warning("Artifact patch LLM call failed on %s: %s", slot.slot_id, exc)
            continue
    return None


