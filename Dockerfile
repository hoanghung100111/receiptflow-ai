FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.12.3 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ src/
RUN uv sync --frozen --no-dev

FROM python:3.12-slim AS runtime

RUN groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin appuser

WORKDIR /app

COPY --from=builder --chown=appuser:appgroup /app/.venv /app/.venv
COPY --chown=appuser:appgroup src/ src/
COPY --chown=appuser:appgroup configs/ configs/
COPY --chown=appuser:appgroup prompts/ prompts/
COPY --chown=appuser:appgroup data/manifests/ data/manifests/
COPY --chown=appuser:appgroup web/ web/

RUN mkdir -p /app/storage/receipts /app/data \
    && chown -R appuser:appgroup /app/storage /app/data

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=production \
    SERVICE_ROLE=unified \
    PORT=8000

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, sys, urllib.request; role=os.environ.get('SERVICE_ROLE','unified'); sys.exit(0) if role=='worker' else urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/health', timeout=3)"

CMD ["sh", "-c", "receiptflow serve --role ${SERVICE_ROLE:-unified} --host 0.0.0.0 --port ${PORT:-8000}"]
