# syntax=docker/dockerfile:1
# Legacy single-container build. Compose/CD now use Dockerfile.api and Dockerfile.frontend.

# Build React; Node is not needed in the final image.
FROM node:22-bookworm-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Match .python-version and install only locked runtime dependencies.
FROM python:3.14.0-slim-bookworm AS python-build
COPY --from=ghcr.io/astral-sh/uv:0.11.26 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --locked --no-dev --no-cache

FROM python:3.14.0-slim-bookworm AS runtime
WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8501 \
    CHROMA_MODE=persistent \
    CHROMA_PATH=/app/DataBase/chroma_data

RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home app
COPY --from=python-build /app/.venv /app/.venv
COPY --chown=app:app app_tracing.py ./
COPY --chown=app:app Recommendation/ ./Recommendation/
COPY --chown=app:app DataBase/ ./DataBase/
# Explicit copy makes a missing database in the CI build context an error.
COPY --chown=app:app DataBase/chroma_data/ ./DataBase/chroma_data/
COPY --from=frontend-build --chown=app:app /frontend/dist ./frontend/dist
RUN test -s /app/DataBase/chroma_data/chroma.sqlite3

USER app
EXPOSE 8501
# Python is already installed; curl is not required for the health check.
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('APP_PORT', '8501') + '/healthz', timeout=3); raise SystemExit(0 if r.status == 200 else 1)"]
CMD ["python", "-m", "DataBase.ui"]
