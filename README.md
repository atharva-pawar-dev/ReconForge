# ReconForge v2.0

**Local-First Out-of-Core Enterprise Data Reconciliation & Migration Validation Application**

ReconForge compares source and target datasets during enterprise data migrations—from single-file sanity checks to parallel multi-feed UAT batches and multi-shard extracts—combining a DuckDB out-of-core analytical engine, a backward-compatible CI/CD CLI, and an operational local web workspace.

---

## Key Capabilities

- **Multi-Format & Compressed Streaming Ingestion**: `.csv`, `.psv`, `.tsv`, `.txt`, `.dat`, `.parquet`/`.pq`, `.jsonl`/`.ndjson`, `.json`, streaming `.xlsx` (via OpenPyXL `read_only=True`, no `pandas` required), plus `.gz` and `.zst`/`.zstd` compression, BOM/UTF-8/UTF-16/CP1252 encoding detection, and RFC-4180-aware structural CSV repair with ambiguous-row quarantine (`ingestion_issues.json`).
- **Exact Financial & Migration Semantics**:
  - `DECIMAL(38, 18)` and `HUGEINT` canonicalization and tolerance comparisons (`|src - tgt| <= max(abs_tol, rel_tol * max(|src|, |tgt|))`) without IEEE-754 `DOUBLE` precision collapse.
  - Preserves unsigned leading-zero string identifiers (`00123 != 123`), isolates `NULL` primary keys so `NULL` never joins to `NULL`, and enforces `first`, `multiset`, or `error` duplicate policies.
  - Configurable ambiguous date policy (`MDY`, `DMY`, `ISO_ONLY`) keeping timezone-aware timestamps distinct from date-only values.
- **Verified Auto-PK Discovery**: Exact bitmask-pruned search up to 2M rows; deterministic stride-sampled ranking above 2M rows followed by mandatory **100% full-data uniqueness verification**.
- **Spill-Friendly Out-of-Core Diffs**: Single-pass streaming CTAS normalization, unindexed DuckDB heap tables (`0` in-memory `PRIMARY KEY` indexes on large mismatch tables), memory-budgeted parallel workers, and per-pair persistent `pair_diffs.duckdb` with server-side keyset cursor pagination.
- **Six-Class SQL Root-Cause Drift Diagnostics**: Vectorized SQL pattern detection (`CONSTANT_MULTIPLIER`, `CONSTANT_OFFSET`, `PRECISION_ROUNDING`, `STRING_TRUNCATION`, `NULL_DEFAULT_COERCION`, `WHITESPACE_OR_CASE_DRIFT`) with minimum-sample guards (`INSUFFICIENT_EVIDENCE` below 5 mismatches) and zero external LLM/network calls.
- **Client Sign-Off Artifacts**:
  - Per-pair 5-tab Excel workbook (`Summary`, `Reconciliation Report`, `Column Mismatch Profile`, `Numeric Aggregates`, `Schema Drift`) with formula-injection neutralization and neutral orphan formatting.
  - `Master_Batch_Summary.xlsx` (`Batch Overview`, `Pair Scorecard` with relative links, `Unpaired Files`).
  - Self-contained `audit_certificate.html` (streaming SHA-256 digests, schema/config fingerprints, print-to-PDF CSS, optional PII presentation masking).
  - Machine-readable JSON summaries and full Parquet (ZSTD) / CSV.GZ discrepancy exports.

---

## Quick Start (Windows Local Web Application)

Launch the full local application bound strictly to `http://127.0.0.1:8000`:

The Windows launcher requires Python 3.11+. Node.js 22.13+ is required when the frontend bundle must be built; Node.js 24 LTS is the verified frontend build/test runtime.

```powershell
.\run_reconforge.bat
# Or via PowerShell directly:
powershell -ExecutionPolicy Bypass -File .\run_reconforge.ps1
```

Once open at `http://127.0.0.1:8000`:
1. Click **Generate & Load 8-Feed Demo** in the top bar to generate and inspect the deterministic 8-feed migration dataset (`Customers`, `Orders`, `Invoices`, `Inventory`, `GL_Entries`, `Shipments`, `Products`, `Tax_Rates` + orphan source file).
2. Review proposed 1-to-1 feed pairings, open **Configure Rules & Tolerances**, optionally save a `.recon.json` profile, and click **Launch Reconciliation Run**.
3. Watch live WebSocket phase telemetry, explore discrepancies in the virtualized diff grid, inspect drift diagnostics and control totals, download sign-off artifacts, and track progression in **UAT History & Trends**.

---

## Headless CLI & Backward-Compatible Usage

