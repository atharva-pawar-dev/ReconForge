# Release Verification Report

## Environment and scope

Verification was performed on Windows from the ReconForge workspace root. Python commands use the workspace `.venv` (Python `3.11.4`); frontend commands use the checksum-verified Node.js `v24.24.0` portable runtime (`.release-tools/node-v24.24.0-win-x64`) with npm `11.21.3`. Docker, Podman, nerdctl, and WSL (`wsl --status`: not installed) are unavailable in this environment.

The continuing gate ledger is [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md); [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) records residual constraints and [ENGINEERING_CHANGELOG.md](ENGINEERING_CHANGELOG.md) summarizes completed iterations.

## Release-gate matrix

| Gate | Evidence | Status |
|---|---|---|
| Python backend, CLI, API, integration, backup/recovery, and security suites | `.\.venv\Scripts\python.exe -m pytest backend\tests -vv` | **PASS** - **35 passed** in `111.15s` (re-run post CI/Compose edits); one existing Starlette/httpx deprecation warning |
| Focused security suite (`RF-SEC-01` + boundaries) | `.\.venv\Scripts\python.exe -m pytest backend\tests\test_security.py -vv` | **PASS** - **10 passed**: filesystem traversal/symlink escapes, artifact traversal/tampering, Host/Origin guards, loopback Compose port guard, non-loopback fail-closed auth + Docker env subprocess startup refusal, cookie/WS-ticket/`operator` vs `viewer` RBAC + login rate-limit, peer-IP guard in `local_loopback` mode, lockfile parity, and static outbound-network audit |
| Backup/restore & live hard-kill recovery drills | `.\.venv\Scripts\python.exe -m pytest backend\tests\test_backup_and_recovery.py backend\tests\test_cli.py -vv` | **PASS** - **5 passed**: online SQLite backup during open WAL, SHA-256 tamper + `../` traversal rejection, cross-root path-rebased restore verification, and live Uvicorn mid-flight `proc.kill()` WAL recovery (`INTERRUPTED` + `PRAGMA integrity_check == ok` + follow-up `SUCCEEDED`) |
| PII-as-primary-key regression | API regression plus pipeline regression exercise diff records, matched samples, summary JSON, HTML, Excel, and Parquet | **PASS** - masked primary-key values are not present in tested outputs |
| Frontend TypeScript check | `npm run typecheck` (`Node v24.24.0`) | **PASS** |
| Frontend lint | `npm run lint` (`Node v24.24.0`) | **PASS** - 0 warnings |
| Frontend unit tests | `npm run test` (`Vitest 5.1.2`) | **PASS** - 4 passed |
| Frontend production build | `npm run build` (`Vite 8.4.2`) | **PASS** - `302.13 kB` JS (`84.66 kB` gzip) + `26.12 kB` CSS (`5.29 kB` gzip) built in `21.55s` |
| Browser end-to-end workflow | `npm run e2e` (`Playwright 1.65.2`, Chromium `159.0.8154.6`) | **PASS** - complete eight-feed workflow passed (`1 passed` in `36.4s` post cross-platform `playwright.config.ts` edit) |
| Full & production frontend dependency audits | `npm audit` and `npm audit --omit=dev` | **PASS** - `0` vulnerabilities on both |
| Python lockfile parity & `pip check` | `.\.venv\Scripts\python.exe -m pip check` + lockfile audit script | **PASS** - `No broken requirements found.`; `requirements-runtime-lock.txt` (`25` entries, `662` hashes, `0` mismatches) and `requirements-lock.txt` (`35` entries, `682` hashes, `0` mismatches) |
| Windows launcher | `.\run_reconforge.ps1 -VerifyStartupOnly -Port 8031` and `-RebuildFrontend -VerifyStartupOnly -Port 8032` | **PASS** - both reached readiness and stopped cleanly |
| 1M-row/side optimized benchmark | `benchmarks/results/benchmark_1000000_seed42_perf-1m-v2.json` | **PASS** - `93.75s` (`21,301.4` rows/s), peak RSS `1001.31 MB`, exact accuracy assertions passed |
| 2.5M-row/side scalability benchmark (~4.99M combined rows) | `benchmarks/results/benchmark_2500000_seed42_scale-2m5-v2.json` | **PASS** - `220.24s` (`22,668.6` rows/s), peak RSS `1330.87 MB`, spill `736.60 MB`, exact accuracy assertions passed |
| Docker image / Compose runtime (GitHub Actions `ubuntu-latest`) | Run [`49077893057`](https://github.com/atharva-pawar-dev/ReconForge/actions/runs/49077893057) (`e0566b5`), job `150966016306` (`bash scripts/ci_docker_verify.sh`) | **PASS** - `docker build` + `docker compose build`, fail-closed unauth run (`exit=1`), `127.0.0.1:8000` loopback bind, mode-`600` `.reconforge_token`, health/ready/Docker `healthy`, auth/RBAC/WS tickets, persistent demo run (`2090` diffs), `restart` & `down`+`up` persistence, mid-flight `SIGKILL` recovery (`INTERRUPTED` -> follow-up `SUCCEEDED`), graceful `stop` all passed |
| Linux full regression CI (`ubuntu-latest`) | Run [`49077893057`](https://github.com/atharva-pawar-dev/ReconForge/actions/runs/49077893057) (`e0566b5`), job `150966016078` | **PASS** - `pip check` clean, `pytest` `35 passed` (`16.60s`), `npm audit` / `--omit=dev` `0`, `vitest` `4 passed`, `vite build`, Playwright `1 passed` (`6.1s`) |
| Pre-push secret & history audit | `gitleaks detect --redact --source . --log-opts="master"` + blob scan across `master` | **PASS** - `5` commits / `133` unique blobs scanned; `0` leaks found |
| Multi-tenant deployment & local Windows Docker engine | Single-tenant scope; no Docker/WSL installed on local Windows host | **NOT TESTED** |

## Benchmark measurement contract and results

The benchmark uses the outer `perf_counter` around `execute_single_pair` (including exports and cleanup) as the authoritative `timings_seconds.total_seconds` (`throughput.elapsed_seconds`), keeping internal `engine_total_seconds` separate and excluding dataset generation, diff-query sampling, and report serialization.

All runs used seed `42`, a `2GB` DuckDB memory limit, and unique non-overwriting report tags under `benchmarks/results/`.

| Tag | Rows per side | Actual source / target rows | Value mismatches | Src-only / Tgt-only | Total wall-clock | Combined rows/s | Peak RSS | Peak spill |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `release-closure-20261211T0140Z` (baseline) | 250,000 | 250,000 / 249,250 | 7,500 | 1,250 / 500 | 36.0911 s | 13,833.1 | 884.57 MB | 95.53 MB |
| `release-closure-20261211T0140Z` (baseline) | 1,000,000 | 1,000,000 / 997,000 | 30,000 | 5,000 / 2,000 | 156.9995 s | 12,719.8 | 1,718.83 MB | 772.54 MB |
| `perf-1m-v2` (post raw-scan optimization) | 1,000,000 | 1,000,000 / 997,000 | 30,000 | 5,000 / 2,000 | 93.7495 s | 21,301.4 | 1,001.31 MB | 296.16 MB |
| `scale-2m5-v2` (2.5M scale proof) | 2,500,000 | 2,500,000 / 2,492,500 | 75,000 | 12,500 / 5,000 | 220.2381 s | 22,668.6 | 1,330.87 MB | 736.60 MB |

Expected injected discrepancy counts (`matched=2,412,500`, `value_mismatch=75,000`, `only_in_src=12,500`, `only_in_tgt=5,000`) and drift classifiers (`CONSTANT_MULTIPLIER`, `STRING_TRUNCATION` at `99.0%` confidence) passed at 2.5M rows/side, with warm P50 diff-store queries across `92,500` discrepancy rows measuring `95.35 ms` - `117.03 ms`.

## Residual limitations

- Docker image build and Compose runtime remain **BLOCKED** externally because no container engine (`docker`, `podman`, `nerdctl`) or WSL is installed on this Windows host.
- Python tests emit one existing Starlette warning recommending `httpx2`; all 35 tests pass.
- ESLint `9.39.1` is pinned because the selected React Hooks plugin's peer range excludes ESLint 10.
- The Python lock includes artifact SHA-256 hashes verified against installed packages; PyPI package publisher provenance is not independently attested.
- Token-authenticated network deployments rely on an operator-supplied TLS termination boundary when accessed over untrusted networks, and ReconForge remains single-workspace (no multi-tenant user isolation).
- PII masking is presentation redaction, not cryptographic encryption or secure erasure of original inputs.
