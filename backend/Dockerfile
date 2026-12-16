# 智筛 (HireJudge) 后端生产容器镜像（Python 3.12 + uv + 非 root 运行）
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    HF_ENDPOINT=https://hf-mirror.com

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

RUN useradd -m -u 10001 hirejudge \
    && mkdir -p /app/uploads /tmp/uploads \
    && chown -R hirejudge:hirejudge /app /tmp/uploads

USER hirejudge

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --start-period=25s --retries=3 \
    CMD sh -c 'curl -fsS http://127.0.0.1:${PORT:-8000}/api/v1/health || exit 1'

CMD ["sh", "-c", "uv run --no-sync uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*' --loop core.loops:selector_loop_factory"]
