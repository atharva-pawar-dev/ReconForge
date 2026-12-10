# ReconForge v2.0 — System Architecture & Material Design Decisions

## 1. System Topology & Module Boundaries

ReconForge is a local-first enterprise data migration validation and reconciliation application organized into three strictly separated layers:

```text
CLI (cli.py / file_comp_optimized.py)        Browser UI (Vite + React 18 + TS + Tailwind)
               │                                           │ REST (/api/*) + WebSocket (/ws/runs/*)
               │                                           ▼
               │                             FastAPI Orchestration (backend/app/)
               │                               ├─ SQLite WAL Metadata DB (runs, pairs, profiles, events)
               │                               ├─ Bounded Run Worker Pool & Cancellation Registry
               │                               ├─ Allowlisted Filesystem & Artifact Gateways
               │                                           │
               └─────────────────────┬─────────────────────┘
                                     ▼
                   Reusable Domain Engine (backend/recon_engine/)
                     ├─ ingest.py       (Streaming views, RFC-4180 repair, shard union)
                     ├─ normalize.py    (Vectorized DECIMAL(38,18) & HUGEINT SQL semantics)
                     ├─ pk_discovery.py (Sampled >2M ranking + mandatory full-data verification)
                     ├─ reconcile.py    (Null-key isolation, dup policies, unindexed heap diffs)
                     ├─ diagnostics.py  (6-class vectorized SQL drift pattern classifiers)
                     ├─ batch.py        (5-pass pairing, manifest validation, worker budgeting)
                     ├─ exporters.py    (5-tab/3-tab Excel, Parquet/CSV.GZ, Audit HTML, JSON)
                     └─ demo_factory.py (Deterministic 8-feed migration chaos generator)
```

### Enforced Architectural Boundaries
1. **Engine Independence**: `backend/recon_engine` imports zero web framework (`fastapi`, `starlette`) or UI concepts.
2. **Single Source of Truth**: Both `cli.py`, the legacy `file_comp_optimized.py` adapter, and all FastAPI endpoints invoke the exact same `backend.recon_engine` pipeline. Comparison logic is never duplicated in route handlers or frontend code.
3. **Storage Split (SQLite vs. DuckDB)**:
   - **SQLite (`data/reconforge.sqlite3`, WAL mode)**: Stores only small relational metadata — saved profiles, run lifecycle state transitions, pair KPI summaries, allowlisted artifact records, and bounded WebSocket replay events (capped at 500 events/run).
   - **DuckDB (`runs/<run_id>/<pair>/pair_diffs.duckdb`)**: Serves as both the out-of-core analytical comparison engine (with per-worker isolated scratch/spill directories) and the per-pair persistent discrepancy query store. Millions of discrepancy rows never enter SQLite or browser memory.

---

## 2. Out-of-Core Execution & Memory Budgeting

1. **Single-Pass Streaming Normalization**:
   - Instead of materializing a full `src_raw` table and copying it into an equally wide `src_norm` table, `ingest.create_input_view` constructs a streaming DuckDB `VIEW` (`UNION ALL BY NAME` across shards in a single $O(S)$ pass with `__shard_index` provenance).
   - `reconcile.materialize_normalized_from_view` executes one CTAS scan from the streaming view into `src_norm` and `tgt_norm` (`SET preserve_insertion_order = false` during heavy normalization).
   - Original raw un-normalized strings are retrieved via the zero-disk streaming raw view **only** for discrepancy rows and the bounded `matched_sample` table when writing `pair_diffs.duckdb` and Excel/HTML reports.
2. **Spill-Friendly Unindexed Heap Tables**:
   - Large intermediate tables (`src_ranked`, `tgt_ranked`, `aligned_pairs`, `mismatch_pairs`) and the persistent `pair_diffs.duckdb` `discrepancies` table have **zero `PRIMARY KEY` or secondary ART indexes**, avoiding DuckDB's in-memory index footprint and allowing clean disk spilling under constrained `memory_limit`.
   - Multi-batch column comparison appends to an unindexed `mismatch_stage` heap table and deduplicates via DuckDB's spillable hash aggregation (`GROUP BY src_row_id`) only when `> 25` value columns require multiple batches.
