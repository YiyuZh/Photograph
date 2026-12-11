# 构建上下文是仓库根目录：docker compose -f server/docker-compose.yml build
FROM python:3.12-slim

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG APP_UID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH

RUN pip install "uv>=0.10,<1"

WORKDIR /app

# 先只装依赖，代码改动时可以复用这一层
COPY pyproject.toml uv.lock ./
COPY contract/pyproject.toml contract/pyproject.toml
COPY preprocessor/pyproject.toml preprocessor/pyproject.toml
COPY server/pyproject.toml server/pyproject.toml
RUN uv sync --frozen --no-dev --package zhishe-server --no-install-workspace

COPY contract contract
COPY server server
RUN uv sync --frozen --no-dev --package zhishe-server \
    && useradd --uid ${APP_UID} --no-create-home --shell /usr/sbin/nologin zhishe \
    && mkdir -p /app/server/data \
    && chown zhishe /app/server/data

USER zhishe
WORKDIR /app/server
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"

CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
