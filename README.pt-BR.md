<p align="right">
  <a href="./README.md">English</a> | <strong>Português (BR)</strong>
</p>

# Contact Formatter API (Formatador de Contatos)

Serviço web **FastAPI** containerizado e painel conversante para **limpeza e padronização de contatos brasileiros de WhatsApp (E.164)**, **formatação de valores em reais (R$)** e **armazenamento de listas por tag em S3 / Cloudflare R2** usando **Parquet (ZSTD)** e **DuckDB**.

Projetado para rodar com folga em **containers de 512 MB de RAM**, **100% agnóstico de nuvem** e validado por uma **pirâmide de testes em 3 níveis** (lint estático, testes unitários/integração HTTP e smoke test E2E real no Docker Compose com servidor S3 local).

## Arquitetura

```mermaid
flowchart TD
    UI["Painel Web (3 Abas) / Monitor Health"] -->|"Cookie HMAC ou /health"| Auth["Middleware de Auth (HMAC-SHA256)"]
    Auth -->|"Publico: /health, /login, /logout, /static/*"| Pub["Rotas Health & Auth"]
    Auth -->|"Protegido: /, /api/preview, /api/process, /api/r2/*"| API["Rotas de Arquivos & R2"]
    API -->|"Trava Semaphore(1) de memoria"| Services["Servicos (phone, currency, r2)"]
    Services -->|"Streaming CSV/XLSX/ZIP"| IO["Camada I/O (reader, analyzer, exporter)"]
    Services -->|"Regras puras"| Domain["Dominio (E.164 BR, centavos inteiros, merge)"]
    Services -->|"Parquet ZSTD + projecao colunar"| Storage["Armazenamento (boto3 + DuckDB httpfs)"]
    Storage -->|"S3v4 Path-Style"| Bucket[("Cloudflare R2 (Prod) / RustFS S3 (Local & E2E)")]
```

## Funcionalidades

- **Leitura e Escrita em Streaming (Baixa Memória):** decodificação incremental (`UTF-8`, `UTF-16`, `cp1252`), detecção automática de delimitador (`,`, `;`, `\t`), `openpyxl` em `read_only=True` e `SpooledTemporaryFile` derramando para disco acima de `4 MB`.
- **Normalização de Telefones Brasileiros (E.164):** valida DDDs oficiais, aplica a regra do 9º dígito, separa fixos (`fixos.csv`), classifica inválidos/estrangeiros/notação científica (`invalidos.csv`), remove repetidos preservando nomes e permite **trocar manualmente a coluna de telefone** na prévia.
- **Cruzamento Direto com Listas Salvas na Nuvem:** remova quem já foi contatado usando uma segunda planilha **ou diretamente contra qualquer tag salva no R2/S3** via projeção colunar no DuckDB (lendo apenas telefone e nome).
- **Formatação de Valores em Reais (R$):** calcula em centavos inteiros sem erro de ponto flutuante (`R$ 1.234,56`, `1234.5`, `(50,00)` -> `1.234,56`), aplica `MAX_LINHAS` e preserva o separador original do CSV (`;` continua `;` para abrir corretamente no Excel em português).
- **Armazenamento Parquet/ZSTD em S3 / Cloudflare R2 + DuckDB:** grava lotes em `tags/{slug}/`, suporta evolução de colunas (`union_by_name=true`), deduplica na leitura mantendo o registro mais recente por telefone, exporta CSV consolidado e compacta em segundo plano acima de 15 lotes.
- **Autenticação Administrativa HMAC Stateless:** protege painel e rotas `/api/*` com cookie `HttpOnly`, `SameSite=Strict` e `Secure` compatível com proxy HTTPS (validade 12h). `GET /health` público retorna `{"status": "UP"}`.
- **Painel Conversante em 3 Abas:** *Limpar telefones*, *Formatar valores (R$)* e *Listas salvas* (sempre visível e acessível), com drag-and-drop, prévia em linguagem direta e reuso de tags em 1 clique.
- **Imagem Docker Pronta para Produção:** build multi-stage `python:3.13-slim` não-root com extensão `httpfs` do DuckDB pré-instalada na imagem, `DUCKDB_MEMORY_LIMIT=160MB` e `--proxy-headers` (~110 MiB de RAM sob carga).

## Variáveis de Ambiente

Um único contrato de variáveis funciona de forma idêntica em desenvolvimento local, Docker Compose e qualquer provedor de nuvem com suporte a Docker (Render, Koyeb, Railway, Fly.io):

