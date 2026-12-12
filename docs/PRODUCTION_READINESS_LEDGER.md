# Production Readiness Ledger

Last updated: 2026-12-12

## Deployment target

The verified primary target is a **single-user local Windows workstation** (Python 3.11 + prebuilt frontend; Node.js `>=22.13.0` required only to rebuild the frontend). Token-authenticated network deployments (`RECONFORGE_AUTH_MODE=token`) are supported behind an operator-supplied TLS termination boundary; multi-tenant shared user isolation is outside scope.

## Gate status

| Requirement | Status | Evidence / remaining work |
|---|---|---|
| Reconciliation correctness | **PASS (tested scope)** | Independent expected counts in 1M/2.5M benchmarks, explicit numeric/tolerance, key, duplicate, malformed-input, and schema tests pass. |
| Functional completeness | **PASS (tested workflows)** | 35 Python tests, 4 frontend unit tests, and complete 8-feed Playwright E2E pass against the production bundle. |
| Data integrity | **PASS (tested scope)** | API lifecycle, artifact exports, PII primary-key masking regressions, and 1M/2.5M benchmark accuracy assertions pass. |
| Security and privacy | **PASS (single-user & token-auth scopes; Docker runtime blocked externally)** | `RF-SEC-01` remediated: non-loopback listeners fail closed without `RECONFORGE_AUTH_TOKEN`, Compose stays host-loopback with auto-init token, `test_security.py` 10/10 passes covering traversal/symlinks, peer-IP guard, RBAC (`operator`/`viewer`), cookie/WS-ticket auth, login rate limiting, PII masking, and static outbound-network audit. Operator must still supply TLS when exposing on a network. |
| Backend/frontend integration | **PASS (tested workflow)** | Rebuilt production bundle (`tsc`, `eslint`, `vitest`, `vite build`) with auth login gate and complete browser E2E (`reconforge.spec.ts`) pass. |
| Reliability and recovery | **PASS (verified operational recovery & backup/restore)** | `cli.py --backup` / `--restore` online SQLite backup, SHA-256 manifest + tamper/traversal rejection + cross-root path rebasing, and live Uvicorn mid-flight `proc.kill()` WAL recovery (`INTERRUPTED` + integrity OK + next run `SUCCEEDED`) all pass in `test_backup_and_recovery.py`. OS power-loss/disk-full hardware faults remain untested. |
| Performance evidence | **PASS through 2.5M rows per side (~4.99M combined rows)** | Raw-scan/view optimization cut 1M runtime from `157.00s` (`1718.8 MB` RSS) to `93.75s` (`1001.3 MB` RSS); 2.5M rows/side (`scale-2m5-v2`) completed in `220.24s` (`22,668.6` combined rows/s, peak RSS `1330.87 MB`, spill `736.60 MB`) under a `2GB` DuckDB limit. |
| Dependency and supply-chain integrity | **PARTIAL** | Frontend `npm audit` and `npm audit --omit=dev` report 0 vulnerabilities; Python `requirements-lock.txt` (`35` pkgs / `682` hashes) and `requirements-runtime-lock.txt` (`25` pkgs / `662` hashes) pass `pip check` and exact installed version parity. Publisher provenance is not independently attested and ESLint 9 upstream support caveat remains. |
| Installation and deployment | **PARTIAL / EXTERNAL BLOCKER (No Local Container Engine or Remote CI)** | Windows launch (`:8031`) and `-RebuildFrontend` (`:8032`) verified cleanly. Secure private-repo CI workflow ([private-docker-ci.yml](../.github/workflows/private-docker-ci.yml) + [ci_docker_verify.sh](../scripts/ci_docker_verify.sh)) is authored and YAML/AST-validated with `.dockerignore` and Compose named volumes (`reconforge_data`, `reconforge_runs`), but **live Docker CI has NOT executed** because this machine has no `docker`/`podman`/`nerdctl`/WSL, no configured Git remote (`git remote -v` is empty), and no `gh` CLI/CI credentials. |
| Documentation and operational readiness | **PASS (local single-user / token-auth scope)** | Security review, verification matrix, data handling, known limitations, backup/restore CLI usage, and changelog updated from verified post-edit runs. |

## Current release decision

