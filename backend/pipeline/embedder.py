import hashlib
import importlib.util
import logging
import math
import os
import re
from typing import Any

from core.config import get_settings

logger = logging.getLogger(__name__)

_WORD_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.-]*|[\u4e00-\u9fa5]")

# 离线/异常降级兜底语义簇（仅在 BAAI/bge-small-zh-v1.5 本地 ONNX 模型无法加载时启用）
_SEMANTIC_CLUSTERS: list[tuple[int, set[str]]] = [
    (0, {"python", "fastapi", "django", "flask", "asyncio", "pydantic", "uvicorn", "后端", "服务端"}),
    (1, {"postgresql", "postgres", "pgvector", "sql", "redis", "数据库", "向量", "检索", "缓存"}),
    (2, {"langgraph", "langchain", "rag", "llm", "agent", "大模型", "智能体", "提示词", "向量检索"}),
    (3, {"react", "typescript", "javascript", "vue", "tailwind", "vite", "前端", "组件", "界面"}),
    (4, {"docker", "kubernetes", "k8s", "linux", "ci", "cd", "容器", "部署", "运维", "集群"}),
]

_FASTEMBED_MODEL: Any | None = None
_FASTEMBED_FAILED: bool = False


def _get_bge_model() -> Any | None:
    """单例加载本地轻量 ONNX 语义向量模型 BAAI/bge-small-zh-v1.5 (512维)。"""
    global _FASTEMBED_MODEL, _FASTEMBED_FAILED
    if get_settings().low_memory_mode:
        return None
    if _FASTEMBED_MODEL is not None:
        return _FASTEMBED_MODEL
    if _FASTEMBED_FAILED:
        return None
    try:
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        from fastembed import TextEmbedding

        model_name = get_settings().embedding_model.strip() or "BAAI/bge-small-zh-v1.5"
        _FASTEMBED_MODEL = TextEmbedding(model_name=model_name)
        logger.info("Loaded local ONNX semantic embedding model: %s", model_name)
        return _FASTEMBED_MODEL
    except Exception as exc:
        _FASTEMBED_FAILED = True
        logger.warning("无法加载本地语义向量模型 BAAI/bge-small-zh-v1.5，将降级为特征哈希: %s", exc)
        return None


def _hash_to_index_and_sign(token: str, salt: str = "") -> tuple[int, float]:
    digest = hashlib.blake2b(f"{salt}:{token}".encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % 512
    sign = 1.0 if ((val >> 10) & 1) == 0 else -1.0
    return idx, sign


def _fallback_hash_embed_512(cleaned: str) -> list[float]:
    vec = [0.0] * 512
    tokens = _WORD_TOKEN_RE.findall(cleaned)
    for tok in tokens:
        idx1, s1 = _hash_to_index_and_sign(tok, "u1")
        idx2, s2 = _hash_to_index_and_sign(tok, "u2")
        weight = 2.0 if len(tok) > 1 else 1.0
        vec[idx1] += s1 * weight
        vec[idx2] += s2 * (weight * 0.5)

    for i in range(len(tokens) - 1):
        bg = f"{tokens[i]}_{tokens[i + 1]}"
        idx, sign = _hash_to_index_and_sign(bg, "bg")
        vec[idx] += sign * 1.25

    token_set = set(tokens)
    for cluster_id, keywords in _SEMANTIC_CLUSTERS:
        hits = sum(1 for kw in keywords if kw in cleaned or kw in token_set)
        if hits > 0:
            base_dim = (cluster_id * 16) % 512
            for offset in range(8):
                vec[(base_dim + offset) % 512] += hits * 1.8

    norm = math.sqrt(sum(v * v for v in vec))
    if norm < 1e-9:
        vec[0] = 1.0
        return vec
    return [round(v / norm, 6) for v in vec]


def embed_text_512(text: str) -> tuple[list[float], bool]:
    """
    生成 512 维 L2 归一化语义向量 (VECTOR(512))。
    返回 (vector_512, vector_degraded)：
    - 优先使用本地 ONNX BAAI/bge-small-zh-v1.5 真实中文语义向量，返回 vector_degraded=False；
    - 若模型不可用则优雅降级为确定性特征哈希，并如实返回 vector_degraded=True。
    """
    cleaned = (text or "").strip()
    if not cleaned:
        vec = [0.0] * 512
        vec[0] = 1.0
        return vec, True

    model = _get_bge_model()
    if model is not None:
        try:
            raw_vec = next(iter(model.embed([cleaned[:2000]])))
            floats = [float(x) for x in raw_vec]
            if len(floats) == 512:
                norm = math.sqrt(sum(v * v for v in floats))
                if norm > 1e-9:
                    return [round(v / norm, 6) for v in floats], False
        except Exception as exc:
            logger.warning("BGE-512 向量推理失败，本次回退确定性哈希: %s", exc)

    return _fallback_hash_embed_512(cleaned.lower()), True


def get_embedding_status() -> dict[str, Any]:
    """返回本地 512 维语义向量引擎当前真实加载状态（使用 find_spec 避免 /health 误将 ONNX 加载进内存）。"""
    settings = get_settings()
    model_name = settings.embedding_model.strip() or "BAAI/bge-small-zh-v1.5"
    if settings.low_memory_mode:
        return {
            "model": model_name,
            "dimensions": 512,
            "engine": "hash_low_memory_mode",
            "vectorDegraded": True,
        }
    if _FASTEMBED_MODEL is not None:
        return {
            "model": model_name,
            "dimensions": 512,
            "engine": "fastembed_onnx",
            "vectorDegraded": False,
        }
    if _FASTEMBED_FAILED:
        return {
            "model": model_name,
            "dimensions": 512,
            "engine": "hash_fallback",
            "vectorDegraded": True,
        }
    if importlib.util.find_spec("fastembed") is not None:
        return {
            "model": model_name,
            "dimensions": 512,
            "engine": "fastembed_onnx_ready",
            "vectorDegraded": False,
        }
    return {
        "model": model_name,
        "dimensions": 512,
        "engine": "hash_fallback",
        "vectorDegraded": True,
    }


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    if n1 < 1e-9 or n2 < 1e-9:
        return 0.0
    return round(dot / (n1 * n2), 4)
