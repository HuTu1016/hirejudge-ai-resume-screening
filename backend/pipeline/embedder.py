import hashlib
import math
import re

_WORD_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.-]*|[\u4e00-\u9fa5]")

# 预置领域语义簇锚点，使同领域技术词汇在 512 维特征空间具备更强的余弦聚集性
_SEMANTIC_CLUSTERS: list[tuple[int, set[str]]] = [
    (0, {"python", "fastapi", "django", "flask", "asyncio", "pydantic", "uvicorn", "后端", "服务端"}),
    (1, {"postgresql", "postgres", "pgvector", "sql", "redis", "数据库", "向量", "检索", "缓存"}),
    (2, {"langgraph", "langchain", "rag", "llm", "agent", "大模型", "智能体", "提示词", "向量检索"}),
    (3, {"react", "typescript", "javascript", "vue", "tailwind", "vite", "前端", "组件", "界面"}),
    (4, {"docker", "kubernetes", "k8s", "linux", "ci", "cd", "容器", "部署", "运维", "集群"}),
]


def _hash_to_index_and_sign(token: str, salt: str = "") -> tuple[int, float]:
    digest = hashlib.blake2b(f"{salt}:{token}".encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    idx = val % 512
    sign = 1.0 if ((val >> 10) & 1) == 0 else -1.0
    return idx, sign


def embed_text_512(text: str) -> tuple[list[float], bool]:
    """
    生成 512 维 L2 归一化特征向量 (VECTOR(512))。
    返回 (vector_512, vector_degraded)：
    当本地未缓存 BAAI/bge-small-zh-v1.5 权重时，采用确定性多粒度特征哈希 + 领域语义簇投影，
    并如实返回 vector_degraded=True。
    """
    vec = [0.0] * 512
    cleaned = (text or "").strip().lower()
    if not cleaned:
        vec[0] = 1.0
        return vec, True

    tokens = _WORD_TOKEN_RE.findall(cleaned)
    for tok in tokens:
        idx1, s1 = _hash_to_index_and_sign(tok, "u1")
        idx2, s2 = _hash_to_index_and_sign(tok, "u2")
        weight = 2.0 if len(tok) > 1 else 1.0
        vec[idx1] += s1 * weight
        vec[idx2] += s2 * (weight * 0.5)

    # 中文双字词与英文相邻 Bigram
    for i in range(len(tokens) - 1):
        bg = f"{tokens[i]}_{tokens[i + 1]}"
        idx, sign = _hash_to_index_and_sign(bg, "bg")
        vec[idx] += sign * 1.25

    # 领域语义簇投影增强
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
        return vec, True

    normalized = [round(v / norm, 6) for v in vec]
    return normalized, True


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1))
    n2 = math.sqrt(sum(b * b for b in v2))
    if n1 < 1e-9 or n2 < 1e-9:
        return 0.0
    return round(dot / (n1 * n2), 4)