3. **Total Worker Memory & Thread Budgeting**:
   - `batch.plan_worker_resource_budget` enforces `worker_count * per_worker_memory_limit <= total_memory_budget_bytes` (defaulting to ~65% of host physical RAM via `psutil`) and divides logical CPU cores across workers (`max(1, cpu_count // worker_count)`) to prevent nested thread oversubscription.

---

## 3. Correctness & Reconciliation Semantics

1. **Null-Key Isolation**:
   - Canonical `NULL` normalizes to genuine SQL `NULL` (not the string `'NULL'`).
   - Rows with `NULL` in any primary-key column are isolated into `INVALID_KEY_IN_SOURCE_A` / `INVALID_KEY_IN_TARGET_B` prior to alignment so `NULL` keys never match one another.
2. **Exact Numeric Canonicalization & Tolerances**:
   - Unsigned leading-zero identifiers matching `^0[0-9]+$` (e.g., `00123`) remain string identifiers and never equate to numbers even under positive numeric tolerance. Explicitly signed numeric literals (`+00123`, `-00123`) normalize as signed numbers (`123`, `-123`).
   - Pure integers up to 38 digits normalize via `HUGEINT`; decimals normalize via `DECIMAL(38, 18)` with underflow protection so tiny scientific values (e.g. `-1e-30`) never round to `0` under zero tolerance.
   - Numeric tolerance predicates compute `ABS(sa_dec - ta_dec)` in exact `DECIMAL(38, 18)` arithmetic first, eliminating IEEE-754 `DOUBLE` catastrophic cancellation. Finite `DOUBLE` fallback applies only to extreme scientific exponents outside `DECIMAL(38, 18)` range and is recorded in `approx_tolerance_fallback_cols`.
3. **Auto-PK Sampled Fast-Path + Mandatory Full-Data Verification**:
   - Above `2,000,000` rows, candidate columns and composite combinations are ranked on a deterministic stride sample (`__row_id % stride = 1`, up to `1,000,000` rows).
   - Winning candidates are **always verified against 100% of full Source and Target datasets** before certifying uniqueness. If no candidate meets minimum reliability criteria, `KeyReviewRequiredError` is returned rather than falling back to all columns.
4. **Evidence-Based Drift Diagnostics**:
   - Six vectorized SQL classifiers (`CONSTANT_MULTIPLIER`, `CONSTANT_OFFSET`, `PRECISION_ROUNDING`, `STRING_TRUNCATION`, `NULL_DEFAULT_COERCION`, `WHITESPACE_OR_CASE_DRIFT`) evaluate up to 250,000 mismatched pairs per column in DuckDB.
   - Columns with `< 5` mismatches return `INSUFFICIENT_EVIDENCE` rather than overconfident claims.

---

## 4. Material Implementation Assumptions

- **Repository-Local Git Initialization**: Because reconnaissance detected an unrelated `.git` directory in a parent user home directory, an isolated `.git` repository was initialized in the workspace root so `.gitignore` and version-control checks strictly protect this project without touching outside user files.
- **Verified Frontend Toolchain**: Node.js `v24.24.0` was used to verify Vite `8.4.2`, Vitest `5.1.2`, Playwright `1.65.2`, ESLint `9.39.1`, and TypeScript ESLint `8.75.0`. The frontend declares Node.js `>=22.13.0`; ESLint remains on the latest 9.x line because the React Hooks lint plugin's declared peer range excludes ESLint 10.
- **Excel Input Readers**: `.xlsx` files stream via `openpyxl` (`read_only=True, data_only=True`) with zero `pandas` dependency. Legacy binary `.xls` is treated as an optional format requiring `xlrd` and fails with an explicit installation/conversion message when `xlrd` is absent.
