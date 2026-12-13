# ReconForge Security Review

Review date: 2026-12-11

## Scope and method

Reviewed report HTML/XSS handling, filesystem traversal and symlink boundaries, local API Host/Origin and client-IP checks, non-loopback listener authentication and authorization (`RF-SEC-01`), SQL identifiers and parameterized values, logging and exports, PII masking, artifact download validation, backup archive member/checksum validation, subprocess use, runtime external-network behavior, and Docker port exposure.

## Remediated finding: RF-SEC-01 (Docker / non-loopback API exposure)

| ID | Severity | Location | Finding | Status |
|---|---|---|---|---|
| RF-SEC-01 | HIGH | `Dockerfile`, `backend/app/settings.py`, `backend/app/auth.py`, `backend/app/routes/auth.py`, `backend/app/main.py`, `docker-compose.yml` | Previously, Uvicorn listened on `0.0.0.0` without API authentication, so publishing `docker run -p 8000:8000` could expose filesystem browsing, run controls, and artifacts without credentials. | **REMEDIATED** |

### Implemented fail-closed architecture

- **Fail-closed non-loopback startup**: `AppSettings` and `AuthManager` require `RECONFORGE_AUTH_MODE=token` with a strong token (`>= 24` chars via `RECONFORGE_AUTH_TOKEN` or `RECONFORGE_AUTH_TOKEN_FILE`) whenever `RECONFORGE_HOST` is non-loopback (e.g., `0.0.0.0`). `Dockerfile` sets `RECONFORGE_AUTH_MODE=token` and `RECONFORGE_AUTH_AUTO_INIT=0`, so running `docker run -p 8000:8000` without credentials exits non-zero before binding (`test_dockerfile_env_fails_closed_when_started_without_token`).
- **Loopback-only Compose with auto-initialized operator token**: `docker-compose.yml` binds strictly to `127.0.0.1:8000:8000`, mounts persistent `/app/data`, enables `RECONFORGE_AUTH_MODE=token` + `RECONFORGE_AUTH_AUTO_INIT=1`, and persists a 256-bit token in `/app/data/.reconforge_token` (`0600` on POSIX).
- **Safe local Windows default (`local_loopback`)**: `run_reconforge.ps1` binds `127.0.0.1:8000`; `security_boundary_middleware` and WebSocket `/ws/runs/{run_id}` actively verify that the connecting TCP peer IP is loopback (`127.0.0.1` / `::1`), rejecting non-loopback peers with `403 NON_LOOPBACK_CLIENT_REJECTED` / WS `1008` even if `local_loopback` mode is used.
- **Uniform HTTP + WebSocket auth & RBAC**: In `token` mode, all `/api/*`, `/ws/*`, `/openapi.json`, `/docs`, and `/redoc` routes require valid Bearer/`X-ReconForge-Token` credentials, HMAC-SHA256 signed `HttpOnly; SameSite=Strict` cookies (`/api/auth/login`), or single-use 30s WebSocket tickets (`/api/auth/ws-ticket`). Optional `RECONFORGE_READONLY_TOKEN` enforces read-only `viewer` RBAC, returning `403` on `/api/fs/*`, `/api/inspect`, `/api/demo/*`, `POST /api/runs`, cancel, and profile writes. Unauthenticated `/api/health` and `/api/ready` return redacted minimal readiness metadata only. Brute-force logins trigger `429` after 10 failures in 60s.

## Previously remediated issue

Configured PII columns used as primary keys previously bypassed masking in persisted diff keys and some presentation samples. The reconciliation projections and report outputs were corrected, with regression coverage for API responses, stored diffs, JSON, HTML, Excel, and Parquet.

## Other reviewed areas

No additional exploitable issue was confirmed in the reviewed paths. Automated tests cover filesystem traversal and symlink escapes, artifact download traversal/tampering, tar backup member traversal and SHA-256 verification, Host/Origin guards, loopback/token access control + RBAC, HTML escaping, spreadsheet formula injection, PII masking, and static runtime outbound-network behavior.

## Verification evidence

- Full Python suite: **35 passed** (with one existing Starlette/httpx deprecation warning).
- Focused security suite: **10 passed**, including subprocess verification of fail-closed `uvicorn --host 0.0.0.0` Dockerfile defaults without a token and end-to-end authenticated + viewer RBAC + cookie + WebSocket ticket tests.
- Frontend checks: TypeScript, ESLint (`0` warnings), Vitest (`4 passed`), Vite build, full and production `npm audit` (`0` vulnerabilities), and Playwright E2E (`1 passed`).
- Docker build and Compose runtime execution: **PASS (GitHub Actions `ubuntu-latest`, Run `49077893057`, commit `e0566b5`)** — verified fail-closed non-loopback exit without `RECONFORGE_AUTH_TOKEN`, `127.0.0.1:8000` loopback Compose binding, `/app/data/.reconforge_token` mode `600`, unauthenticated `401` / Host+Origin `403` / `viewer` RBAC, WebSocket ticket handshake, SQLite + artifact persistence across `restart` & `down`+`up`, mid-flight `SIGKILL` WAL recovery, and clean `docker compose stop`. (Local Windows host remains without Docker/WSL.)

All local Windows workstation gates and private-repository Docker CI gates (`49077893057`) pass cleanly for ReconForge's single-user & token-authenticated threat model; network deployments still require an operator-supplied TLS termination boundary, and multi-tenant isolation is not provided. See [PRODUCTION_READINESS_LEDGER.md](docs/PRODUCTION_READINESS_LEDGER.md) for all release gates.
