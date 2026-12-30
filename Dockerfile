# 智筛 HireJudge — 魔搭创空间 (ModelScope Studio) / 单容器一体化生产镜像
# 多阶段构建：Node 打包 React 前端 + Python 3.12 (FastAPI + LangGraph) 同源托管，监听 0.0.0.0:7860

FROM node:22-alpine AS frontend-builder

WORKDIR /build/frontend

RUN npm config set registry https://registry.npmmirror.com

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY frontend/ ./
ENV VITE_API_BASE_URL=""
RUN npm run build


FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/ \
    PORT=7860 \
    FRONTEND_DIST_DIR=/app/frontend_dist \
    ALLOW_IFRAME_EMBED=true \
    LOW_MEMORY_MODE=true \
    UPLOAD_DIR=/tmp/uploads \
    REDIS_URL="" \
    ENABLE_API_DOCS=true \
    CORS_ALLOW_ORIGINS="https://www.modelscope.cn,https://modelscope.cn" \
    CORS_ALLOW_ORIGIN_REGEX="^https://.*\\.(ms\\.show|modelscope\\.cn|workers\\.dev)$"

WORKDIR /app

# 仅安装 libgomp1（约 135KB），全部 Python 依赖均命中 Linux manylinux 预编译轮子，无需 91MB build-essential
RUN (sed -i 's|deb.debian.org|mirrors.aliyun.com|g; s|security.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null || true) \
    && apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ uv \
    && python3 -c "import io, os, platform, tarfile, urllib.request; \
arch = 'arm64' if platform.machine().lower() in ('aarch64', 'arm64') else 'amd64'; \
ver = '1.0.101'; \
url = f'https://registry.npmmirror.com/-/binary/lark-cli/v{ver}/lark-cli-{ver}-linux-{arch}.tar.gz'; \
data = urllib.request.urlopen(url, timeout=60).read(); \
tf = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz'); \
member = next(m for m in tf.getmembers() if m.isfile() and os.path.basename(m.name) == 'lark-cli'); \
open('/usr/local/bin/lark-cli', 'wb').write(tf.extractfile(member).read()); \
os.chmod('/usr/local/bin/lark-cli', 0o755)" \
    && lark-cli --version \
    && (python3 -c "import io, os, platform, tarfile, urllib.request; \
arch = 'arm64' if platform.machine().lower() in ('aarch64', 'arm64') else 'amd64'; \
ver = 'v1.0.74'; \
url = f'https://gitee.com/dingtalk-real-ai/dingtalk-workspace-cli/releases/download/{ver}/dws-linux-{arch}.tar.gz'; \
data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'hirejudge-docker'}), timeout=90).read(); \
tf = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz'); \
member = next(m for m in tf.getmembers() if m.isfile() and os.path.basename(m.name) == 'dws'); \
open('/usr/local/bin/dws', 'wb').write(tf.extractfile(member).read()); \
os.chmod('/usr/local/bin/dws', 0o755)" \
    || python3 -c "import io, os, platform, tarfile, urllib.request; \
arch = 'arm64' if platform.machine().lower() in ('aarch64', 'arm64') else 'amd64'; \
ver = 'v1.0.74'; \
url = f'https://github.com/DingTalk-Real-AI/dingtalk-workspace-cli/releases/download/{ver}/dws-linux-{arch}.tar.gz'; \
data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'hirejudge-docker'}), timeout=90).read(); \
tf = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz'); \
member = next(m for m in tf.getmembers() if m.isfile() and os.path.basename(m.name) == 'dws'); \
open('/usr/local/bin/dws', 'wb').write(tf.extractfile(member).read()); \
os.chmod('/usr/local/bin/dws', 0o755)") \
    && dws --version \
    && python3 -c "import io, os, platform, tarfile, urllib.request; \
arch = 'arm64' if platform.machine().lower() in ('aarch64', 'arm64') else 'x64'; \
ver = '1.3.6'; \
url = f'https://registry.npmmirror.com/@wecom/cli-linux-{arch}/-/cli-linux-{arch}-{ver}.tgz'; \
data = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'hirejudge-docker'}), timeout=60).read(); \
tf = tarfile.open(fileobj=io.BytesIO(data), mode='r:gz'); \
member = next(m for m in tf.getmembers() if m.isfile() and os.path.basename(m.name) == 'wecom-cli'); \
open('/usr/local/bin/wecom-cli', 'wb').write(tf.extractfile(member).read()); \
os.chmod('/usr/local/bin/wecom-cli', 0o755)" \
    && wecom-cli --version

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/ ./
COPY --from=frontend-builder /build/frontend/dist /app/frontend_dist

RUN mkdir -p /tmp/uploads /app/uploads && chmod -R 777 /tmp/uploads /app/uploads

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=8s --start-period=45s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/api/v1/health', timeout=5)" || exit 1

CMD ["sh", "-c", "uv run --no-sync uvicorn main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1 --proxy-headers --forwarded-allow-ips='*' --loop core.loops:selector_loop_factory"]
