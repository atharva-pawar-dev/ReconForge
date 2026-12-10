#!/usr/bin/env python3
"""
Deterministic Chaos Benchmark for ReconForge (`benchmarks/chaos_benchmark.py`).

Generates realistic multi-column migration datasets with controlled drift defects, executes the full
out-of-core DuckDB reconciliation + persistent diff DB + audit export pipeline, measures peak RSS,
spill directory disk usage, phase timings, and representative server-side diff-query latencies,
and writes machine-readable JSON + Markdown reports under `benchmarks/results/`.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import platform
import random
import re
import shutil
import statistics
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import duckdb
import openpyxl
import psutil
import pydantic
import fastapi

from backend.recon_engine import Config, ENGINE_VERSION, execute_single_pair, query_pair_diffs


def _get_dir_size_bytes(root_dir: str) -> int:
    total = 0
    if not os.path.isdir(root_dir):
        return 0
    for dirpath, _, filenames in os.walk(root_dir):
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total


def generate_chaos_pair(work_dir: Path, rows: int, seed: int) -> Dict[str, Any]:
    """Generate deterministic Source and Target CSV feeds with realistic financial/migration columns and ~4% discrepancies."""
    rng = random.Random(seed)
    src_path = work_dir / f"chaos_src_{rows}.csv"
    tgt_path = work_dir / f"chaos_tgt_{rows}.csv"

    headers = [
        "ACCOUNT_ID",
        "TXN_SEQ",
        "BRANCH_CODE",
        "TXN_DATE",
        "CURRENCY",
        "LEDGER_AMOUNT",
        "TAX_AMOUNT",
        "ACTIVE_FLAG",
        "MERCHANT_NAME",
        "SETTLEMENT_NOTE",
    ]

    currencies = ("USD", "EUR", "GBP", "CAD", "SGD")
    base_date = dt.date(2026, 1, 1)

    mismatch_injected = 0
    orphan_src_injected = 0
    orphan_tgt_injected = 0

    t0 = time.perf_counter()
    with open(src_path, "w", encoding="utf-8", newline="", buffering=1024 * 1024) as fs, \
         open(tgt_path, "w", encoding="utf-8", newline="", buffering=1024 * 1024) as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(headers)
        wt.writerow(headers)

        for i in range(1, rows + 1):
            acct = f"ACC-{(i // 5) + 100000:07d}"
            seq = str((i % 5) + 1)
            branch = f"00{(i % 89) + 10}"  # Leading-zero string code
            t_date = (base_date + dt.timedelta(days=i % 280)).isoformat()
            curr = currencies[i % 5]
            amt_cents = 10_000 + ((i * 7919) % 5_000_000)
            amt_s = f"{amt_cents // 100}.{amt_cents % 100:02d}00"
            tax_s = f"{(amt_cents * 18) // 10000}.{(amt_cents * 18 // 100) % 100:02d}"
            flag_s = "Y" if (i % 2 == 0) else "N"
            merch_s = f"Enterprise Merchant Partner {(i % 5000):04d} Holdings"
            note_s = f"Batch settlement cycle {(i % 30) + 1}"

            if i % 200 == 0:
                # Source-only orphan (0.5%)
                ws.writerow([acct, seq, branch, t_date, curr, amt_s, tax_s, flag_s, merch_s, note_s])
                orphan_src_injected += 1
                continue

            ws.writerow([acct, seq, branch, t_date, curr, amt_s, tax_s, flag_s, merch_s, note_s])

            # Target side
            amt_t = amt_s
            merch_t = merch_s
            flag_t = "true" if flag_s == "Y" else "false"
            if i % 40 == 0:
                # Constant 1.18x multiplier drift on LEDGER_AMOUNT (2.5%)
                scaled = round((amt_cents / 100.0) * 1.18, 4)
                amt_t = f"{scaled:.4f}"
                mismatch_injected += 1
            elif i % 100 == 5:
                # String truncation at width 24 on MERCHANT_NAME (1.0%)
                merch_t = merch_s[:24]
                mismatch_injected += 1

            wt.writerow([acct, seq, branch, t_date, curr, amt_t, tax_s, flag_t, merch_t, note_s])

        # Inject 0.2% target-only orphans
        extra_tgt = max(5, rows // 500)
        for j in range(1, extra_tgt + 1):
            wt.writerow([
                f"ACC-99{j:05d}",
                "1",
                "0099",
                "2026-10-01",
                "USD",
                "500.0000",
                "90.00",
                "true",
                "New Target Only Counterparty",
                "Post-cutover insert",
            ])
            orphan_tgt_injected += 1

    gen_elapsed = time.perf_counter() - t0
    return {
        "source_path": str(src_path),
        "target_path": str(tgt_path),
        "source_size_mb": round(src_path.stat().st_size / (1024 * 1024), 2),
        "target_size_mb": round(tgt_path.stat().st_size / (1024 * 1024), 2),
        "generation_seconds": round(gen_elapsed, 3),
        "expected_mismatches": mismatch_injected,
        "expected_only_in_src": orphan_src_injected,
        "expected_only_in_tgt": orphan_tgt_injected,
        "columns": len(headers),
    }


def benchmark_diff_queries(diff_db_path: str) -> List[Dict[str, Any]]:
    """Measure cold and warm server-side DuckDB diff pagination & filter latencies."""
    scenarios = [
        ("page1_unfiltered_100", {"cursor": 0, "limit": 100}),
        ("filter_status_value_mismatch_100", {"cursor": 0, "limit": 100, "status": "VALUE_MISMATCH"}),
        (
            "filter_col_ledger_amount_failing_only",
            {"cursor": 0, "limit": 100, "status": "VALUE_MISMATCH", "column": "LEDGER_AMOUNT", "failing_columns_only": True},
        ),
        ("pk_substring_search", {"cursor": 0, "limit": 50, "pk_search": "ACC-01001"}),
        ("deep_cursor_after_1000", {"cursor": 1000, "limit": 100}),
    ]

    metrics: List[Dict[str, Any]] = []
    for name, kwargs in scenarios:
        # Cold / first execution
        t0 = time.perf_counter()
        first_res = query_pair_diffs(diff_db_path, **kwargs)
        cold_ms = (time.perf_counter() - t0) * 1000.0

        # 7 warm executions
        warm_samples = []
        for _ in range(7):
            tw = time.perf_counter()
            query_pair_diffs(diff_db_path, **kwargs)
            warm_samples.append((time.perf_counter() - tw) * 1000.0)

        metrics.append({
            "query_name": name,
            "filters": kwargs,
            "matched_total": first_res["total"],
            "returned_rows": len(first_res["rows"]),
            "cold_latency_ms": round(cold_ms, 2),
            "warm_p50_ms": round(statistics.median(warm_samples), 2),
            "warm_mean_ms": round(statistics.mean(warm_samples), 2),
            "warm_max_ms": round(max(warm_samples), 2),
        })
    return metrics


def _validate_artifact_tag(tag: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", tag):
        raise ValueError("Artifact tag must be 1-64 characters using letters, digits, dot, underscore, or hyphen.")
    return tag


def run_benchmark(
    rows: int,
    seed: int,
    memory_limit: str,
    threads: int,
    keep_files: bool,
    artifact_tag: str = "",
) -> Dict[str, Any]:
    results_dir = ROOT / "benchmarks" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    if not artifact_tag:
        artifact_tag = (
            dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + "_"
            + uuid.uuid4().hex[:8]
        )
    artifact_tag = _validate_artifact_tag(artifact_tag)
    json_out = results_dir / f"benchmark_{rows}_seed{seed}_{artifact_tag}.json"
    md_out = results_dir / f"benchmark_{rows}_seed{seed}_{artifact_tag}.md"
    if json_out.exists() or md_out.exists():
        raise FileExistsError(f"Benchmark artifact already exists; choose a new --tag: {artifact_tag}")

    temp_root = ROOT / "benchmarks" / "tmp"
    temp_root.mkdir(parents=True, exist_ok=True)
    work_root = Path(tempfile.mkdtemp(prefix=f"reconforge_bench_{rows}_", dir=temp_root))
    out_dir = work_root / "run_out"
    out_dir.mkdir(parents=True, exist_ok=True)

    proc = psutil.Process(os.getpid())
    baseline_rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
    peak_rss_mb = baseline_rss_mb
    peak_spill_mb = 0.0
    stop_monitor = threading.Event()

    def _monitor_resources() -> None:
        nonlocal peak_rss_mb, peak_spill_mb
        while not stop_monitor.is_set():
            try:
                rss = proc.memory_info().rss / (1024 * 1024)
                if rss > peak_rss_mb:
                    peak_rss_mb = rss
                if out_dir.is_dir():
                    for child in out_dir.iterdir():
                        if child.is_dir() and child.name.startswith("duckdb_spill_"):
                            sp_mb = _get_dir_size_bytes(str(child)) / (1024 * 1024)
                            if sp_mb > peak_spill_mb:
                                peak_spill_mb = sp_mb
            except Exception:
                pass
            stop_monitor.wait(0.03)

    try:
        print(f"Generating deterministic {rows:,}-row chaos dataset (seed={seed})...", flush=True)
        fixture = generate_chaos_pair(work_root, rows=rows, seed=seed)

        cfg = Config(
            path_a=fixture["source_path"],
            path_b=fixture["target_path"],
            output_dir=str(out_dir),
            key_columns=["ACCOUNT_ID", "TXN_SEQ"],
            normalize_booleans=True,
            normalize_dates=True,
            memory_limit=memory_limit,
            threads=threads,
            export_diffs=str(out_dir / "full_diffs.parquet"),
        )

        monitor_thread = threading.Thread(target=_monitor_resources, daemon=True)
        monitor_thread.start()
        t_exec = time.perf_counter()
        pair_res = execute_single_pair(cfg, explicit_out_dir=str(out_dir), quiet_console=True)
        exec_elapsed = time.perf_counter() - t_exec
        stop_monitor.set()
        monitor_thread.join(timeout=2.0)

        assert pair_res.status == "FAIL", f"Unexpected benchmark run status: {pair_res.status} ({pair_res.error_message})"
        assert pair_res.value_mismatch == fixture["expected_mismatches"]
        assert pair_res.only_in_src == fixture["expected_only_in_src"]
        assert pair_res.only_in_tgt == fixture["expected_only_in_tgt"]

        authoritative_elapsed = round(exec_elapsed, 4)
        reported_timings = dict(pair_res.timings)
        reported_timings["engine_total_seconds"] = reported_timings.pop("total_seconds", 0.0)
        reported_timings["total_seconds"] = authoritative_elapsed
        query_bench = benchmark_diff_queries(pair_res.diff_db_path)

        artifact_sizes_mb = {}
        for label, fp in (
            ("diff_duckdb_mb", pair_res.diff_db_path),
            ("full_diffs_parquet_mb", pair_res.full_diffs_path),
            ("excel_report_mb", pair_res.excel_report),
            ("audit_html_mb", pair_res.audit_html_path),
            ("summary_json_mb", pair_res.summary_json),
        ):
            artifact_sizes_mb[label] = round(os.path.getsize(fp) / (1024 * 1024), 3) if (fp and os.path.isfile(fp)) else 0.0

        total_rows_compared = pair_res.source_rows + pair_res.target_rows
        report: Dict[str, Any] = {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "environment": {
                "os": f"{platform.system()} {platform.release()} ({platform.version()})",
                "architecture": platform.machine(),
                "processor": platform.processor(),
                "logical_cores": os.cpu_count() or 1,
                "physical_cores": psutil.cpu_count(logical=False) or 1,
                "system_ram_gb": round(psutil.virtual_memory().total / (1024**3), 2),
                "python_version": platform.python_version(),
                "reconforge_version": ENGINE_VERSION,
                "duckdb_version": duckdb.__version__,
                "fastapi_version": fastapi.__version__,
                "pydantic_version": pydantic.__version__,
                "openpyxl_version": openpyxl.__version__,
            },
            "workload": {
                "seed": seed,
                "configured_rows_per_side": rows,
                "actual_source_rows": pair_res.source_rows,
                "actual_target_rows": pair_res.target_rows,
                "total_input_rows": total_rows_compared,
                "columns": fixture["columns"],
                "format": "CSV (UTF-8)",
                "source_size_mb": fixture["source_size_mb"],
                "target_size_mb": fixture["target_size_mb"],
                "duckdb_memory_limit": memory_limit,
                "duckdb_threads": threads if threads > 0 else min(8, os.cpu_count() or 4),
            },
            "timings_seconds": reported_timings,
            "measurement_contract": {
                "authoritative_total_seconds": "timings_seconds.total_seconds",
                "wall_clock_scope": "perf_counter around the complete execute_single_pair call, including final exports and cleanup",
                "excludes": [
                    "synthetic input generation",
                    "diff-query latency sampling",
                    "benchmark report writing",
                ],
                "engine_total_seconds": (
                    "timings_seconds.engine_total_seconds preserves the engine timer captured before final HTML/summary JSON writing and final cleanup"
                ),
                "phase_timings": "Phase timings are overlapping implementation measurements and do not sum to the authoritative wall-clock total.",
            },
            "throughput": {
                "elapsed_seconds": authoritative_elapsed,
                "combined_rows_per_second": round(total_rows_compared / max(authoritative_elapsed, 0.001), 1),
                "source_pairs_per_second": round(rows / max(authoritative_elapsed, 0.001), 1),
            },
            "memory_and_storage": {
                "baseline_process_rss_mb": baseline_rss_mb,
                "peak_process_rss_mb": round(max(peak_rss_mb, pair_res.peak_rss_mb), 2),
                "peak_spill_dir_mb": round(peak_spill_mb, 2),
                "artifact_sizes_mb": artifact_sizes_mb,
            },
            "accuracy_verification": {
                "matched": pair_res.matched,
                "value_mismatch": pair_res.value_mismatch,
                "only_in_src": pair_res.only_in_src,
                "only_in_tgt": pair_res.only_in_tgt,
                "detected_diagnostics": [
                    {"column": d["column"], "classifier": d["classifier_id"], "confidence_pct": d["confidence_pct"]}
                    for d in pair_res.diagnostics
                ],
            },
            "diff_store_query_latency": query_bench,
        }

        json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")

        q_lines = "\n".join(
            f"| `{q['query_name']}` | {q['matched_total']:,} | {q['returned_rows']} | {q['cold_latency_ms']:.2f} ms | {q['warm_p50_ms']:.2f} ms | {q['warm_max_ms']:.2f} ms |"
            for q in query_bench
        )
        md_text = f"""# ReconForge Chaos Benchmark Report ({rows:,} Rows/Side, Seed {seed})

