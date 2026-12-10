# Production Readiness Ledger

Last updated: 2026-12-11

## Deployment target

The currently verified target is a **single-user Windows workstation** with local source files, Python 3.11, and a prebuilt frontend. Rebuilding the frontend requires Node.js `>=22.13.0`. Network-accessible or multi-user deployment is outside the verified threat model.

## Gate status

| Requirement | Status | Evidence / remaining work |
|---|---|---|
| Reconciliation correctness | **PASS (tested scope)** | Independent expected counts in the benchmark, explicit numeric/tolerance, key, duplicate, malformed-input, and schema tests. No claim beyond covered formats and cases. |
| Functional completeness | **PASS (tested workflows)** | 27 Python tests, 4 frontend unit tests, and the complete 8-feed Playwright workflow pass. Not every possible API input combination has separate coverage. |
| Data integrity | **PASS (tested scope)** | API lifecycle, artifact exports, PII primary-key masking regressions, and 250K/1M benchmark accuracy assertions pass. |
| Security and privacy | **PASS for documented local threat model; residual risks listed** | Security tests cover traversal/symlinks, artifact validation, Host/Origin checks, and static runtime network behavior. PII masking remains optional presentation redaction. |
| Backend/frontend integration | **PASS (tested workflow)** | Production frontend build and complete browser end-to-end workflow pass against the actual API. |
| Reliability and recovery | **PASS (covered scenarios only)** | API tests cover cancellation, concurrent runs, and restart recovery; Windows launcher startup and graceful stop pass. Power-loss/filesystem-failure recovery is not tested. |
| Performance evidence | **PASS through 1M rows per side** | Reproducible tagged 250K and 1M benchmark reports; timing fields share one wall-clock contract. Larger sizes are not tested. |
| Dependency and supply-chain integrity | **PARTIAL** | Frontend full and production audits report zero vulnerabilities; Python dependencies are pinned but not hash-locked; ESLint 9 upstream support status is a maintenance caveat. |
| Installation and deployment | **PARTIAL / BLOCKED** | Windows launch and rebuild verified. Docker/Compose runtime is blocked because Docker is unavailable. Clean Windows dependency provisioning from an empty machine was not repeated. |
| Documentation and operational readiness | **PARTIAL** | Verification, security, architecture, limitations, and continuity documents are present. Backup/restore procedures and operational recovery drills still need validation. |

## Current release decision

**NOT CERTIFIED PRODUCTION-READY.** Local workflows pass, but supported deployment and supply-chain gates remain partial or blocked. In particular, Docker image/Compose runtime has not been executed, package artifact hashes are not recorded, backup/restore has no executed evidence, and scale beyond 1M rows per side is untested.

## Completed engineering iterations

1. Closed frontend development dependency advisories by upgrading the toolchain and verifying clean install, audit, typecheck, lint, unit tests, production build, and Playwright E2E under Node.js 24.24.0.
2. Fixed PII primary-key disclosure in persisted diffs, API responses, matched samples, summary/diagnostic data, and exports; added API and end-to-end regression tests.
3. Defined one authoritative benchmark wall-clock, preserved the earlier engine timer separately, made report names unique/non-overwriting, and ran fresh 250K/1M benchmarks.
4. Verified Windows startup with the available Node 18 runtime when using a prebuilt bundle and with Node 24 when rebuilding.
5. Inspected and committed the reviewed application baseline; local tool binaries, generated datasets, caches, and reports are ignored.

## Highest-priority next work

1. Run `docker build` and Docker Compose startup/health/persistence tests on a host or CI runner with Docker; update this ledger with observed results. This machine has no Docker, Podman, or nerdctl CLI, WSL is not installed, and this repository has no configured Git remote/CI runner.
2. Add hash-verified Python dependency resolution (or an equivalent reproducible supply-chain control) and validate a clean install.
3. Execute backup/restore and process-interruption recovery drills against realistic local data, preserving evidence and testing integrity after recovery.
4. Extend independent correctness/performance tests beyond 1M rows only when representative hardware and time are available.
5. Revisit ESLint 10 when the selected React Hooks lint plugin supports its peer contract; keep lint behavior and all tests intact.
