# Release Verification Report

## Environment and scope

Verification was performed on Windows from the ReconForge workspace root. Python commands use the workspace `.venv` (Python `3.11.4`); frontend commands use the checksum-verified Node.js `v24.24.0` portable runtime (`.release-tools/node-v24.24.0-win-x64`) with npm `11.21.3`. Docker, Podman, nerdctl, and WSL (`wsl --status`: not installed) are unavailable in this environment.

The continuing gate ledger is [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md); [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) records residual constraints and [ENGINEERING_CHANGELOG.md](ENGINEERING_CHANGELOG.md) summarizes completed iterations.

## Release-gate matrix

| Gate | Evidence | Status |
|---|---|---|
| Python backend, CLI, API, integration, backup/recovery, and security suites | `.\.venv\Scripts\python.exe -m pytest backend\tests -q` + Linux CI | **PASS** - **45 passed, 1 skipped** (`184.51s`) on Windows (non-admin OS symlink skip); **46 passed** (`14.73s`) on Linux CI Run `49084848308` |
| Focused security, proxy, CSRF, audit & hardened Compose tests | `backend\tests\test_security.py` + `test_api.py` + Linux CI | **PASS** - traversal/symlink/multi-token shard escapes, `Host`/`Origin`/`Sec-Fetch-Site` CSRF, proxy spoofing guard, fail-closed Docker `0.0.0.0`, DB-persisted session revocation, WS tickets, RBAC, login rate-limit, audit log RBAC, `/api/ready` storage check, `docker-compose.prod.yml` inspection |
| Ingestion DoS, capacity stress & encrypted backup/migration drills | `test_ingestion_security.py` (`+ test_formats_and_diagnostics.py`: **7 passed**), `test_capacity_and_failure.py` (**2 passed**), `test_backup_and_recovery.py` (**4 passed**) | **PASS** - XLSX ZIP-bomb/magic/column limits, `192MB` wide-schema multi-batch concurrency & zero-spill cleanup, OpenSSL AES-256 + HMAC encrypted backup/restore & tamper rejection, `v1->v2` SQLite auto-backup/rollback, live `proc.kill()` WAL recovery |
| PII-as-primary-key regression | API regression plus pipeline regression exercise diff records, matched samples, summary JSON, HTML, Excel, and Parquet | **PASS** - masked primary-key values are not present in tested outputs |
| Frontend TypeScript check | `npm run typecheck` (`Node v24.24.0`) | **PASS** |
| Frontend lint | `npm run lint` (`Node v24.24.0`) | **PASS** - 0 warnings |
| Frontend unit tests | `npm run test` (`Vitest 5.1.2`) | **PASS** - 4 passed |
| Frontend production build | `npm run build` (`Vite 8.4.2`) | **PASS** - `302.13 kB` JS (`84.66 kB` gzip) + `26.12 kB` CSS (`5.29 kB` gzip) built in `21.55s` |
| Browser end-to-end workflow | `npm run e2e` (`auth_journey.spec.ts` + `reconforge.spec.ts`) | **PASS** - **2 passed** (`1.9m` Windows; `11.3s` Linux CI): unauthenticated 8-feed UAT plus authenticated token-mode login, viewer 403 RBAC check, operator run, downloads, history & persistence across Uvicorn restart |
| Full & production frontend dependency audits | `npm audit` and `npm audit --omit=dev` | **PASS** - `0` vulnerabilities on both |
| Python lockfile parity & `pip check` | `.\.venv\Scripts\python.exe -m pip check` + lockfile audit script | **PASS** - `No broken requirements found.`; `requirements-runtime-lock.txt` (`25` entries, `662` hashes, `0` mismatches) and `requirements-lock.txt` (`35` entries, `682` hashes, `0` mismatches) |
| Windows launcher | `.\run_reconforge.ps1 -VerifyStartupOnly -Port 8031` and `-RebuildFrontend -VerifyStartupOnly -Port 8032` | **PASS** - both reached readiness and stopped cleanly |
| 1M-row/side optimized benchmark | `benchmarks/results/benchmark_1000000_seed42_perf-1m-v2.json` | **PASS** - `93.75s` (`21,301.4` rows/s), peak RSS `1001.31 MB`, exact accuracy assertions passed |
| 2.5M-row/side scalability benchmark (~4.99M combined rows) | `benchmarks/results/benchmark_2500000_seed42_scale-2m5-v2.json` | **PASS** - `220.24s` (`22,668.6` rows/s), peak RSS `1330.87 MB`, spill `736.60 MB`, exact accuracy assertions passed |
| Docker image / Compose runtime (GitHub Actions `ubuntu-latest`) | Run [`49084848308`](https://github.com/atharva-pawar-dev/ReconForge/actions/runs/49084848308) (`a15d241`), job `150987812890` (`bash scripts/ci_docker_verify.sh` + Trivy) | **PASS** - Trivy (`CRITICAL=0, HIGH=0` fixable CVEs), dev Compose `[1/7]`–`[7/7]` (fail-closed unauth, loopback bind, auth/RBAC/WS tickets, persistence across `restart` & `down`/`up`, mid-flight `SIGKILL` recovery, graceful `stop`), and `[8/8]` Hardened Prod Compose (`read_only: true`, `cap_drop: ALL`, encrypted `--backup --encrypt` & `--restore`) |
| Linux full regression CI (`ubuntu-latest`) | Run [`49084848308`](https://github.com/atharva-pawar-dev/ReconForge/actions/runs/49084848308) (`a15d241`), job `150987812930` | **PASS** - `pip check` clean, `pytest` `46 passed` (`14.73s`), `npm audit` / `--omit=dev` `0` vulns, `vitest` `4 passed`, Playwright `2 passed` (`11.3s`) |
| Secret scan, SAST, `pip-audit` & CycloneDX SBOM | Local `gitleaks` + Run [`49084848308`](https://github.com/atharva-pawar-dev/ReconForge/actions/runs/49084848308) (`a15d241`), job `150987812674` | **PASS** - Gitleaks `15` commits scanned / `0` leaks, Bandit `HIGH=0`, `pip-audit` `0` known vulnerabilities, `scripts/generate_sbom.py --verify` (`363` components match lockfiles) |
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

- Local Docker builds remain unavailable on this Windows host because no container engine (`docker`, `podman`, `nerdctl`) or WSL is installed; Docker runtime verification (`[1/7]`–`[8/8]`) passed in GitHub Actions Linux CI (Run `49084848308`).
- Python tests emit one existing Starlette warning recommending `httpx2`; `45 passed, 1 skipped` on Windows (OS symlink skip) and `46 passed` on Linux CI.
- ESLint `9.39.1` is pinned because the selected React Hooks plugin's peer range excludes ESLint 10.
- The Python lock includes artifact SHA-256 hashes verified against installed packages; PyPI package publisher provenance is not independently attested.
- Token-authenticated network deployments rely on an operator-supplied TLS termination boundary when accessed over untrusted networks, and ReconForge remains single-workspace (no multi-tenant user isolation).
- PII masking is presentation redaction, not cryptographic encryption or secure erasure of original inputs.