- **Timestamp (UTC)**: {report['timestamp_utc']}
- **Host**: {report['environment']['os']} | {report['environment']['logical_cores']} logical cores | {report['environment']['system_ram_gb']} GB RAM
- **Runtime**: Python {report['environment']['python_version']} | DuckDB {report['environment']['duckdb_version']} | DuckDB `memory_limit={memory_limit}`
- **Dataset**: {pair_res.source_rows:,} Source rows ({fixture['source_size_mb']} MB) vs. {pair_res.target_rows:,} Target rows ({fixture['target_size_mb']} MB) × {fixture['columns']} columns

## Phase Timings & Throughput

| Metric | Measured Value |
|---|---:|
| Ingest & Streaming View Setup | {pair_res.timings.get('ingest_seconds', 0):.3f} s |
| Vectorized Canonical Normalization (CTAS) | {pair_res.timings.get('normalize_seconds', 0):.3f} s |
| Composite Key Validation | {pair_res.timings.get('pk_discovery_seconds', 0):.3f} s |
| Out-of-Core Alignment & Value Comparison | {pair_res.timings.get('reconcile_seconds', 0):.3f} s |
| 6-Class Drift Diagnostics & Control Totals | {pair_res.timings.get('diagnostics_and_aggregates_seconds', 0):.3f} s |
| Persistent Diff DB + Parquet + 5-Tab Excel + Audit HTML | {pair_res.timings.get('export_seconds', 0):.3f} s |
| **Authoritative End-to-End Wall-Clock** | **{authoritative_elapsed:.3f} s** |
| **Combined Throughput (Src + Tgt)** | **{report['throughput']['combined_rows_per_second']:,.0f} rows/sec** |
| **Peak Process RSS** | **{report['memory_and_storage']['peak_process_rss_mb']:.2f} MB** |
| **Peak DuckDB Spill Directory** | **{report['memory_and_storage']['peak_spill_dir_mb']:.2f} MB** |

