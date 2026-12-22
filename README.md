<p align="right">
  <strong>English</strong> | <a href="./README.pt-BR.md">Português (BR)</a>
</p>

# Contact Formatter API

Containerized **FastAPI** web service and conversational dashboard for **Brazilian WhatsApp phone normalization (E.164)**, **BRL currency standardization**, and **S3/Cloudflare R2 Parquet list storage** powered by **DuckDB**.

Designed from the ground up to operate comfortably inside **512 MB RAM containers**, remain **100% cloud-agnostic**, and be verified through a **3-level automated test pyramid** (static lint, unit/HTTP integration tests, and full Docker Compose end-to-end smoke tests against a local S3-compatible server).

## Architecture

```mermaid
flowchart TD
    UI["Web Dashboard (3-Tab UI) / Health Monitor"] -->|"HMAC Cookie or /health"| Auth["Auth Middleware (HMAC-SHA256)"]
    Auth -->|"Public: /health, /login, /logout, /static/*"| Pub["Health & Auth Routers"]
    Auth -->|"Protected: /, /api/preview, /api/process, /api/r2/*"| API["Files & Storage Routers"]
    API -->|"Semaphore(1) memory guard"| Services["Service Layer (phone, currency, r2)"]
    Services -->|"Streaming CSV/XLSX/ZIP"| IO["I/O Layer (reader, analyzer, exporter)"]
    Services -->|"Pure rules"| Domain["Domain Layer (E.164 BR, integer cents, streaming merge)"]
    Services -->|"Parquet ZSTD + columnar projection"| Storage["Storage Layer (boto3 + DuckDB httpfs)"]
    Storage -->|"S3v4 Path-Style"| Bucket[("Cloudflare R2 (Prod) / RustFS S3 (Local & E2E)")]
```

## Key Features

- **Low-Memory Streaming I/O:** Incremental text decoding (`UTF-8`, `UTF-16`, `cp1252`), automatic delimiter detection (`,`, `;`, `\t`), `openpyxl` `read_only=True` streaming, and `SpooledTemporaryFile` disk spilling above `4 MB`.
- **Brazilian Phone Normalization (E.164):** Validates official Brazilian DDDs, enforces the 9th-digit mobile rule, separates landlines (`fixos.csv`), flags invalid/foreign/scientific-notation numbers (`invalidos.csv`), deduplicates while preserving names, and supports **manual phone column override**.
- **Direct Cross-Reference Against Saved Cloud Tags:** Remove already-contacted leads using either a second uploaded spreadsheet **or directly against any saved Parquet tag in R2/S3** using DuckDB columnar projection pushdown (reading only phone and name columns).
- **BRL Currency Formatting:** Parses values as integer cents with zero floating-point drift (`R$ 1.234,56`, `1234.5`, `(50,00)` -> `1.234,56`), enforces `MAX_LINHAS`, and preserves the input CSV delimiter (`;` remains `;` for Brazilian Excel).
- **S3 / Cloudflare R2 Parquet Storage + DuckDB:** Persists batches as ZSTD-compressed Parquet under `tags/{slug}/`, supports schema evolution (`union_by_name=true`), deduplicates on read by latest batch per phone, exports consolidated CSVs, and triggers background compaction above 15 batches.
- **Stateless HMAC Admin Authentication:** Protects dashboard and `/api/*` endpoints with an `HttpOnly`, `SameSite=Strict`, proxy-aware `Secure` session cookie (12h TTL). Public `GET /health` returns `{"status": "UP"}`.
- **Conversational 3-Tab Dashboard:** Clean separation of concerns (*Limpar telefones*, *Formatar valores (R$)*, *Listas salvas*) with drag-and-drop uploads, plain-language column previews, and 1-click tag reuse.
- **Production-Ready Docker Image:** Multi-stage `python:3.13-slim` non-root image with DuckDB `httpfs` pre-installed at build time, `DUCKDB_MEMORY_LIMIT=160MB`, and `--proxy-headers` for TLS-terminating cloud proxies (~110 MiB RAM under load).

## Environment Variables

A single environment contract works identically across local development, Docker Compose, and any Docker-capable cloud host (Render, Koyeb, Railway, Fly.io):

