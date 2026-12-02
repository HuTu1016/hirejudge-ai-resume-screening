import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Any
from openai import AsyncOpenAI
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
    "免费额度已用完",
    "免费额度已耗尽",
    "免费额度不足",
    "额度已用完",
    "额度已耗尽",
    "额度不足",
    "余额不足",
    "欠费",
)


def is_llm_configured() -> bool:
    """检查当前环境是否配置了至少一个有效的跨平台 API Key（天翼 AI 或阿里云百炼）。"""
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


def _get_openai_client(slot: ModelSlot) -> AsyncOpenAI:
    timeout = float(get_settings().llm_timeout_seconds)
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
            timeout=timeout,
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
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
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
        client = _get_openai_client(slot)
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
) -> dict[str, Any] | None:
    """兼容原有签名：返回解析后的 JSON 字典；全部免费额度耗尽时抛出 AllFreeModelsExhaustedError。"""
    res = await call_llm_json_with_model(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        preferred_model=model,
        allow_rotation=True,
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
            kwargs: dict[str, Any] = {
                "model": slot.model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "messages": messages,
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

