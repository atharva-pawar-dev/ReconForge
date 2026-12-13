# Multi-stage local-first Dockerfile for ReconForge v2.0
# Stage 1: Build static operational React frontend
FROM node:24-alpine AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Minimal non-root Python + DuckDB runtime
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RECONFORGE_HOST=0.0.0.0 \
    RECONFORGE_PORT=8000 \
    RECONFORGE_AUTH_MODE=token \
    RECONFORGE_AUTH_AUTO_INIT=0 \
    RECONFORGE_DATA_ROOT=/app/data \
    RECONFORGE_RUNS_ROOT=/app/runs

WORKDIR /app

# Patch OS security updates, install OpenSSL for encrypted backups & create unprivileged user
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends openssl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -r reconforge && useradd -r -g reconforge -d /app reconforge \
    && mkdir -p /app/data /app/runs /app/logs \
    && chown -R reconforge:reconforge /app

COPY requirements-runtime-lock.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements-runtime-lock.txt \
    && pip uninstall -y setuptools wheel pip \
    && rm -rf /root/.cache

COPY backend/ ./backend/
COPY cli.py file_comp_optimized.py ./
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist
RUN chown -R reconforge:reconforge /app

USER reconforge
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request, sys; r = urllib.request.urlopen('http://127.0.0.1:8000/api/ready', timeout=3); sys.exit(0 if r.status == 200 else 1)"

CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
