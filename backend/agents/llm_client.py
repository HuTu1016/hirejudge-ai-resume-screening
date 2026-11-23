import json
import logging
import re
import time
from typing import Any
from openai import AsyncOpenAI
from core.config import get_settings

logger = logging.getLogger(__name__)


def is_llm_configured() -> bool:
    """检查当前环境是否配置了有效的 DashScope 大模型 API Key。"""
    key = (get_settings().dashscope_api_key or "").strip()
    return bool(key) and not key.startswith("sk-your-")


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
        return None


async def call_llm_json(
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
) -> dict[str, Any] | None:
    """
    调用阿里云百炼 DashScope (OpenAI 兼容接口) 获取结构化 JSON。
    单节点超时 10s，主模型失败自动切换备选模型；若未配置 API Key 或网络不可达则记录日志并返回 None，
    由各 Agent 执行基于原文证据的确定性规则抽取。
    """
    if not is_llm_configured():
        logger.debug("DASHSCOPE_API_KEY not configured; using deterministic rule engine.")
        return None

    settings = get_settings()
    client = AsyncOpenAI(
        api_key=settings.dashscope_api_key.strip(),
        base_url=settings.dashscope_base_url,
        timeout=10.0,
        max_retries=1,
    )
    candidates = [model] if model else [settings.primary_model, settings.dash_fallback_model]
    for target_model in candidates:
        if not target_model:
            continue
        t0 = time.perf_counter()
        try:
            resp = await client.chat.completions.create(
                model=target_model,
                temperature=0.0,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            content = resp.choices[0].message.content or ""
            parsed = _extract_json_object(content)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if parsed is not None:
                logger.info("LLM call succeeded [model=%s, latency_ms=%s]", target_model, elapsed_ms)
                return parsed
            logger.warning("LLM returned non-JSON response [model=%s, latency_ms=%s]", target_model, elapsed_ms)
        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            logger.warning("LLM call failed [model=%s, latency_ms=%s]: %s", target_model, elapsed_ms, exc)
            continue
    return None
