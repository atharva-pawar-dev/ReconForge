# Baseline Audit — Legacy Reconciliation Engine (`file_comp_optimized.py`)

## 1. Environment & Workspace Discovery

- **Operating System**: Windows (PowerShell 5.1)
- **Workspace State**: Single source file `file_comp_optimized.py` (2,485 lines) at repository root. An unrelated `.git` directory existed in a parent user directory, so an isolated repository-local `.git` was initialized in the workspace root to protect outside files.
- **Detected Runtimes**:
  - Python 3.11.4 (`C:\Python311\python.exe`) — selected for `.venv` virtual environment
  - Python 3.13.5 (also installed locally)
  - Node.js `v18.17.0` LTS and npm `9.8.1` (`C:\Program Files\nodejs\`)
  - Docker: **Not installed** on this workstation (container definitions will be validated statically and reported as an unverified runtime gate)
- **Legacy archive**: The prior implementation is preserved at `legacy/file_comp_optimized_original.py`; workstation-specific input/output paths were redacted before release review.

---

## 2. Verified Baseline Compilation & CLI Contract

### Initial Compile Check
Running `python -m py_compile file_comp_optimized.py` on the unmodified snapshot failed with exit code `1`:
```text
IndentationError: unexpected indent (file_comp_optimized.py, line 361)
```
Line 361 (`normalized_prefixes = ...` inside `_extract_file_stems`) had 5 leading spaces instead of 4.

### Verified Legacy Public API & CLI Surface
The baseline script exposes:
- **Public Symbols**: `Config`, `PairRunResult`, `ReconStats`, `DuplicateKeyError`, `DEFAULT_BATCH_JOBS`, `DEFAULT_KEY_COLUMNS`, `DEFAULT_IGNORE_COLUMNS`, `MAX_EXCEL_SAMPLE_ROWS`, `MATCHED_SAMPLE_ROWS`, `STATUS_ORDER`, `SUPPORTED_DATA_EXTS`, `COMPRESSION_EXTS`, `DEFAULT_KNOWN_PREFIXES`, `pair_directory_files`, `load_manifest_jobs`, `execute_single_pair`, `run_bulk_batch`, `run`, `main`.
- **CLI Arguments**:
  `--config`, `--manifest`, `--src`, `--tgt`, `--out`, `--keys`, `--ignore`, `--ignore-pattern`, `--include-cols`, `--col-map`, `--abs-tol`, `--rel-tol`, `--normalize-dates`, `--normalize-booleans`, `--case-sensitive`, `--no-trim`, `--dup-mode` (`first`, `multiset`, `error`), `--export-diffs`, `--max-sample`, `--matched-sample`, `--max-mismatch-pct`, `--memory-limit`, `--threads`, `--merge-shards`, `--parallel-jobs`, `--pair-prefixes`.
- **Routing Branches (`run(cfg)`)**:
  1. `cfg.manifest_path` -> CSV/JSON/YAML manifest batch (`run_bulk_batch`)
  2. `cfg.batch_jobs` -> configured job list batch (`run_bulk_batch`)
  3. `isdir(path_a) and isdir(path_b) and not merge_shards` -> smart folder pairing (`pair_directory_files` + `run_bulk_batch`)
  4. Otherwise -> single pair or merged shard dataset (`execute_single_pair`)
- **Exit-Code Contract**:
  - `0`: Reconciliation passed (`total_discrepancies == 0` or `mismatch_rate_pct <= max_mismatch_pct`, zero unpaired files, zero runtime errors).
  - `2`: Discrepancies exceeded threshold, unpaired orphan/ambiguous files present in batch, or `--dup-mode error` policy triggered (`DuplicateKeyError`).
  - `1`: Runtime, configuration, missing input, schema/key missing, or empty batch error.
- **Core Status Literals**:
  `VALUE_MISMATCH`, `ONLY_IN_SRC`, `ONLY_IN_TGT`, `DUPLICATE_IN_SOURCE_A`, `DUPLICATE_IN_TARGET_B` (plus `MATCH` in sample rows).
- **Legacy Output Layout**:
  - Per-pair folder (`<base>_v<version>` in standalone mode, `<idx:02d>_<feed>` in batch mode):
    - `<src_base>_Reconciliation_Report.xlsx`
    - `<src_base>_summary.json`
    - `<src_base>_Reconciliation_Execution.log`
    - Optional full diff export (`.parquet`, `.csv.gz`, `.csv`, `.duckdb`)
  - Batch folder (`Batch_Reconciliation` / `Batch_Reconciliation_v1.0`):
    - `Master_Batch_Summary.xlsx`
    - `batch_summary.json`
    - `Batch_Execution.log`

---

## 3. Confirmed Correctness, Memory, and Security Defects in Legacy Snapshot

1. **Syntax Failure (`IndentationError` at line 361)**: Blocks module import and CLI startup completely.
2. **Unbounded In-Memory Index on `mismatch_pairs` (line 1270)**:
   Declares `CREATE TABLE mismatch_pairs (src_row_id BIGINT PRIMARY KEY, tgt_row_id BIGINT)`. DuckDB maintains `PRIMARY KEY` ART indexes in memory without disk spilling, risking OOM on high-discrepancy datasets.
3. **IEEE-754 `DOUBLE` Tolerance Precision Loss (lines 1186–1190 & 1584)**:
   `_col_diff_predicate` casts values to `DOUBLE` whenever `abs_tol > 0` or `rel_tol > 0`, losing precision beyond ~15–17 significant digits for `DECIMAL(38,18)` financial amounts. Excel cell highlighting (`_cells_equal`) similarly casts to Python `float`.
4. **Null Primary Keys Colliding as Matches (lines 994 & 1204)**:
   `build_norm_expr` converts SQL `NULL` and empty/null tokens into the string literal `'NULL'`, and `reconcile_duckdb` joins on `s.key = t.key`. Consequently, `'NULL' = 'NULL'` evaluates to `TRUE`, falsely pairing unrelated null-key records across Source and Target!
5. **Redundant Full-Table Materializations & $O(S^2)$ Shard Union (lines 916–945, 1950–1992)**:
   - Multi-shard ingestion executes `CREATE OR REPLACE TABLE raw_union AS SELECT * FROM raw_union UNION ALL BY NAME ...` inside a loop, rewriting accumulated data on every shard.
   - Single-pair flow materializes `src_raw`, copies all columns into `src_norm`, drops `src_raw` (losing raw source strings for audit presentation), and in Auto-PK mode executes an extra full-table `UPDATE` per detected key column.
6. **Auto-PK Discovery Scalability & Weak Fallback (lines 1051–1153)**:
   - Executes exact full-table `COUNT(DISTINCT)` and `GROUP BY` across combinatorial candidates regardless of row count (no sampled ranking fast path above 2M rows).
   - Counts `'NULL'` string tokens toward distinct key values instead of penalizing null keys.
   - Falls back to `list(common_cols)` (all columns) if no candidate succeeds, masking key-discovery failure.
7. **Line-Oriented CSV Repair & Silent `errors="replace"` (lines 728–798, 854–901)**:
   - Uses `errors="replace"` without recording encoding replacement warnings.
   - Detects delimiters from `head_lines[0]` only.
   - Splits lines with `line.split(delim)`, corrupting valid RFC-4180 quoted multiline records, guessing tied/ambiguous wide-row merges without quarantining ambiguous rows, and recording no structured `ingestion_issues` artifact.
8. **Undocumented `pandas` Dependency for Excel Input (lines 818–826)**:
   Loads entire `.xlsx` files into memory via `pandas.read_excel` rather than streaming via `openpyxl` (`read_only=True`).
9. **Conditional Omission of Required Workbook Tabs (lines 1684, 1698, 1720, 1829)**:
   Skips `Column Mismatch Profile`, `Numeric Aggregates`, `Schema Drift`, and `Unpaired Files` sheets when empty, violating the fixed 5-tab / 3-tab workbook contract, and mutates display headers to uppercase instead of preserving source/target labels.
10. **Hardcoded Personal Default Paths (lines 55–57)**:
    Defaults `DEFAULT_PATH_A`, `DEFAULT_PATH_B`, and `DEFAULT_OUTPUT_DIR` to machine-specific user paths rather than safe environment/configured paths with actionable validation errors.
11. **Parallel Worker Total Memory Unbounded (lines 1942, 2247)**:
    Applies `memory_limit = '4GB'` per worker without budgeting `parallel_jobs * worker_memory_limit` against available system memory.

---

## 4. Compatibility & New Implementation Scope

### Compatibility Decisions
- `file_comp_optimized.py` will remain a working CLI and Python import adapter delegating all execution to `backend.recon_engine` (no forked comparison logic).
- All 26 legacy CLI flags, exit codes (`0`, `2`, `1`), status literals (`VALUE_MISMATCH`, `ONLY_IN_SRC`, `ONLY_IN_TGT`, `DUPLICATE_IN_SOURCE_A`, `DUPLICATE_IN_TARGET_B`), JSON summary fields, and Excel workbook names/tabs are preserved.
- Additional statuses (`INVALID_KEY_IN_SOURCE_A`, `INVALID_KEY_IN_TARGET_B`, `QUARANTINED_ROW`) and richer metadata (`schema_version`, KPI definitions, diagnostics, `audit_certificate.html`, `pair_diffs.duckdb`) are added additively without breaking legacy consumers.
- Default unconfigured paths no longer reference personal user folders; when invoked with no inputs configured, the CLI exits cleanly with code `1` and an actionable message.

### Genuinely New Subsystems Being Built
1. **`backend/recon_engine`**: Modular domain package (`config`, `models`, `ingest`, `normalize`, `pk_discovery`, `reconcile`, `diagnostics`, `batch`, `exporters`, `demo_factory`).
2. **Six-Class SQL Drift Diagnostics**: `CONSTANT_MULTIPLIER`, `CONSTANT_OFFSET`, `PRECISION_ROUNDING`, `STRING_TRUNCATION`, `NULL_DEFAULT_COERCION`, `WHITESPACE_OR_CASE_DRIFT` with confidence scoring and minimum-evidence guards.
3. **Persistent Per-Pair Diff Store (`pair_diffs.duckdb`)**: Spill-friendly heap table storing discrepancies + matched sample with keyset cursor pagination and parameterized filtering.
4. **Self-Contained HTML Audit Certificate (`audit_certificate.html`)**: Streaming SHA-256 hashes, fingerprints, KPIs, control totals, diagnostics, optional PII masking, sign-off fields, and print-to-PDF CSS.
5. **Deterministic 8-Feed Migration Chaos Demo**: `Customers`, `Orders`, `Invoices`, `Inventory`, `GL_Entries`, `Shipments`, `Products`, `Tax_Rates` + orphan file + machine-readable expected-results manifest.
6. **FastAPI Service & Durable SQLite Lifecycle (`backend/app`)**: Full REST + replayable WebSocket progress telemetry, WAL persistence, restart `INTERRUPTED` recovery, profiles CRUD/import/export, allowlisted filesystem browser and artifact downloads.
7. **Operational Frontend (`frontend/`)**: Vite + React 18 + TypeScript strict + Tailwind CSS + `@tanstack/react-virtual` covering Job Setup (4 modes), Rule Studio, Active Run & Virtualized Diff Explorer, Saved Profiles, and UAT History & Trends.
8. **Verification, Packaging & Benchmarking**: `pytest` unit/integration/CLI/security suites, Vitest + Playwright browser E2E suite, `benchmarks/chaos_benchmark.py`, `run_reconforge.ps1` / `.bat`, multi-stage `Dockerfile` + loopback `docker-compose.yml`, and complete documentation.
