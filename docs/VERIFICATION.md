# Release Verification Report

## Environment and scope

Verification was performed on Windows from the ReconForge workspace root. Python commands use the workspace `.venv`; frontend commands use the checksum-verified Node.js `v24.24.0` portable runtime with npm `11.21.3`. Docker is not installed in this environment.

The application repository had no prior commits and 84 untracked project files at the start of this closure. All intended project files were reviewed before the workspace-only initial baseline commit; generated data, reports, caches, dependencies, and local tool binaries are ignored. The unrelated parent home-directory repository was not staged or modified.

The continuing gate ledger is [PRODUCTION_READINESS_LEDGER.md](PRODUCTION_READINESS_LEDGER.md); [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) records residual constraints and [ENGINEERING_CHANGELOG.md](ENGINEERING_CHANGELOG.md) summarizes completed iterations.

## Release-gate matrix

| Gate | Evidence | Status |
|---|---|---|
| Python backend, CLI, API, integration, and security suites | `.\.venv\Scripts\python.exe -m pytest backend\tests -q` | **PASS** - 28 passed; one existing Starlette/httpx deprecation warning |
| Focused security suite | `.\.venv\Scripts\python.exe -m pytest backend\tests\test_security.py -vv` | **PASS** - 5 passed: filesystem traversal/symlink escapes, artifact traversal/tampering, Host/Origin guards, loopback-only Docker Compose publication, and static outbound-network audit |
| PII-as-primary-key regression | API regression plus pipeline regression exercise diff records, matched samples, summary JSON, HTML, Excel, and Parquet | **PASS** - masked primary-key values are not present in tested outputs |
| Frontend clean dependency install | Node.js `v24.24.0`; `npm ci --no-audit --no-fund` | **PASS** |
| Frontend TypeScript check | `npm run typecheck` | **PASS** |
| Frontend lint | `npm run lint` | **PASS** - zero warnings |
| Frontend unit tests | `npm run test` | **PASS** - 4 passed |
| Frontend production build | `npm run build` | **PASS** - Vite `8.4.2`; 298.60 kB JS (83.77 kB gzip) |
| Browser end-to-end workflow | `npm run e2e` using Playwright `1.65.2` and Chromium `159.0.8154.6` | **PASS** - complete eight-feed workflow passed (1 test, 46.7 s) |
| Full frontend dependency audit | `npm audit` | **PASS** - 0 vulnerabilities (0 info, low, moderate, high, or critical) |
| Frontend production dependency audit | `npm audit --omit=dev` | **PASS** - 0 vulnerabilities |
| Node compatibility | Frontend declares `node >=22.13.0`; Node `24.24.0` passed all frontend checks | **PASS** |
| Full Python/dev hash lock | `pip-compile --generate-hashes` from `requirements-pins.in`; `pip download --require-hashes` for Windows CPython 3.11 and Linux manylinux x86_64 | **PASS** - 35 exact package pins unchanged; 682 artifact hashes; Windows and Linux wheels matched |
| Python clean locked install | `python -m pip install --require-hashes -r requirements-lock.txt` in a fresh Python 3.11 virtual environment; `pip check`; full suite using that interpreter | **PASS** - clean install, no broken requirements, 28 tests passed |
| Minimal Python runtime lock | `pip-compile --generate-hashes` from `requirements-runtime.in` with `requirements-pins.in` constraints; hash-enforced Windows and Linux wheel downloads | **PASS** - 24 packages / 662 hashes; pytest/httpx development tooling excluded |
| Minimal runtime install/startup | Fresh Python 3.11 venv, `pip install --require-hashes -r requirements-runtime-lock.txt`, `pip check`, then Uvicorn `/api/ready` smoke test | **PASS** - clean runtime environment reached ready and was stopped |
| Windows launcher | Prebuilt-bundle startup with the available Node `18.17.0`; forced frontend rebuild with Node `24.24.0` | **PASS** - both startup checks reached readiness and stopped the server cleanly; Node 22.13+ is required only when rebuilding the frontend |
| 250K-row benchmark | `benchmarks/results/benchmark_250000_seed42_release-closure-20261211T0140Z.json` | **PASS** - fresh run and accuracy assertions passed |
| 1M-row benchmark | `benchmarks/results/benchmark_1000000_seed42_release-closure-20261211T0140Z.json` | **PASS** - fresh run and accuracy assertions passed |
| Benchmark timing contract and artifact preservation | Both new JSON reports have identical `timings_seconds.total_seconds` and `throughput.elapsed_seconds`; previous fixed-name reports remain present | **PASS** |
| Docker image / Compose runtime | Docker CLI is unavailable | **BLOCKED** - build and container runtime were not tested |
| Docker dependency configuration | Dockerfile uses Node `24-alpine` for the frontend builder and installs the 24-package `requirements-runtime-lock.txt` with `--require-hashes` | **PASS (static review only)** |
| Docker published-port boundary | Security regression test parses `docker-compose.yml` and asserts host-loopback-only port publishing | **PASS (static configuration check)** - manually publishing with `docker run -p 8000:8000` remains an unsupported, unsafe operator configuration |
| Larger benchmark tiers, non-Windows environments, and multi-user deployment | No execution evidence in this closure | **NOT TESTED** |
| Production readiness | This report establishes local test and audit results only; see residual limitations below | **NOT CERTIFIED** |

