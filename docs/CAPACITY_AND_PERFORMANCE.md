# Capacity & Performance Assessment

## 1. Verified Benchmark Envelope (10-Column Synthetic CSV, Seed 42, `2GB` DuckDB Limit)

Executed on Windows 10 host (`8` logical cores, `5.95 GB` physical RAM) under the unified wall-clock contract (`timings_seconds.total_seconds`):

| Tag | Rows per side | Actual input total | Total wall-clock | Combined rows/s | Peak RSS | Peak spill | Report |
|---|---:|---:|---:|---:|---:|---:|---|
| `release-closure-20261211T0140Z` (baseline) | 250,000 | 499,250 | 36.09 s | 13,833 / s | 884.57 MB | 95.53 MB | `benchmark_250000_seed42_release-closure-20261211T0140Z.json` |
| `release-closure-20261211T0140Z` (baseline) | 1,000,000 | 1,997,000 | 157.00 s | 12,720 / s | 1,718.83 MB | 772.54 MB | `benchmark_1000000_seed42_release-closure-20261211T0140Z.json` |
| `perf-1m-v2` (optimized raw scan) | 1,000,000 | 1,997,000 | **93.75 s** | **21,301 / s** | **1,001.31 MB** | **296.16 MB** | `benchmark_1000000_seed42_perf-1m-v2.json` |
| `scale-2m5-v2` (2.5M scale proof) | 2,500,000 | 4,992,500 | **220.24 s** | **22,669 / s** | **1,330.87 MB** | **736.60 MB** | `benchmark_2500000_seed42_scale-2m5-v2.json` |

- `scale-2m5-v2` diff-store warm P50 cursor latency across `92,500` discrepancy rows: `95.35 ms` – `117.03 ms` (`pair_diffs.duckdb` size `4.762 MB`).

## 2. Resource Bounds, Concurrency & Failure Testing

- **Worker Memory Floor**: `config.py` enforces minimum `128MB` per worker (constrained testing showed `64MB` triggers DuckDB allocator OOM on wide `35`-column joins). `RuleSettingsModel` caps single-worker API settings at `64GB` and `parallel_jobs <= 16`.
- **Wide-Schema & Spill Verification (`test_capacity_and_failure.py`)**: Tested `35` value columns (`>25` column batch deduplication), duplicate-heavy `multiset` load (`3,150` rows/side, `1,050` mismatches) under `192MB` DuckDB limit with exact reconciliation accuracy and zero leftover `duckdb_spill_*` directories.
- **API Concurrency Queueing & Cancellation**: Tested `max_concurrent_runs=1` with 3 concurrent API submissions and active cancellation (`POST /api/runs/{id}/cancel`), confirming terminal states and clean spill teardown.
- **Supported Scale Caveat**: Do **not** claim verified SLA performance beyond **2,500,000 rows per side (~5M total rows)** or on schemas vastly wider than tested without fresh representative hardware benchmarking.
