# Production Dockerfile for FinQuery (Google Cloud Run)
FROM python:3.12-slim AS base

# Install uv for fast, reproducible dependency installs from uv.lock
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Install dependencies first (cached Docker layer)
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source
COPY src/ ./src/
RUN uv sync --frozen --no-dev

# Run as non-root user for container security
RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data /tmp/finquery_data \
    && chown -R appuser:appuser /app /tmp/finquery_data
USER appuser

ENV DATA_DIR="/tmp/finquery_data"

EXPOSE 8080

# Cloud Run injects $PORT (default 8080)
CMD ["sh", "-c", "exec uv run --no-sync uvicorn finquery.api.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