Both `cli.py` and `file_comp_optimized.py` invoke the exact same engine and preserve the established exit-code contract:
- `0` — Reconciliation passed under the configured acceptance policy (zero unpaired/error items).
- `2` — Completed reconciliation found discrepancies above threshold, unpaired/ambiguous files, invalid keys, or `--dup-mode error` policy failure.
- `1` — Runtime, configuration, manifest validation, or missing-input error (takes precedence over `2` if any pair errors in a batch).

```powershell
# Single-file pair comparison
.\.venv\Scripts\python.exe cli.py --src data\src.csv --tgt data\tgt.csv --out runs\single --keys ORDER_ID --abs-tol 0.01

# Smart folder-to-folder batch reconciliation across parallel workers
.\.venv\Scripts\python.exe file_comp_optimized.py --src data\demo_8feed\source --tgt data\demo_8feed\target --out runs\batch --parallel-jobs 2

# Manifest-driven batch (CSV, YAML, or JSON)
.\.venv\Scripts\python.exe cli.py --manifest data\demo_8feed\demo_manifest.yaml --out runs\manifest_out

# Multi-shard merged dataset reconciliation
.\.venv\Scripts\python.exe cli.py --src "data\shards_s\part_*.csv" --tgt "data\shards_t\part_*.csv" --merge-shards --out runs\shards

# Retention cleanup (deletes ONLY ReconForge-owned run directories under --out older than N days)
.\.venv\Scripts\python.exe cli.py --out runs --cleanup-older-than-days 14
```

---

## Declared KPI Definitions

- **Row Key Alignment Rate (`key_match_rate_pct`)**: `aligned_records / max(source_rows, target_rows) * 100.0`
- **Unique-Key Record Match Rate (`overall_match_rate_pct`)**: `matched / unique_keys_evaluated * 100.0`, where `unique_keys_evaluated = matched + value_mismatch + only_in_src + only_in_tgt`. This KPI governs the `max_mismatch_pct` acceptance threshold (subject to zero invalid primary keys and zero quarantined malformed records).
- **Total Discrepancies (`total_discrepancies`)**: `value_mismatch + only_in_src + only_in_tgt + duplicates_src + duplicates_tgt + invalid_keys_src + invalid_keys_tgt + quarantined_src + quarantined_tgt`.

---

## Verification & Benchmarking

```powershell
# Hash-verified full backend/test install for a fresh virtual environment (the Windows launcher installs this lock)
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-lock.txt

# Backend unit, CLI, API, and security suites
.\.venv\Scripts\python.exe -m pytest backend/tests -v

# Frontend TypeScript check, ESLint, Vitest unit tests, production build, and Playwright E2E
cd frontend
npm ci
npm run typecheck
npm run lint
npm run test
npm run build
npx playwright test
cd ..

# Deterministic 250K-row chaos benchmark
.\.venv\Scripts\python.exe benchmarks/chaos_benchmark.py --rows 250000 --seed 42 --tag release-example-250k
```

Benchmark report names include the tag and refuse to overwrite existing artifacts. Temporary generated datasets are kept under the ignored `benchmarks\tmp\` directory and removed unless `--keep-files` is supplied.

Full backend/development pins are maintained in `requirements-pins.in`; `requirements-lock.txt` contains hashes for local use and testing. The Docker image uses the smaller runtime-only `requirements-runtime-lock.txt`, generated from `requirements-runtime.in` with the full pins as constraints. Both install paths enforce pip `--require-hashes`.

For local Docker use, run `docker compose up --build`; the Compose port is bound only to host loopback. Do not use `docker run -p 8000:8000` for this unauthenticated service, as Docker normally publishes that port on all host interfaces. The image and Compose runtime have not yet been executed in this environment.

---

## Documentation Index

- [Baseline Audit](docs/BASELINE_AUDIT.md) — Legacy contract verification and defects repaired.
- [System Architecture](docs/ARCHITECTURE.md) — Engine design, out-of-core execution, and material assumptions.
- [Security & Data Handling](docs/SECURITY_AND_DATA_HANDLING.md) — Loopback isolation, allowlists, PII masking scope, and limitations.
- [Verification Report](docs/VERIFICATION.md) — Exact commands executed, test counts, benchmark measurements, and environment gates.
- [Production Readiness Ledger](docs/PRODUCTION_READINESS_LEDGER.md) — Current release gates, decision, and prioritized next steps.
- [Known Limitations](docs/KNOWN_LIMITATIONS.md) — Deployment, security, dependency, and performance constraints.
- [Engineering Changelog](docs/ENGINEERING_CHANGELOG.md) — Verified engineering iterations and baseline history.