| Variável | Obrigatória em Prod? | Padrão local (`.env.example`) | Finalidade |
|---|---|---|---|
| `PORT` | Não (injetada pela nuvem) | `8000` | Porta HTTP do servidor |
| `ADMIN_USERNAME` | Não | `admin` | Usuário administrativo |
| `ADMIN_PASSWORD` | **Sim** (`>= 16` chars) | `dev-only-admin-password-1234` | Senha administrativa |
| `SESSION_SECRET_KEY` | **Sim** (`>= 32` chars) | `dev-only-session-secret-key-...` | Chave HMAC-SHA256 da sessão |
| `MAX_UPLOAD_MB` | Não | `100` | Tamanho máximo por arquivo enviado (MB) |
| `MAX_LINHAS` | Não | `1000000` | Limite total de linhas por processamento (telefones e reais) |
| `SPOOL_RAM_MB` | Não | `4` | Limite em RAM antes de gravar temporários em disco |
| `DUCKDB_MEMORY_LIMIT` | Não | `160MB` | Teto de RAM do DuckDB com spill automático em disco |
| `R2_BUCKET_NAME` | Opcional (ativa R2/S3) | `contact-formatter-dev` | Nome do bucket Cloudflare R2 / S3 |
| `R2_ACCESS_KEY_ID` | Opcional (ativa R2/S3) | `rustfsadmin` | Access Key ID S3 |
| `R2_SECRET_ACCESS_KEY` | Opcional (ativa R2/S3) | `rustfsadmin` | Secret Access Key S3 |
| `R2_ACCOUNT_ID` | Opcional (R2 prod) | *(vazio local)* | Monta `https://{id}.r2.cloudflarestorage.com` |
| `R2_ENDPOINT_URL` | Opcional (local/custom) | `http://s3:9000` | URL base S3 (sobrescreve `R2_ACCOUNT_ID`) |
| `LOG_LEVEL` | Não | `INFO` | Nível de log da aplicação |

## Como Rodar Localmente

### Opção 1: Docker Compose (Recomendado — já inclui RustFS S3 local)

Não precisa de Python instalado — apenas Docker:

```powershell
docker compose up --build -d
```

- Painel Web: `http://localhost:8000/login` (`admin` / `dev-only-admin-password-1234`)
- Health Check: `http://localhost:8000/health`
- Console S3 local (RustFS): `http://localhost:9001` (`rustfsadmin` / `rustfsadmin`)

Para encerrar e limpar volumes:

```powershell
docker compose down -v
```

### Opção 2: Ambiente Virtual Python Local (`Python >= 3.13`)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
.\.venv\Scripts\uvicorn.exe br_contact_formatter.main:app --reload
```

## Testes (Verificação em 3 Níveis)

1. **Lint Estático (Ruff):**
   ```powershell
   .\.venv\Scripts\ruff.exe check src tests
   ```
2. **Testes Unitários e de Integração HTTP (126 testes — sem Docker):**
   ```powershell
   .\.venv\Scripts\pytest.exe -v
   ```
3. **Smoke Test E2E Completo no Docker Compose (App + RustFS S3 + DuckDB Parquet):**
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\smoke-test.ps1
   ```

## Guia de Deploy Agnóstico de Nuvem

Funciona sem alterar nenhuma linha de código em qualquer provedor compatível com `Dockerfile` (Render, Koyeb, Railway, Fly.io) + Cloudflare R2 ou qualquer bucket S3:

1. Crie um Web Service Docker apontando para este repositório (branch `main`).
2. Configure `ADMIN_PASSWORD` (`>= 16` chars) e `SESSION_SECRET_KEY` (`>= 32` chars).
3. Opcionalmente configure `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` e `R2_ACCOUNT_ID` (ou `R2_ENDPOINT_URL`) para ativar o armazenamento de listas por tag.
4. Configure o Health Check do provedor para `GET /health` (`200 OK` com `{"status": "UP"}`).

> **Dica para Containers de 512 MB:** Segmente as listas salvas por campanha/mês (ex.: `campanha-2026-12`, `clientes-vip`) e considere calibrar `MAX_LINHAS` entre `300000` e `500000` para manter ampla margem de memória.

## Estrutura do Projeto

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
│   ├── main.py                (factory create_app, middlewares, estáticos e routers)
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