**NOT CERTIFIED PRODUCTION-READY FOR CONTAINER DEPLOYMENT; LOCAL WINDOWS & CODE-LEVEL GATES PASS.** Local/single-user Windows gates, security tests (`10/10`), backup/recovery drills, frontend/E2E checks (`36.4s` post-cross-platform config edit), and 2.5M scalability checks pass. Live Docker/Docker Compose CI execution remains **BLOCKED** externally until pushed to a private GitHub repository with Docker-enabled `ubuntu-latest` (or self-hosted Docker) CI runners and passing run evidence is recorded here.

## Completed engineering iterations

1. Closed frontend development dependency advisories and verified clean install, audit, typecheck, lint, unit tests, production build, and Playwright E2E under Node.js 24.24.0.
2. Fixed PII primary-key disclosure in persisted diffs, API responses, matched samples, summary/diagnostic data, and exports; added API and end-to-end regression tests.
3. Defined one authoritative benchmark wall-clock contract and non-overwriting unique tagged reports.
4. Generated and verified SHA-256 hash-locked Python full (`35` packages) and runtime (`25` packages) dependency locks with `pip check` and launcher/Dockerfile enforcement.
5. **Remediated `RF-SEC-01`**: Implemented fail-closed non-loopback `RECONFORGE_AUTH_MODE=token`, `local_loopback` TCP peer-IP rejection, HMAC-SHA256 session cookies + WebSocket tickets, login rate-limiting, `operator`/`viewer` RBAC, minimal redacted unauthenticated health payloads, Compose auto-init token (`127.0.0.1:8000:8000`), and UI login gate (`frontend/src/app/App.tsx`), verified by `test_security.py` (`10/10` including `uvicorn --host 0.0.0.0` fail-closed subprocess test).
6. **Implemented verified online backup/restore & crash-recovery drills**: Created `backend/app/backup.py`, wired `cli.py --backup` / `--restore` (`--data-root`, `--runs-root`, `--force`), and verified online WAL snapshot, tamper/traversal rejection, path rebasing, and live Uvicorn hard-kill (`proc.kill()`) recovery (`test_backup_and_recovery.py`).
7. **Optimized engine & verified scalability beyond 1M rows**: Replaced repeated CSV-view rescans during diagnostics/exports with single-scan `__discrepancy_src_raw`/`__discrepancy_tgt_raw` materialization (`perf-1m-v2`: `93.75s`, `1001.3 MB` RSS) and validated 2.5M rows/side (`scale-2m5-v2`: `220.24s`, `22,668.6` combined rows/s, `1330.9 MB` peak RSS).
8. Rebuilt production frontend bundle, refreshed Playwright Chromium `v1255`, passed `typecheck`, `lint`, `vitest`, `vite build`, `npm audit` (`0`), Playwright E2E, `run_reconforge.ps1` (`:8031`, `:8032`), and full 35-test pytest suite.
9. Authored secure private-repository CI automation ([private-docker-ci.yml](../.github/workflows/private-docker-ci.yml) + [ci_docker_verify.sh](../scripts/ci_docker_verify.sh)) covering Docker/Compose builds, fail-closed unauthenticated container exit, loopback Compose port/health/readiness checks, token/cookie/WS-ticket/`viewer` RBAC, persistent named SQLite/artifact volumes (`docker-compose.yml` updated to `reconforge_data`/`reconforge_runs`), container `restart`/`down`+`up`/mid-flight `SIGKILL` recovery, graceful `stop`, and full Linux Python/Playwright regression (`playwright.config.ts` made cross-platform + `.dockerignore`/`.gitattributes` added). Confirmed YAML/AST/LF validity and re-ran `pytest backend/tests` (`35 passed` in `111.15s`) and Playwright E2E (`1 passed` in `36.4s`).

## Remaining external / deferred work

1. **Execute Docker CI in Private Repository (External Blocker)**: Add your private Git remote (`git remote add origin <private-repo-url>`), push `master`, trigger `ReconForge Private CI` (`docker-runtime-verification` + `full-regression-suite`), and update this ledger with the actual CI run URL/logs and container check outcomes. (Local execution is blocked because `docker`, `podman`, `nerdctl`, WSL, `gh` CLI, and `git remote` are absent on this workstation.)
2. **ESLint 10 & pytest/httpx2**: Track upstream ESLint 10 peer support in React Hooks ESLint plugin and Starlette `httpx2` warning migration.
