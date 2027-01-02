# OpenMath Studio — Security & Multi-User Server Deployment Guide

This guide covers hardened multi-user on-premise deployment of **OpenMath Studio (`OPENMATH_PROFILE=server`)**.

## 1. Security Architecture (`OPENMATH_PROFILE=server`)

When `OPENMATH_PROFILE=server` is active, OpenMath Studio enforces fail-closed multi-tenant controls:

1. **Mandatory Authentication (Fail-Closed):**
   - All `/api/*` endpoints (except `/api/health`) and `/mcp` require `Authorization: Bearer <token>` or `X-OpenMath-Token: <token>`.
   - If `OPENMATH_API_TOKEN` is unset in `server` profile, API requests are rejected with `HTTP 503` (unless `OPENMATH_ALLOW_ANONYMOUS=1` is explicitly enabled on an isolated LAN).
2. **Isolated Subprocess Calculation Workers (`openmath/server_worker.py`):**
   - Worksheet evaluations run in dedicated child worker processes (`OPENMATH_ISOLATED_WORKER=1`, enabled automatically in `server` profile) instead of the FastAPI server process.
   - Each worker enforces a hard wall-clock timeout (`OPENMATH_EVAL_TIMEOUT_SEC`, default `30s`), POSIX address-space memory ceiling (`OPENMATH_WORKER_MEMORY_MB`, default `1024 MiB`), and loop iteration cap (`OPENMATH_MAX_ITERATIONS`, default `100000`).
   - If a worksheet hangs or crashes its worker, only that worker process is terminated and automatically restarted; concurrent users served by other workers in the pool (`OPENMATH_WORKER_POOL_SIZE`) remain unaffected (`HTTP 504` on timeout, `HTTP 503` on unexpected crash).
3. **Per-IP / Per-Token Rate Limiting:**
   - Sliding-window rate limiter (`OPENMATH_RATE_LIMIT_RPM`, default `120` requests/min in `server` profile; window configurable via `OPENMATH_RATE_LIMIT_WINDOW_SEC`).
   - Exceeding the limit returns `HTTP 429 Too Many Requests` with standard `Retry-After`, `X-RateLimit-Limit`, and `X-RateLimit-Remaining` headers.
   - Enable `OPENMATH_TRUST_PROXY=1` only behind a trusted reverse proxy (Nginx / Caddy / Envoy) that strips client-supplied `X-Forwarded-For` headers.
4. **Session Quotas & Payload Caps:**
   - `OPENMATH_MAX_SESSIONS` (default `256`, `128` in Docker) bounds active live sessions.
   - `OPENMATH_SESSION_TTL_SEC` (default `3600`, `1800` in Docker) evicts idle sessions.
   - `OPENMATH_MAX_SESSIONS_MEMORY_BYTES` (default `128 MiB`) caps total in-memory session storage.
   - `OPENMATH_MAX_BODY_BYTES` (default `32 MiB`) rejects oversized payloads (`HTTP 413`) for both `Content-Length` and chunked requests.
5. **Filesystem & Excel Formula Sandboxing:**
   - `READEXCEL`, `WRITEEXCEL`, `READCSV`, and `WRITECSV` are jailed to `OPENMATH_DATA_ROOT` (`/data` in Docker); `..` traversal, UNC paths, NUL bytes, Windows reserved devices, and non-data extensions are blocked.
   - Native Rust `openmath-excel` (`ironcalc_base`, `#![forbid(unsafe_code)]`) enforces `max_sheets`, `max_cells`, `max_formula_len`, `max_range_cells`, and cycle detection (`#CIRC!`).
   - XXE is disabled across all XML/OOXML/MCDX parsers (`resolve_entities=False`, `no_network=True`, `load_dtd=False`).

## 2. Hardened Docker Deployment

Generate a strong 32-byte API token and launch with read-only root filesystem, dropped Linux capabilities, and resource limits:

```bash
export OPENMATH_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up -d --build
```

Key container hardening controls in `Dockerfile` and `docker-compose.yml`:

- Multi-stage build compiling `web/dist` and native Rust `openmath-excel` wheel (`--remap-path-prefix`, stripped symbols, `#![forbid(unsafe_code)]`).
- Non-root runtime user `openmath` (`UID/GID 10001`, `/usr/sbin/nologin`).
- `read_only: true` root filesystem with writable `tmpfs` mounted at `/tmp:rw,noexec,nosuid,size=256m` and persistent volume `/data`.
- `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, `mem_limit: 2g`, `cpus: "2.0"`, `pids_limit: 128`.
- Built-in `HEALTHCHECK` against `http://127.0.0.1:8000/api/health`.

## 3. Reverse Proxy (TLS + WebSockets)

Bind OpenMath Studio to `127.0.0.1:8000` (default in `docker-compose.yml`) and terminate TLS 1.3 at Nginx:

```nginx
server {
    listen 443 ssl http2;
    server_name openmath.corp.local;

    client_max_body_size 32m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120s;
    }
}
```

## 4. Environment Variable Reference

| Variable | Default (`server`) | Description |
|---|---|---|
| `OPENMATH_PROFILE` | `server` | Security profile (`desktop` or `server`). |
| `OPENMATH_API_TOKEN` | *(required)* | Shared Bearer / `X-OpenMath-Token` secret. |
| `OPENMATH_ISOLATED_WORKER` | `1` | Run `/api/evaluate` inside isolated worker subprocesses. |
| `OPENMATH_WORKER_POOL_SIZE` | `2` | Number of concurrent isolated evaluation worker processes. |
| `OPENMATH_EVAL_TIMEOUT_SEC` | `30` | Hard per-request evaluation timeout before worker kill/restart. |
| `OPENMATH_WORKER_MEMORY_MB` | `1024` | Per-worker POSIX virtual memory ceiling (MiB). |
| `OPENMATH_MAX_ITERATIONS` | `100000` | Maximum loop iterations inside calculation programs. |
| `OPENMATH_RATE_LIMIT_RPM` | `120` | Max requests per sliding window per token/IP (`0` disables). |
| `OPENMATH_RATE_LIMIT_WINDOW_SEC` | `60` | Sliding window duration in seconds. |
| `OPENMATH_MAX_SESSIONS` | `256` (`128` Docker) | Maximum active live sessions. |
| `OPENMATH_SESSION_TTL_SEC` | `3600` (`1800` Docker) | Idle session eviction timeout in seconds. |
| `OPENMATH_MAX_BODY_BYTES` | `33554432` | Max HTTP request body size in bytes (`32 MiB`). |
| `OPENMATH_DATA_ROOT` | `/data` | Jailed root directory for `READEXCEL`/`READCSV` I/O. |
| `OPENMATH_CORS_ORIGINS` | localhost | Comma-separated allowed CORS origins. |

## 5. SBOM & License Compliance Verification

Generate a machine-readable **CycloneDX 1.5 JSON** SBOM or human-readable license summary at any time:

```bash
openmath sbom --format cyclonedx --output openmath-sbom.cdx.json
openmath sbom --format summary
```

The same SBOM is exposed over the authenticated REST API via `GET /api/sbom?format=cyclonedx` and `GET /api/sbom?format=summary`.
