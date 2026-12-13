# Engineering Changelog

## 2026-12-13 — GitHub publication & live Docker CI verification

- Fixed Linux `--require-hashes` container install in [`requirements-runtime.in`](../requirements-runtime.in) and [`requirements-runtime-lock.txt`](../requirements-runtime-lock.txt) (replaced `uvicorn[standard]==0.56.0`, which pulled unpinned `uvloop` on Linux, with `uvicorn==0.56.0` alongside locked `websockets==17.4` and `httptools==0.9.0`) and updated [`.github/workflows/private-docker-ci.yml`](../.github/workflows/private-docker-ci.yml) to resolve Python `"3.11"` and Node `"24"` on `ubuntu-latest`.
- Audited `master` with `gitleaks` (`0` leaks across `5` commits) and published `master` cleanly to private repository `https://github.com/atharva-pawar-dev/ReconForge`.
- Verified GitHub Actions Run `49077893057` (`e0566b5`): both `Docker Build, Auth, Compose Volumes & Recovery` (`[1/7]`–`[7/7]`) and `Full Python, Frontend & Playwright Regression Suite` (`pytest` `35 passed`, `vitest` `4 passed`, `npm audit` `0`, Playwright E2E `1 passed`) succeeded cleanly; updated readiness and verification records.

## 2026-12-12 — Private Docker CI workflow & cross-platform Compose hardening

- Added [`.github/workflows/private-docker-ci.yml`](../.github/workflows/private-docker-ci.yml) (`permissions: contents: read`, least-privilege `ubuntu-latest` jobs `docker-runtime-verification` and `full-regression-suite`) and [`scripts/ci_docker_verify.sh`](../scripts/ci_docker_verify.sh) covering live `docker build` / `docker compose build`, fail-closed unauthenticated container exit, loopback `127.0.0.1:8000` Compose binding, `/api/health` / `/api/ready` / `HEALTHCHECK`, auth/RBAC/WebSocket ticket verification, persistent SQLite + artifact named volumes, `restart`/`down`+`up`/mid-flight `SIGKILL` recovery, graceful `stop`, and full Python/frontend/Playwright regression.
- Added [`.dockerignore`](../.dockerignore) and [`.gitattributes`](../.gitattributes) (`*.sh text eol=lf`), switched [`docker-compose.yml`](../docker-compose.yml) to non-root-safe named volumes (`reconforge_data`, `reconforge_runs`) with optional `RECONFORGE_READONLY_TOKEN` passthrough, and updated [`frontend/playwright.config.ts`](../frontend/playwright.config.ts) to select `.venv/bin/python` cleanly on POSIX runners.
- Re-verified full Python suite (`35 passed` in `111.15s`), YAML/AST/LF validation, and Playwright E2E (`1 passed` in `36.4s`); recorded external blocker preventing local/remote CI execution (no container engine/WSL, no Git remote, no `gh` CLI).

## 2026-12-11 — Fail-closed auth remediation (`RF-SEC-01`), backup/recovery, and 2.5M-row scalability

- **Remediated `RF-SEC-01`**: Added fail-closed `RECONFORGE_AUTH_MODE=token` (`backend/app/auth.py`, `backend/app/routes/auth.py`, `backend/app/settings.py`, `backend/app/main.py`) requiring strong token credentials on any non-loopback listener (`0.0.0.0`), HMAC-SHA256 signed `HttpOnly; SameSite=Strict` cookie sessions, single-use WebSocket tickets, login brute-force rate limiting, `operator`/`viewer` RBAC across filesystem/inspect/demo/run/artifact/diff endpoints, strict loopback peer-IP validation in `local_loopback` mode, Compose loopback + auto-init token file, and frontend login UI gate (`frontend/src/app/App.tsx`). Verified all `test_security.py` tests (`10 passed`), including fail-closed Dockerfile-env Uvicorn subprocess exit.
- **Transactional backup/restore & crash recovery**: Added `backend/app/backup.py` and wired `cli.py --backup` / `--restore` (`--data-root`, `--runs-root`, `--force`) with online `sqlite3.Connection.backup()`, SHA-256 manifest verification, tar traversal/symlink rejection, SQLite/DuckDB integrity checks, and cross-root SQLite run-path rebasing. Verified live Uvicorn hard-kill (`proc.kill()`) WAL recovery (`INTERRUPTED` state + integrity OK + follow-up run success) in `backend/tests/test_backup_and_recovery.py`.
- **Reconciliation engine optimization & 2.5M-row scale proof**: Eliminated repeated CSV-view scans in `reconcile.py` and `batch.py` via `materialize_needed_raw_rows(...)` (`__discrepancy_src_raw` / `__discrepancy_tgt_raw`) and lean rank projections. Improved 1M-row benchmark wall-clock from `157.00s` (`1718.8 MB` RSS) to `93.75s` (`1001.3 MB` RSS), and verified 2.5M rows/side (~4.99M combined rows, `scale-2m5-v2`) in `220.24s` (`22,668.6` rows/s, peak RSS `1330.87 MB`, `2GB` DuckDB limit).
- **Full toolchain & launcher re-verification**: Verified Python `pip check` + exact hash lockfiles (`25` runtime / `35` dev packages), rebuilt frontend under Node `24.24.0` (`typecheck`, `eslint`, `vitest`, `vite build`, `npm audit`, Playwright E2E `1 passed`), passed Windows launcher (`run_reconforge.ps1 :8031` & `:8032`), passed full 35-test pytest suite, and recorded external container-engine blocker (`docker`, `podman`, `nerdctl`, and WSL absent on host).

## 2026-12-11 — Release closure and initial verified baseline

- Upgraded frontend build/test tooling to patched dependency versions and declared the Node.js runtime required for frontend rebuilds.
- Fixed PII masking for configured or heuristically selected primary-key columns across reconciliation persistence and report presentation; added API and export regression coverage.
- Unified benchmark elapsed-time reporting, preserved the prior engine timer as a separate field, added unique safe artifact tags and overwrite refusal, and moved transient datasets into ignored workspace storage.
- Ran fresh 250K and 1M benchmark workloads with expected discrepancy counts; preserved historical fixed-name reports.
- Verified Python, frontend, Playwright, dependency audit, and Windows launcher gates; documented Docker as blocked because Docker is not installed.
- Redacted workstation-specific paths from the archived legacy source and reviewed the initial tracked project scope.
- Added a durable readiness ledger, known-limitations register, and engineering changelog to preserve release context across sessions.
- Added SHA-256 hash-locked Python dependencies, verified a clean locked development install and all 28 Python tests, and separated the minimal 24-package container runtime lock from pytest/httpx tooling.
- Added a regression guard and operator guidance for loopback-only Compose port publishing; arbitrary Docker host-port publishing remains an explicitly unsupported exposure risk.
- Added the initial workspace commit: `eea430bc9fc8dd553bfe346f260d4fa5bf748f09`.

See [VERIFICATION.md](VERIFICATION.md) for exact evidence and [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md) for open gates and next actions.