| Variable | Required in Prod? | Local Default (`.env.example`) | Purpose |
|---|---|---|---|
| `PORT` | No (injected by host) | `8000` | HTTP server port |
| `ADMIN_USERNAME` | No | `admin` | Administrative username |
| `ADMIN_PASSWORD` | **Yes** (`>= 16` chars) | `dev-only-admin-password-1234` | Administrative password |
| `SESSION_SECRET_KEY` | **Yes** (`>= 32` chars) | `dev-only-session-secret-key-...` | HMAC-SHA256 cookie signing key |
| `MAX_UPLOAD_MB` | No | `100` | Maximum size per uploaded file (MB) |
| `MAX_LINHAS` | No | `1000000` | Maximum total rows per job (phones & currency) |
| `SPOOL_RAM_MB` | No | `4` | RAM threshold before temp outputs spill to disk |
| `DUCKDB_MEMORY_LIMIT` | No | `160MB` | DuckDB memory cap with automatic disk spill |
| `R2_BUCKET_NAME` | Optional (enables R2/S3) | `contact-formatter-dev` | Cloudflare R2 / S3 bucket name |
| `R2_ACCESS_KEY_ID` | Optional (enables R2/S3) | `rustfsadmin` | S3 Access Key ID |
| `R2_SECRET_ACCESS_KEY` | Optional (enables R2/S3) | `rustfsadmin` | S3 Secret Access Key |
| `R2_ACCOUNT_ID` | Optional (R2 prod) | *(empty locally)* | Builds `https://{id}.r2.cloudflarestorage.com` |
| `R2_ENDPOINT_URL` | Optional (local/custom) | `http://s3:9000` | Custom S3 endpoint URL (overrides `R2_ACCOUNT_ID`) |
| `LOG_LEVEL` | No | `INFO` | Application log verbosity |

## Running Locally

### Option 1: Docker Compose (Recommended — includes local RustFS S3)

No local Python installation required — only Docker:

```powershell
docker compose up --build -d
```

- Web Dashboard: `http://localhost:8000/login` (`admin` / `dev-only-admin-password-1234`)
- Health Check: `http://localhost:8000/health`
- Local S3 Console (RustFS): `http://localhost:9001` (`rustfsadmin` / `rustfsadmin`)

Stop and clean up:

```powershell
docker compose down -v
```

### Option 2: Local Python Virtual Environment (`Python >= 3.13`)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\uvicorn.exe br_contact_formatter.main:app --reload
```

## Testing (3-Level Verification)

1. **Static Lint (Ruff):**
   ```powershell
   .\.venv\Scripts\ruff.exe check src tests
   ```
2. **Unit & HTTP Integration Suite (126 tests — zero Docker required):**
   ```powershell
   .\.venv\Scripts\pytest.exe -v
   ```
3. **End-to-End Smoke Test on Docker Compose (App + RustFS S3 + DuckDB Parquet):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\smoke-test.ps1
   ```

## Cloud-Agnostic Deployment Guide

Works without code changes on any provider supporting Dockerfiles (Render, Koyeb, Railway, Fly.io) paired with Cloudflare R2 or any S3-compatible bucket:

1. Create a Docker Web Service pointing to this repository (`main` branch).
2. Configure `ADMIN_PASSWORD` (`>= 16` chars) and `SESSION_SECRET_KEY` (`>= 32` chars).
3. Optionally configure `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, and `R2_ACCOUNT_ID` (or `R2_ENDPOINT_URL`) to enable cloud tag storage.
4. Set the provider health check path to `GET /health` (`200 OK` with `{"status": "UP"}`).

> **512 MB Container Tip:** Segment saved lists into focused campaign/monthly tags (e.g., `campanha-2026-12`, `clientes-vip`) and tune `MAX_LINHAS` around `300000`–`500000` for comfortable memory headroom on 512 MB tiers.

## Project Structure

```text
contact-formatter-api/
├── Dockerfile
├── compose.yaml
├── pyproject.toml
├── .env.example
├── .gitignore
├── .dockerignore
├── scripts/
│   └── smoke-test.ps1
├── src/br_contact_formatter/
│   ├── main.py                (create_app factory, middleware, static & routers)
│   ├── config/                (settings.py, logging.py)
│   ├── security/              (session.py, middleware.py)
│   ├── domain/                (models.py, phone.py, currency.py, merger.py)
│   ├── io/                    (reader.py, analyzer.py, exporter.py)
│   ├── storage/               (tags.py, s3_client.py, duckdb_engine.py, r2_repository.py)
│   ├── services/              (phone_service.py, currency_service.py, r2_service.py)
│   ├── exceptions/            (domain_errors.py, handlers.py)
│   ├── api/                   (schemas.py, routes_health/auth/web/files/r2.py)
│   └── web/
│       ├── templates/         (index.html, login.html)
│       └── static/            (css/styles.css, js/app.js, assets/logo.svg)
└── tests/
    ├── conftest.py
    ├── unit/                  (session, phone, currency, merger, reader/analyzer, exporter, r2/parquet, services)
    └── integration/           (health, errors, auth, preview, process, r2, web UI)
```
