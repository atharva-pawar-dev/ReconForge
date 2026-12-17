# Operations Runbook

## 1. Health, Readiness & Storage Checks

- **Unauthenticated probe (container/LB)**: `GET /api/ready` returns `200 {"ready": true}` or `503 {"ready": false}` without exposing filesystem paths or disk sizes.
- **Authenticated deep check**: `GET /api/ready` with Bearer token reports:
  - `checks.data_root_writable` & `checks.runs_root_writable`
  - `checks.sqlite_schema_ready` & `checks.duckdb_engine_ready`
  - `checks.storage_free_space_ok` (`storage.data_root_free_mb`, `storage.runs_root_free_mb` vs `RECONFORGE_MIN_FREE_DISK_MB`, default `100` MB)
- **Container status**: `docker compose -f docker-compose.prod.yml ps` must show `(healthy)`.

## 2. Structured Logs & Security Audit Trail

- Production logging uses `RECONFORGE_LOG_FORMAT=json`; correlate API requests across proxy and app logs using the `X-Request-ID` header returned on every HTTP response (including `401`/`403`/`413`/`500`).
- Query persisted operator/security audit events (`operator` role only):
  ```bash
  curl -fsS -H "Authorization: Bearer ${RECONFORGE_AUTH_TOKEN}" "http://127.0.0.1:8000/api/audit/events?limit=100"
  ```
- Events logged: `LOGIN` (`SUCCESS`/`FAILED`), `LOGIN_RATE_LIMITED` (`DENIED`), `LOGOUT`, `WS_TICKET_ISSUED`, `RUN_CREATED`, `RUN_CANCELLED`, and `PROFILE_*` mutations.

## 3. Recommended Alert Conditions

| Signal | Condition | Response |
|---|---|---|
| **Service Unavailable** | `/api/ready` returns `!= 200` for 2 consecutive probes | Inspect container/process logs, restart service, verify volume mounts. |
| **Low Disk / Storage** | `storage_free_space_ok == false` (`503`) | Run `cli.py --out runs --cleanup-older-than-days <N>`, prune unused backup snapshots, expand storage. |
| **Auth Abuse** | `LOGIN_RATE_LIMITED` (`429`) or repeated `LOGIN FAILED` in `/api/audit/events` | Block abusive source IP at firewall/proxy and inspect access logs. |
| **Interrupted Run Recovery** | Run transitions to `INTERRUPTED` after restart | Inspect host memory/OOM kills (`dmesg`), reduce `parallel_jobs` / `RECONFORGE_WORKER_MEMORY`, re-submit run. |
| **Backup Job Failure** | Non-zero exit code on `--backup --encrypt` | Check `RECONFORGE_BACKUP_PASSPHRASE`, OpenSSL availability, and destination free space. |
