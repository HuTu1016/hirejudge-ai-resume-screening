import json
import re
from typing import Any
from openai import AsyncOpenAI
from core.config import get_settings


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
    单节点超时 10s，主模型失败自动切换备选模型；若未配置 API Key 或网络离线则返回 None，
    由各 Agent 执行基于原文证据的确定性规则抽取。
    """
    settings = get_settings()
    api_key = (settings.dashscope_api_key or "").strip()
    if not api_key or api_key.startswith("sk-your-"):
        return None

    client = AsyncOpenAI(
        api_key=api_key,
        base_url=settings.dashscope_base_url,
        timeout=10.0,
        max_retries=1,
    )
    candidates = [model or settings.primary_llm_model, settings.fallback_llm_model]
    for target_model in candidates:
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
            if parsed is not None:
                return parsed
        except Exception:
            continue
    return None