## Persistent Diff Store (`pair_diffs.duckdb`) Query Latency

| Query Shape | Matching Rows | Page Size | Cold Latency | Warm p50 | Warm Max |
|---|---:|---:|---:|---:|---:|
{q_lines}

> **Measurement Contract**: The authoritative elapsed value is the wall-clock around the complete `execute_single_pair` call. Benchmark artifact generation and post-run diff-query sampling are excluded. The engine's earlier timer is preserved as `engine_total_seconds`; phase measurements do not sum to the authoritative total.
>
> **Scale-Tier Honesty Note**: Only row counts explicitly executed and recorded in `benchmarks/results/*.json` are **Tested** on this workstation. Larger tiers (e.g., 10M / 100M+ rows) are **Not Tested** unless a corresponding JSON artifact is present, and performance must not be extrapolated linearly without measuring disk spill I/O at target scale.
"""
        md_out.write_text(md_text, encoding="utf-8")
        print(f"✅ Benchmark completed in {authoritative_elapsed:.2f}s ({report['throughput']['combined_rows_per_second']:,.0f} combined rows/s, peak RSS {report['memory_and_storage']['peak_process_rss_mb']:.1f} MB)")
        print(f"   ↳ JSON: {json_out}")
        print(f"   ↳ Markdown: {md_out}")
        return report
    finally:
        stop_monitor.set()
        if not keep_files:
            shutil.rmtree(work_root)


def main() -> int:
    ap = argparse.ArgumentParser(description="ReconForge deterministic chaos benchmark.")
    ap.add_argument("--rows", type=int, default=250_000, help="rows per side (default: 250000)")
    ap.add_argument("--seed", type=int, default=42, help="deterministic RNG seed (default: 42)")
    ap.add_argument("--memory-limit", default="2GB", help="DuckDB memory_limit (default: 2GB)")
    ap.add_argument("--threads", type=int, default=0, help="DuckDB threads (0 = auto)")
    ap.add_argument("--tag", default="", help="unique safe label for report filenames (no existing report will be overwritten)")
    ap.add_argument("--keep-files", action="store_true", help="retain temporary generated CSVs and run artifacts")
    args = ap.parse_args()
    run_benchmark(
        rows=args.rows,
        seed=args.seed,
        memory_limit=args.memory_limit,
        threads=args.threads,
        keep_files=args.keep_files,
        artifact_tag=args.tag,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
