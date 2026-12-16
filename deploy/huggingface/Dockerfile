# 智筛 HireJudge — Hugging Face Spaces (Docker, 2 vCPU + 16 GB RAM Free) 生产镜像
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PORT=7860 \
    HOME=/home/user \
    HF_HOME=/tmp/hf_cache \
    FASTEMBED_CACHE_PATH=/tmp/fastembed_cache \
    UPLOAD_DIR=/tmp/uploads \
    REDIS_URL="" \
    CORS_ALLOW_ORIGIN_REGEX="^https://.*\\.(workers\\.dev|pages\\.dev|vercel\\.app)$"

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgomp1 \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY . .

# Hugging Face Spaces 强制以非 root UID 1000 运行，提前准备全部可写缓存与上传目录
RUN useradd -m -u 1000 user \
    && mkdir -p /tmp/hf_cache /tmp/fastembed_cache /tmp/uploads /app/uploads \
    && chown -R user:user /app /tmp/hf_cache /tmp/fastembed_cache /tmp/uploads /home/user

USER user

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=8s --start-period=45s --retries=3 \
    CMD curl -fsS http://127.0.0.1:7860/api/v1/health || exit 1

CMD ["sh", "-c", "uv run --no-sync uvicorn main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1 --proxy-headers --forwarded-allow-ips='*' --loop core.loops:selector_loop_factory"]
