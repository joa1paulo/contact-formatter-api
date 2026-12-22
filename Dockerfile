# --- Stage 1: Build dependencies & pre-install DuckDB httpfs ---
FROM python:3.13-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install runtime dependencies in a cached layer before copying source code
COPY pyproject.toml ./
RUN python -c "import subprocess, sys, tomllib; deps = tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']; subprocess.check_call([sys.executable, '-m', 'pip', 'install', '--no-cache-dir', *deps])"

# Pre-install DuckDB httpfs extension so non-root runtime never downloads extensions on startup
RUN mkdir -p /opt/duckdb_extensions && \
    python -c "import duckdb; con = duckdb.connect(); con.execute(\"SET extension_directory='/opt/duckdb_extensions'\"); con.execute('INSTALL httpfs'); con.close()"

# Install the application package without re-downloading dependencies
COPY src ./src
RUN pip install --no-cache-dir --no-deps .

# --- Stage 2: Minimal non-root runtime ---
FROM python:3.13-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    DUCKDB_EXTENSION_DIR="/opt/duckdb_extensions" \
    PORT=8000

WORKDIR /app

RUN groupadd --system appgroup && useradd --system --gid appgroup --create-home appuser

COPY --from=builder --chown=appuser:appgroup /opt/venv /opt/venv
COPY --from=builder --chown=appuser:appgroup /opt/duckdb_extensions /opt/duckdb_extensions

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=5 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/health', timeout=2)"

CMD ["sh", "-c", "uvicorn br_contact_formatter.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
