#!/usr/bin/env python3
"""ReconForge headless CLI for local reconciliation, CI/CD automation, inspection, demo generation, and retention cleanup."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from backend.app.backup import BackupValidationError, create_backup, restore_backup

from backend.recon_engine import (
    DEFAULT_BATCH_JOBS,
    DEFAULT_IGNORE_COLUMNS,
    DEFAULT_KEY_COLUMNS,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_PATH_A,
    DEFAULT_PATH_B,
    ENGINE_VERSION,
    MATCHED_SAMPLE_ROWS,
    MAX_EXCEL_SAMPLE_ROWS,
    Config,
    ConfigurationError,
    ManifestValidationError,
    generate_demo_dataset,
    inspect_file_or_shards,
    load_manifest_jobs,
    parse_col_map_flexible,
    propose_directory_pairs,
    run,
)


def _csv_list(s: Optional[str]) -> Optional[List[str]]:
    return None if s is None else [x for x in (p.strip() for p in s.split(",")) if x]


def load_job_file(path: str) -> Dict[str, Any]:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Configuration file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        if path.lower().endswith(".json"):
            data = json.load(f)
        else:
            import yaml
            data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ConfigurationError(f"Config/profile file {path!r} must contain a JSON/YAML object at top level.")
    # Support loading saved `.recon.json` profiles where comparison rules live under `rules`
    if "rules" in data and isinstance(data["rules"], dict):
        merged = dict(data["rules"])
        for k, v in data.items():
            if k != "rules":
                merged.setdefault(k, v)
        return merged
    return data


def cleanup_owned_run_dirs(output_root: str, older_than_days: float) -> Dict[str, Any]:
    """
    Safely delete ONLY ReconForge-owned run/spill folders beneath `output_root`
    older than `older_than_days` (identified by ReconForge marker artifacts or `duckdb_spill_` prefix).
    Never deletes arbitrary user directories or input source files.
    """
    abs_root = os.path.abspath(output_root)
    if not os.path.isdir(abs_root):
        return {"output_root": abs_root, "deleted_directories": [], "skipped": 0}

    cutoff = time.time() - (max(0.0, float(older_than_days)) * 86400.0)
    deleted: List[str] = []
    skipped = 0

    owned_markers = (
        "batch_summary.json",
        "Master_Batch_Summary.xlsx",
        "audit_certificate.html",
        "pair_diffs.duckdb",
        "_reconforge_run.json",
    )

    for entry in sorted(os.listdir(abs_root)):
        cand = os.path.join(abs_root, entry)
        if not os.path.isdir(cand) or os.path.islink(cand):
            continue
        is_owned = entry.startswith("duckdb_spill_") or entry.startswith("duckdb_recon_")
        if not is_owned:
            try:
                child_names = set(os.listdir(cand))
            except OSError:
                continue
            if any(m in child_names for m in owned_markers) or any(
                n.endswith(("_summary.json", "_Reconciliation_Report.xlsx", "_Reconciliation_Execution.log"))
                for n in child_names
            ):
                is_owned = True

        if not is_owned:
            skipped += 1
            continue

        mtime = os.path.getmtime(cand)
        if mtime <= cutoff:
            shutil.rmtree(cand, ignore_errors=False)
            deleted.append(cand)
        else:
            skipped += 1

    return {"output_root": abs_root, "deleted_directories": deleted, "skipped": skipped}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="ReconForge — Out-of-Core Single, Bulk Folder, Manifest & Multi-Shard Reconciliation CLI (DuckDB)."
    )
    ap.add_argument("--version", action="version", version=f"ReconForge v{ENGINE_VERSION}")
    ap.add_argument("--config", help="optional YAML, JSON, or .recon.json profile configuration file")
    ap.add_argument("--manifest", help="CSV/YAML/JSON manifest of multiple (src, tgt) file pairs")
    ap.add_argument("--src", help="source file path, source folder (for bulk), or shard glob")
    ap.add_argument("--tgt", help="target file path, target folder (for bulk), or shard glob")
    ap.add_argument("--out", help="base output directory")
    ap.add_argument("--keys", help="comma-separated key columns (default: auto-detect per file)")
    ap.add_argument("--ignore", help="comma-separated columns to ignore")
    ap.add_argument("--ignore-pattern", help="comma-separated wildcard patterns to ignore (e.g. '*_TS,LOAD_*')")
    ap.add_argument("--include-cols", help="comma-separated whitelist of columns to compare")
    ap.add_argument("--col-map", help="comma-separated SRC:TGT column renames (e.g. 'CUST_ID:CUSTOMER_ID')")
    ap.add_argument("--abs-tol", type=float, help="global absolute numeric tolerance (e.g. 0.001)")
    ap.add_argument("--rel-tol", type=float, help="global relative numeric tolerance (e.g. 1e-6)")
    ap.add_argument("--normalize-dates", action="store_true", help="normalize common date formats to YYYY-MM-DD")
    ap.add_argument("--date-order", choices=("MDY", "DMY", "ISO_ONLY"), help="ambiguous slash/dash date interpretation policy")
    ap.add_argument("--normalize-booleans", action="store_true", help="normalize Y/N, true/false, yes/no")
    ap.add_argument("--case-sensitive", action="store_true", help="preserve text case during comparison")
    ap.add_argument("--no-trim", action="store_true", help="do not trim leading/trailing whitespace")
    ap.add_argument("--dup-mode", choices=("first", "multiset", "error"), help="duplicate key policy")
    ap.add_argument("--short-row-policy", choices=("pad", "quarantine", "error"), help="delimited short-row handling policy")
    ap.add_argument("--export-diffs", help="file path (or directory in bulk mode) to export 100%% of discrepancies")
    ap.add_argument("--max-sample", type=int, help="max mismatch rows in Excel")
    ap.add_argument("--matched-sample", type=int, help="matched rows when files are identical")
    ap.add_argument("--max-mismatch-pct", type=float, help="allow up to N%% mismatches before returning exit code 2")
    ap.add_argument("--memory-limit", help="DuckDB memory cap per worker (default: '4GB')")
    ap.add_argument("--threads", type=int, help="DuckDB threads per worker (default: 0 = auto)")
    ap.add_argument("--merge-shards", action="store_true", help="union multiple shard files into 1 logical dataset")
    ap.add_argument("--parallel-jobs", type=int, help="number of file pairs to validate in parallel (default: 1)")
    ap.add_argument("--pair-prefixes", help="comma-separated filename prefixes to strip during folder pairing (e.g. 'APT_,TGT_')")
    ap.add_argument("--pii-mask", action="store_true", help="mask sample/exported non-key PII columns in reports")
    ap.add_argument("--pii-mask-cols", help="comma-separated non-key columns to mask when --pii-mask is set")
    # Utility actions
    ap.add_argument("--inspect", action="store_true", help="inspect inputs/folder pairing and emit JSON metadata without reconciling")
    ap.add_argument("--generate-demo", help="generate deterministic 8-feed migration chaos demo into the given directory and exit")
    ap.add_argument("--demo-seed", type=int, default=42, help="seed for --generate-demo (default: 42)")
    ap.add_argument("--cleanup-older-than-days", type=float, help="delete ReconForge-owned run folders under --out older than N days")
    ap.add_argument("--backup", help="create a verified .tar.gz backup of SQLite metadata, profiles, and run artifacts")
    ap.add_argument("--restore", help="restore and verify a .tar.gz backup archive into data/runs roots")
    ap.add_argument("--data-root", help="override ReconForge data root for --backup/--restore (default: RECONFORGE_DATA_ROOT or ./data)")
    ap.add_argument("--runs-root", help="override ReconForge runs root for --backup/--restore (default: RECONFORGE_RUNS_ROOT or ./runs)")
    ap.add_argument("--force", action="store_true", help="allow --restore to overwrite existing data/runs state")
    ap.add_argument("--encrypt", action="store_true", help="encrypt --backup archive via OpenSSL AES-256 + HMAC-SHA256 using --passphrase-env")
    ap.add_argument("--passphrase-env", default="RECONFORGE_BACKUP_PASSPHRASE", help="environment variable holding backup encryption/decryption passphrase")
    return ap


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    default_batch_jobs: Optional[List[Dict[str, Any]]] = None,
    default_path_a: str = DEFAULT_PATH_A,
    default_path_b: str = DEFAULT_PATH_B,
    default_output_dir: str = DEFAULT_OUTPUT_DIR,
) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)

    try:
        if a.generate_demo:
            info = generate_demo_dataset(a.generate_demo, seed=a.demo_seed)
            print(json.dumps(info, indent=2))
            return 0

        if a.cleanup_older_than_days is not None:
            out_root = a.out or default_output_dir
            report = cleanup_owned_run_dirs(out_root, a.cleanup_older_than_days)
            print(json.dumps(report, indent=2))
            return 0

        if a.backup or a.restore:
            if a.backup and a.restore:
                raise ConfigurationError("Pass either --backup or --restore, not both.")
            data_root = Path(a.data_root or os.environ.get("RECONFORGE_DATA_ROOT") or "data")
            runs_root = Path(a.runs_root or os.environ.get("RECONFORGE_RUNS_ROOT") or "runs")
            env_pass = os.environ.get(a.passphrase_env) or None
            if a.backup:
                if a.encrypt and not env_pass:
                    raise ConfigurationError(
                        f"--encrypt was set, but environment variable {a.passphrase_env!r} is empty or unset."
                    )
                report = create_backup(
                    Path(a.backup),
                    data_root=data_root,
                    runs_root=runs_root,
                    passphrase=env_pass if a.encrypt else None,
                )
            else:
                report = restore_backup(
                    Path(a.restore),
                    data_root=data_root,
                    runs_root=runs_root,
                    force=bool(a.force),
                    passphrase=env_pass,
                )
            print(json.dumps(report, indent=2))
            return 0

        raw_cfg: Dict[str, Any] = {}
        if a.config:
            raw_cfg.update(load_job_file(a.config))

        fallback_jobs = list(default_batch_jobs) if default_batch_jobs is not None else list(DEFAULT_BATCH_JOBS)

        cfg = Config(
            path_a=a.src if a.src is not None else raw_cfg.get("src", raw_cfg.get("path_a", default_path_a)),
            path_b=a.tgt if a.tgt is not None else raw_cfg.get("tgt", raw_cfg.get("path_b", default_path_b)),
            output_dir=a.out if a.out is not None else raw_cfg.get("out", raw_cfg.get("output_dir", default_output_dir)),
            key_columns=_csv_list(a.keys) if a.keys is not None else raw_cfg.get("keys", raw_cfg.get("key_columns", list(DEFAULT_KEY_COLUMNS))),
            ignore_columns=_csv_list(a.ignore) if a.ignore is not None else raw_cfg.get("ignore", raw_cfg.get("ignore_columns", list(DEFAULT_IGNORE_COLUMNS))),
            ignore_patterns=_csv_list(a.ignore_pattern) if a.ignore_pattern is not None else raw_cfg.get("ignore_patterns", []),
            include_columns=_csv_list(a.include_cols) if a.include_cols is not None else raw_cfg.get("include_columns", []),
            col_map=parse_col_map_flexible(a.col_map) if a.col_map is not None else raw_cfg.get("col_map", {}),
            max_sample_rows=a.max_sample if a.max_sample is not None else int(raw_cfg.get("max_sample", raw_cfg.get("max_sample_rows", MAX_EXCEL_SAMPLE_ROWS))),
            matched_sample_rows=a.matched_sample if a.matched_sample is not None else int(raw_cfg.get("matched_sample", raw_cfg.get("matched_sample_rows", MATCHED_SAMPLE_ROWS))),
            abs_tol=a.abs_tol if a.abs_tol is not None else float(raw_cfg.get("abs_tol", 0.0)),
            rel_tol=a.rel_tol if a.rel_tol is not None else float(raw_cfg.get("rel_tol", 0.0)),
            col_tolerances=raw_cfg.get("col_tolerances", {}),
            normalize_dates=bool(a.normalize_dates or raw_cfg.get("normalize_dates", False)),
            date_order=a.date_order or str(raw_cfg.get("date_order", "MDY")),
            normalize_booleans=bool(a.normalize_booleans or raw_cfg.get("normalize_booleans", False)),
            case_sensitive=bool(a.case_sensitive or raw_cfg.get("case_sensitive", False)),
            no_trim=bool(a.no_trim or raw_cfg.get("no_trim", False)),
            dup_mode=a.dup_mode or str(raw_cfg.get("dup_mode", "first")),
            short_row_policy=a.short_row_policy or str(raw_cfg.get("short_row_policy", "pad")),
            export_diffs=a.export_diffs or raw_cfg.get("export_diffs"),
            max_mismatch_pct=a.max_mismatch_pct if a.max_mismatch_pct is not None else float(raw_cfg.get("max_mismatch_pct", 0.0)),
            memory_limit=a.memory_limit or str(raw_cfg.get("memory_limit", "4GB")),
            threads=a.threads if a.threads is not None else int(raw_cfg.get("threads", 0)),
            merge_shards=bool(a.merge_shards or raw_cfg.get("merge_shards", False)),
            parallel_jobs=a.parallel_jobs if a.parallel_jobs is not None else int(raw_cfg.get("parallel_jobs", 1)),
            pair_prefixes=_csv_list(a.pair_prefixes) if a.pair_prefixes is not None else raw_cfg.get("pair_prefixes", []),
            manifest_path=a.manifest or raw_cfg.get("manifest", raw_cfg.get("manifest_path")),
            batch_jobs=raw_cfg.get("jobs", raw_cfg.get("batch_jobs", fallback_jobs)),
            pii_mask_enabled=bool(a.pii_mask or raw_cfg.get("pii_mask_enabled", False)),
            pii_mask_columns=_csv_list(a.pii_mask_cols) if a.pii_mask_cols is not None else raw_cfg.get("pii_mask_columns", []),
        )

        if a.inspect:
            if cfg.manifest_path:
                jobs = load_manifest_jobs(cfg.manifest_path, cfg)
                print(json.dumps({"mode": "manifest", "job_count": len(jobs), "jobs": [j.to_snapshot_dict() for j in jobs]}, indent=2))
                return 0
            if os.path.isdir(cfg.path_a) and os.path.isdir(cfg.path_b) and not cfg.merge_shards:
                props, us, ut = propose_directory_pairs(cfg.path_a, cfg.path_b, cfg.pair_prefixes)
                print(json.dumps({
                    "mode": "folder_batch",
                    "proposals": [p.to_dict() for p in props],
                    "unpaired_source": us,
                    "unpaired_target": ut,
                }, indent=2))
                return 0
            insp_a = inspect_file_or_shards(cfg.path_a, merge_shards=cfg.merge_shards)
            insp_b = inspect_file_or_shards(cfg.path_b, merge_shards=cfg.merge_shards)
            print(json.dumps({"mode": "single_or_shards", "source": insp_a.to_dict(), "target": insp_b.to_dict()}, indent=2))
            return 0

        return run(cfg)
    except (ConfigurationError, ManifestValidationError, BackupValidationError, FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"❌ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"❌ Runtime Error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