The previously reported failing security-test command could not be recovered from session history. It was rerun explicitly with the workspace interpreter; the complete focused security suite passed. No environment failure or test failure reproduced.

## Benchmark measurement contract and results

The original discrepancy was due to different timer boundaries. The engine's `timings.total_seconds` was captured before final HTML/summary JSON writing and final cleanup. The benchmark's outer timer covered the complete `execute_single_pair` call, including those steps. The report now uses the benchmark wall-clock around that full call as the one authoritative total and mirrors it in both `timings_seconds.total_seconds` and `throughput.elapsed_seconds`. The earlier engine measurement is preserved separately as `timings_seconds.engine_total_seconds`. Dataset generation, post-run diff-query latency sampling, and benchmark JSON/Markdown writing are excluded; phase measurements are not expected to sum to the authoritative total.

Both runs used seed `42`, a `2GB` DuckDB memory limit, automatic thread selection, and unique artifact tags. The benchmark script refuses to overwrite an existing tagged report and stores transient generated datasets under the ignored `benchmarks/tmp/` directory. Existing fixed-name reports were preserved.

| Rows per side configured | Actual source / target rows | Value mismatches | Source-only / target-only | Authoritative wall-clock | Combined rows/s | Peak RSS | Peak spill |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 250,000 | 250,000 / 249,250 | 7,500 | 1,250 / 500 | 36.0911 s | 13,833.1 | 884.57 MB | 95.53 MB |
| 1,000,000 | 1,000,000 / 997,000 | 30,000 | 5,000 / 2,000 | 156.9995 s | 12,719.8 | 1,718.83 MB | 772.54 MB |

The expected injected discrepancy counts matched the benchmark assertions. These measurements apply only to this Windows host and synthetic ten-column CSV workload; do not extrapolate linearly to larger datasets.

## Security review and remediation

The implementation review covered audit-report HTML/XSS handling, filesystem allowlists and symlink boundaries, local API Host/Origin checks, SQL identifiers and parameterized values, logging and export paths, PII masking, opaque artifact downloads, subprocess use, and runtime external-network behavior.

| Finding | Severity | Remediation / evidence |
|---|---|---|
| Configured PII columns used as primary keys bypassed masking in persisted diff keys and some presentation samples, including the Excel mismatch profile. | **MEDIUM - fixed** | Primary-key projections, matched samples, key examples, and PII-valued drift diagnostics now use the shared masking rules. API and end-to-end regression tests assert that raw values do not appear in the diff response, diff store, matched sample, summary JSON, HTML, Excel, or Parquet. |
| The container listens on `0.0.0.0` without API authentication; a manually published Docker port can expose filesystem browsing, run controls, and artifacts beyond the local host. | **HIGH - deployment-dependent; mitigated for supported Compose use, not eliminated for arbitrary Docker publishing** | `docker-compose.yml` binds only to `127.0.0.1`; a security regression test asserts this boundary. Documentation warns against `docker run -p 8000:8000` and requires an authenticated deployment boundary for non-loopback access. Docker runtime behavior is still untested. |

No other exploitable issue was confirmed in the reviewed paths. The security regression suite covers traversal/symlink escapes, artifact download traversal/tampering, Host/Origin guards, loopback-only Compose publication, and a static no-runtime-network audit. Spreadsheet formula-injection and HTML escaping protections remain covered by their existing tests.

The initial dependency audit reported 19 frontend development/test findings (8 moderate, 9 high, 2 critical). Vite, Vitest, Playwright, and TypeScript ESLint were upgraded under Node 24; the final full and production npm audits both report zero vulnerabilities. ESLint is pinned to `9.39.1` because the React Hooks lint plugin's declared peer range excludes ESLint 10. npm currently marks ESLint 9 as no longer supported upstream; this maintenance caveat is disclosed rather than bypassing the plugin's peer contract.

The failed initial Playwright attempt was an environment prerequisite failure: the upgraded Playwright version required its matching Chromium binary. Chromium was installed into the ignored workspace-local `.release-tools/` directory, after which the full browser workflow passed.

## Residual limitations

- Docker image build and Compose runtime remain **BLOCKED** because Docker is unavailable. The Dockerfile was inspected statically only.
- Direct Docker port publishing without a loopback host address remains unsafe for this unauthenticated, single-user API; only the loopback-bound Compose configuration is the supported local container setup.
- Python tests emit one Starlette warning recommending `httpx2`; it did not fail tests.
- ESLint `9.39.1` is no longer supported upstream; upgrading to ESLint 10 remains dependent on compatible React Hooks lint plugin peer support.
- The Python lock includes artifact SHA-256 hashes, verified against Windows and Linux wheels; package publisher identity and package-index provenance are not independently attested.
- The app is designed for one local user and has no built-in authentication. Do not expose it to an untrusted network without an authenticated deployment boundary and multi-user storage isolation.
- PII masking is presentation redaction, not encryption or secure erasure. Explicitly configured columns take precedence; unusual sensitive column names must be configured by operators.
- No benchmark above 1,000,000 rows per side, no non-Windows host, and no multi-user or production deployment were tested. This evidence does not certify production readiness.
