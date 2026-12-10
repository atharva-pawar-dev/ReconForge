#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_comp_optimized.py - Out-of-Core Single, Bulk & Multi-Shard Reconciliation Engine (DuckDB Core)

Capabilities
------------
* Single-Pair Mode:   --src fileA.psv --tgt fileB.psv
* Bulk Folder Mode:   --src C:\\Source_Dir --tgt C:\\Target_Dir (smart filename pairing across 8+ feeds)
* Bulk Manifest Mode: --manifest pairs.csv  OR  --config batch_job.yaml  OR  DEFAULT_BATCH_JOBS
* Merged Shard Mode:  --src "C:\\Src\\part_*.psv" --tgt "C:\\Tgt\\part_*.psv" --merge-shards
* Parallel Batching:  --parallel-jobs N (multi-process execution with isolated fault handling)
* Outputs:
    - Per-feed 5-tab Excel workbook + summary.json + execution log + optional full diff export
    - Master_Batch_Summary.xlsx (Batch Overview, Pair Scorecard with clickable report links, Unpaired Files)
    - batch_summary.json & CI/CD exit codes (0 = pass, 2 = discrepancies/unpaired, 1 = runtime error)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import fnmatch
import glob
import itertools
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import duckdb
except ImportError as exc:
    raise ImportError(
        "DuckDB is required for this engine. Install it with: pip install duckdb openpyxl"
    ) from exc

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

# ==========================================================================
# 0. CONFIG (supports Single File, Folder-to-Folder Bulk, or Explicit Job List)
# ==========================================================================
# Workstation-specific input paths from this archived snapshot were redacted.
# Point these to TWO FILES or TWO FOLDERS before using the legacy script.
DEFAULT_PATH_A = ""
DEFAULT_PATH_B = ""
DEFAULT_OUTPUT_DIR = "File_code_optimized_results"

# Optional: Define explicit pairs here to run 8+ pairs directly via VS Code's Run (▷) button.
# Leave empty [] to use DEFAULT_PATH_A and DEFAULT_PATH_B above.
# Example item: {"name": "Orders", "src": r"C:\Src\ord.psv", "tgt": r"C:\Tgt\APT_ord.psv", "keys": ["ORDER_ID"]}
DEFAULT_BATCH_JOBS: List[Dict[str, Any]] = []

DEFAULT_KEY_COLUMNS: List[str] = []
DEFAULT_IGNORE_COLUMNS: List[str] = []

MAX_EXCEL_SAMPLE_ROWS = 100
MATCHED_SAMPLE_ROWS = 20

PK_CANDIDATE_POOL = 24
PK_MAX_COMBO = 6
COL_COMPARE_BATCH = 25

STATUS_ORDER = (
    "VALUE_MISMATCH",
    "ONLY_IN_SRC",
    "ONLY_IN_TGT",
    "DUPLICATE_IN_SOURCE_A",
    "DUPLICATE_IN_TARGET_B",
)

SUPPORTED_DATA_EXTS = {
    ".psv", ".csv", ".tsv", ".txt", ".dat", ".file",
    ".parquet", ".pq", ".jsonl", ".ndjson", ".json", ".xlsx", ".xls",
}
COMPRESSION_EXTS = (".gz", ".zst", ".zstd")
DEFAULT_KNOWN_PREFIXES = (
    "apt_", "src_", "tgt_", "source_", "target_", "raw_", "stg_", "stage_", "ods_", "dw_",
)


@dataclass
class Config:
    path_a: str = DEFAULT_PATH_A
    path_b: str = DEFAULT_PATH_B
    output_dir: str = DEFAULT_OUTPUT_DIR
    feed_name: Optional[str] = None
    key_columns: List[str] = field(default_factory=lambda: list(DEFAULT_KEY_COLUMNS))
    ignore_columns: List[str] = field(default_factory=lambda: list(DEFAULT_IGNORE_COLUMNS))
    ignore_patterns: List[str] = field(default_factory=list)
    include_columns: List[str] = field(default_factory=list)
    col_map: Dict[str, str] = field(default_factory=dict)
    max_sample_rows: int = MAX_EXCEL_SAMPLE_ROWS
    matched_sample_rows: int = MATCHED_SAMPLE_ROWS
    abs_tol: float = 0.0
    rel_tol: float = 0.0
    col_tolerances: Dict[str, Dict[str, float]] = field(default_factory=dict)
    normalize_dates: bool = False
    normalize_booleans: bool = False
    case_sensitive: bool = False
    no_trim: bool = False
    dup_mode: str = "first"          # "first" | "multiset" | "error"
    export_diffs: Optional[str] = None
    max_mismatch_pct: float = 0.0
    memory_limit: str = "4GB"
    threads: int = 0
    # Bulk & shard options
    merge_shards: bool = False
    parallel_jobs: int = 1
    pair_prefixes: List[str] = field(default_factory=list)
    manifest_path: Optional[str] = None
    batch_jobs: List[Dict[str, Any]] = field(default_factory=lambda: list(DEFAULT_BATCH_JOBS))

    def __post_init__(self) -> None:
        self.key_columns = [str(k).strip().upper() for k in self.key_columns if str(k).strip()]
        self.ignore_columns = [str(i).strip().upper() for i in self.ignore_columns if str(i).strip()]
        self.ignore_patterns = [str(p).strip().upper() for p in self.ignore_patterns if str(p).strip()]
        self.include_columns = [str(c).strip().upper() for c in self.include_columns if str(c).strip()]
        self.pair_prefixes = [str(p).strip().lower() for p in self.pair_prefixes if str(p).strip()]
        self.col_map = {
            str(k).strip().upper(): str(v).strip().upper()
            for k, v in self.col_map.items()
            if str(k).strip() and str(v).strip()
        }
        self.col_tolerances = {
            str(k).strip().upper(): v for k, v in self.col_tolerances.items() if str(k).strip()
        }
        if self.dup_mode not in ("first", "multiset", "error"):
            raise ValueError(f"Invalid dup_mode={self.dup_mode!r}; expected 'first', 'multiset', or 'error'.")


@dataclass
class PairRunResult:
    index: int
    feed_name: str
    status: str                      # "PASS" | "FAIL" | "ERROR"
    exit_code: int
    source_file: str
    target_file: str
    keys: List[str] = field(default_factory=list)
    source_rows: int = 0
    target_rows: int = 0
    unique_keys_evaluated: int = 0
    matched: int = 0
    value_mismatch: int = 0
    only_in_src: int = 0
    only_in_tgt: int = 0
    duplicates_src: int = 0
    duplicates_tgt: int = 0
    total_discrepancies: int = 0
    key_match_rate_pct: float = 0.0
    overall_match_rate_pct: float = 0.0
    schema_drift_count: int = 0
    top_mismatched_cols: str = ""
    elapsed_seconds: float = 0.0
    excel_report: str = ""
    summary_json: str = ""
    log_path: str = ""
    error_message: str = ""


# ==========================================================================
# 1. SQL ESCAPING, LOGGING & FILESYSTEM HELPERS
# ==========================================================================
def qident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def qlit(val: str) -> str:
    return "'" + str(val).replace("'", "''") + "'"


class _Tee:
    """Mirror stdout into a persistent log file (or silence console in parallel worker mode)."""

    def __init__(self, stream, log_path: str, quiet_console: bool = False):
        self._stream = stream
        self._log = open(log_path, "w", encoding="utf-8")
        self._quiet = quiet_console

    def write(self, msg: str) -> int:
        if not self._quiet:
            self._stream.write(msg)
        self._log.write(msg)
        self.flush()
        return len(msg)

    def flush(self) -> None:
        if not self._quiet:
            self._stream.flush()
        self._log.flush()

    def close(self) -> None:
        self._log.close()

    def __getattr__(self, name):
        return getattr(self._stream, name)


@contextmanager
def tee_stdout(log_path: str, quiet_console: bool = False):
    original = sys.stdout
    try:
        original.reconfigure(errors="replace")
    except Exception:
        pass
    tee = _Tee(original, log_path, quiet_console=quiet_console)
    sys.stdout = tee
    try:
        yield
    finally:
        sys.stdout = original
        tee.close()


@contextmanager
def phase(label: str):
    t0 = time.perf_counter()
    yield
    print(f"   ⏱  {label}: {time.perf_counter() - t0:.2f}s", flush=True)


def get_next_version_dir(base_dir: str, folder_base: str) -> Tuple[str, str]:
    os.makedirs(base_dir, exist_ok=True)
    initial_dir = os.path.join(base_dir, folder_base)
    if not os.path.exists(initial_dir):
        return folder_base, initial_dir

    prefix = f"{folder_base}_v"
    existing: List[Tuple[int, int]] = []
    for item in os.listdir(base_dir):
        if os.path.isdir(os.path.join(base_dir, item)) and item.lower().startswith(prefix.lower()):
            m = re.match(r"^(\d+)(?:\.(\d+))?$", item[len(prefix):])
            if m:
                existing.append((int(m.group(1)), int(m.group(2)) if m.group(2) else 0))

    if not existing:
        version = "1.0"
    else:
        major, minor = max(existing)
        version = f"{major}.{minor + 1}"
    name = f"{folder_base}_v{version}"
    return name, os.path.join(base_dir, name)


def _strip_compression_ext(path: str) -> str:
    low = path.lower()
    for ext in COMPRESSION_EXTS:
        if low.endswith(ext):
            return path[:-len(ext)]
    return path


def _is_candidate_data_file(path: str) -> bool:
    if not os.path.isfile(path):
        return False
    name = os.path.basename(path)
    if name.startswith(("~$", ".")):
        return False
    low = name.lower()
    if low.endswith((".log", ".tmp", ".bak", ".ds_store", "thumbs.db")):
        return False
    inner = _strip_compression_ext(name)
    ext = os.path.splitext(inner)[1].lower()
    # Accept known extensions or extensionless/custom delimited files
    return (ext in SUPPORTED_DATA_EXTS) or (ext != "" and ext not in (".py", ".pyc", ".yaml", ".yml", ".md", ".bat", ".ps1"))


def resolve_input_path(file_path: str, base_dir: Optional[str] = None) -> str:
    candidates = [file_path]
    if base_dir and not os.path.isabs(file_path):
        candidates.insert(0, os.path.join(base_dir, file_path))

    for cand in candidates:
        if os.path.exists(cand):
            return cand
        if cand.endswith(".file") and os.path.exists(cand[:-5] + ".csv"):
            return cand[:-5] + ".csv"
        stem = os.path.splitext(cand)[0]
        if os.path.exists(stem):
            return stem
        dir_name, file_name = os.path.split(cand)
        dir_name = dir_name or "."
        base_name = os.path.splitext(file_name)[0]
        if os.path.isdir(dir_name) and base_name:
            hits = sorted(
                f for f in os.listdir(dir_name)
                if f.startswith(base_name) and os.path.isfile(os.path.join(dir_name, f))
            )
            if hits:
                return os.path.join(dir_name, hits[0])
    raise FileNotFoundError(f"File not found: {file_path}")


def expand_shard_inputs(spec: str) -> List[str]:
    """Expand a directory, wildcard glob, or comma/semicolon file list into sorted file paths."""
    if os.path.isdir(spec):
        files = sorted(
            os.path.join(spec, f) for f in os.listdir(spec)
            if _is_candidate_data_file(os.path.join(spec, f))
        )
        if not files:
            raise FileNotFoundError(f"No data files found inside directory: {spec}")
        return files
    if any(ch in spec for ch in ("*", "?")):
        hits = sorted(p for p in glob.glob(spec) if _is_candidate_data_file(p))
        if not hits:
            raise FileNotFoundError(f"No files matched pattern: {spec}")
        return hits
    return [resolve_input_path(spec)]


def detect_encoding(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read(262_144)
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le"
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be"
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


# ==========================================================================
# 2. SMART BULK FOLDER PAIRING & MANIFEST PARSING
# ==========================================================================
_TRAILING_TS_RES = (
    re.compile(r"[._-]\d{12,17}$"),                       # .20261009140110 or _20261009140125
    re.compile(r"[._-]\d{8}[._-]\d{6}$"),                 # _20261009_140110
    re.compile(r"[._-]\d{4}-\d{2}-\d{2}([tT_-]\d{6})?$"), # _2026-10-09
)


def _extract_file_stems(filename: str, extra_prefixes: Sequence[str]) -> Tuple[str, str, str, str]:
    """Return (exact_lower, base_stem, ts_stripped_stem, affix_and_ts_stripped_stem)."""
    exact = filename.lower()
    no_comp = _strip_compression_ext(filename)
    ext = os.path.splitext(no_comp)[1].lower()
    base_stem = (no_comp[:-len(ext)] if ext in SUPPORTED_DATA_EXTS or ext else no_comp).lower()

    ts_stem = base_stem
    for rx in _TRAILING_TS_RES:
        ts_stem = rx.sub("", ts_stem)

    prefixes = list(extra_prefixes) + list(DEFAULT_KNOWN_PREFIXES)
     normalized_prefixes = [p if p.endswith("_") else f"{p}_" for p in prefixes]
    affix_stem = ts_stem
    for pfx in normalized_prefixes:
        if affix_stem.startswith(pfx) and len(affix_stem) > len(pfx):
            affix_stem = affix_stem[len(pfx):]
            break
    for sfx in ("_src", "_tgt", "_source", "_target"):
        if affix_stem.endswith(sfx) and len(affix_stem) > len(sfx):
            affix_stem = affix_stem[:-len(sfx)]
            break
    return exact, base_stem, ts_stem, affix_stem


def pair_directory_files(
    src_dir: str,
    tgt_dir: str,
    extra_prefixes: Sequence[str] = (),
) -> Tuple[List[Tuple[str, str, str]], List[str], List[str]]:
    """
    Smart 4-pass 1-to-1 file matcher across Source and Target directories.
    Returns:
      - matched_pairs: List of (feed_name, src_full_path, tgt_full_path)
      - unpaired_src:  List of unmatched source file paths
      - unpaired_tgt:  List of unmatched target file paths
    """
    src_files = sorted(
        f for f in os.listdir(src_dir) if _is_candidate_data_file(os.path.join(src_dir, f))
    )
    tgt_files = sorted(
        f for f in os.listdir(tgt_dir) if _is_candidate_data_file(os.path.join(tgt_dir, f))
    )

    src_meta = {f: _extract_file_stems(f, extra_prefixes) for f in src_files}
    tgt_meta = {f: _extract_file_stems(f, extra_prefixes) for f in tgt_files}

    unpaired_s = set(src_files)
    unpaired_t = set(tgt_files)
    pairs: List[Tuple[str, str, str]] = []

    def _match_by_slot(slot_idx: int) -> None:
        s_buckets: Dict[str, List[str]] = {}
        t_buckets: Dict[str, List[str]] = {}
        for f in sorted(unpaired_s):
            s_buckets.setdefault(src_meta[f][slot_idx], []).append(f)
        for f in sorted(unpaired_t):
            t_buckets.setdefault(tgt_meta[f][slot_idx], []).append(f)

        for key, s_list in s_buckets.items():
            t_list = t_buckets.get(key, [])
            # Only pair automatically when unambiguous 1-to-1
            if len(s_list) == 1 and len(t_list) == 1:
                sf, tf = s_list[0], t_list[0]
                feed = src_meta[sf][3] or src_meta[sf][2] or os.path.splitext(sf)[0]
                pairs.append((feed, os.path.join(src_dir, sf), os.path.join(tgt_dir, tf)))
                unpaired_s.remove(sf)
                unpaired_t.remove(tf)

    # Pass 1: Exact filename | Pass 2: Base stem | Pass 3: Timestamp-stripped | Pass 4: Prefix+Timestamp-stripped
    for slot in (0, 1, 2, 3):
        _match_by_slot(slot)

    # Pass 5: Unambiguous arbitrary prefix/suffix boundary match (e.g. "feed_a" vs "customprefix_feed_a")
    for sf in sorted(list(unpaired_s)):
        s_ts = src_meta[sf][2]
        candidates = [
            tf for tf in sorted(unpaired_t)
            if tgt_meta[tf][2].endswith("_" + s_ts) or s_ts.endswith("_" + tgt_meta[tf][2])
        ]
        if len(candidates) == 1:
            tf = candidates[0]
            # Verify reverse uniqueness so 2 sources don't claim the same target
            rev = [
                other_s for other_s in unpaired_s
                if tgt_meta[tf][2].endswith("_" + src_meta[other_s][2])
                or src_meta[other_s][2].endswith("_" + tgt_meta[tf][2])
            ]
            if len(rev) == 1:
                feed = s_ts if len(s_ts) <= len(tgt_meta[tf][2]) else tgt_meta[tf][2]
                pairs.append((feed, os.path.join(src_dir, sf), os.path.join(tgt_dir, tf)))
                unpaired_s.remove(sf)
                unpaired_t.remove(tf)

    pairs.sort(key=lambda x: x[0].lower())
    return (
        pairs,
        [os.path.join(src_dir, f) for f in sorted(unpaired_s)],
        [os.path.join(tgt_dir, f) for f in sorted(unpaired_t)],
    )


def _split_multi_token(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    s = str(val).strip()
    if not s:
        return []
    return [p.strip() for p in re.split(r"[|,;]", s) if p.strip()]


def _parse_col_map_flexible(val: Any) -> Dict[str, str]:
    if not val:
        return {}
    if isinstance(val, dict):
        return {str(k).strip().upper(): str(v).strip().upper() for k, v in val.items()}
    out: Dict[str, str] = {}
    for pair in _split_multi_token(val):
        if ":" not in pair:
            raise ValueError(f"Invalid col_map entry {pair!r}; expected SRC_COL:TGT_COL")
        s_c, t_c = pair.split(":", 1)
        out[s_c.strip().upper()] = t_c.strip().upper()
    return out


def load_manifest_jobs(manifest_path: str, base_cfg: Config) -> List[Config]:
    """Load batch file pairs and optional per-pair overrides from a CSV, JSON, or YAML manifest."""
    manifest_abs = os.path.abspath(manifest_path)
    manifest_dir = os.path.dirname(manifest_abs)
    low = manifest_abs.lower()

    raw_items: List[Dict[str, Any]] = []
    if low.endswith(".csv"):
        with open(manifest_abs, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                norm_row = {str(k).strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
                if not any(norm_row.values()):
                    continue
                raw_items.append(norm_row)
    elif low.endswith(".json"):
        with open(manifest_abs, "r", encoding="utf-8") as f:
            data = json.load(f)
            raw_items = data["jobs"] if isinstance(data, dict) and "jobs" in data else list(data)
    else:
        try:
            import yaml
            with open(manifest_abs, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
                raw_items = data["jobs"] if isinstance(data, dict) and "jobs" in data else list(data)
        except ImportError as exc:
            raise ImportError("YAML manifests require PyYAML: pip install pyyaml") from exc

    jobs: List[Config] = []
    for idx, item in enumerate(raw_items, 1):
        norm = {str(k).strip().lower(): v for k, v in item.items()}
        src_val = norm.get("src") or norm.get("source") or norm.get("path_a")
        tgt_val = norm.get("tgt") or norm.get("target") or norm.get("path_b")
        if not src_val or not tgt_val:
            raise ValueError(f"Manifest row #{idx} is missing 'src' or 'tgt': {item}")

        src_resolved = resolve_input_path(str(src_val), base_dir=manifest_dir)
        tgt_resolved = resolve_input_path(str(tgt_val), base_dir=manifest_dir)
        feed_name = str(norm.get("name") or norm.get("feed") or os.path.splitext(os.path.basename(src_resolved))[0])

        keys = _split_multi_token(norm["keys"]) if norm.get("keys") not in (None, "", []) else list(base_cfg.key_columns)
        ignore = _split_multi_token(norm["ignore"]) if norm.get("ignore") not in (None, "", []) else list(base_cfg.ignore_columns)
        cmap = _parse_col_map_flexible(norm["col_map"]) if norm.get("col_map") else dict(base_cfg.col_map)
        abs_t = float(norm["abs_tol"]) if norm.get("abs_tol") not in (None, "") else base_cfg.abs_tol
        rel_t = float(norm["rel_tol"]) if norm.get("rel_tol") not in (None, "") else base_cfg.rel_tol
        d_mode = str(norm["dup_mode"]).strip().lower() if norm.get("dup_mode") not in (None, "") else base_cfg.dup_mode

        jobs.append(replace(
            base_cfg,
            path_a=src_resolved,
            path_b=tgt_resolved,
            feed_name=feed_name,
            key_columns=keys,
            ignore_columns=ignore,
            col_map=cmap,
            abs_tol=abs_t,
            rel_tol=rel_t,
            dup_mode=d_mode,
        ))
    return jobs


def build_configs_from_dict_list(items: Sequence[Dict[str, Any]], base_cfg: Config, base_dir: Optional[str] = None) -> List[Config]:
    jobs: List[Config] = []
    for idx, item in enumerate(items, 1):
        norm = {str(k).strip().lower(): v for k, v in item.items()}
        src_val = norm.get("src") or norm.get("source") or norm.get("path_a")
        tgt_val = norm.get("tgt") or norm.get("target") or norm.get("path_b")
        if not src_val or not tgt_val:
            raise ValueError(f"Batch job #{idx} is missing 'src' or 'tgt': {item}")

        src_resolved = resolve_input_path(str(src_val), base_dir=base_dir)
        tgt_resolved = resolve_input_path(str(tgt_val), base_dir=base_dir)
        feed_name = str(norm.get("name") or norm.get("feed") or os.path.splitext(os.path.basename(src_resolved))[0])

        jobs.append(replace(
            base_cfg,
            path_a=src_resolved,
            path_b=tgt_resolved,
            feed_name=feed_name,
            key_columns=_split_multi_token(norm["keys"]) if norm.get("keys") not in (None, "", []) else list(base_cfg.key_columns),
            ignore_columns=_split_multi_token(norm["ignore"]) if norm.get("ignore") not in (None, "", []) else list(base_cfg.ignore_columns),
            col_map=_parse_col_map_flexible(norm["col_map"]) if norm.get("col_map") else dict(base_cfg.col_map),
            abs_tol=float(norm["abs_tol"]) if norm.get("abs_tol") not in (None, "") else base_cfg.abs_tol,
            rel_tol=float(norm["rel_tol"]) if norm.get("rel_tol") not in (None, "") else base_cfg.rel_tol,
            dup_mode=str(norm["dup_mode"]).strip().lower() if norm.get("dup_mode") not in (None, "") else base_cfg.dup_mode,
            export_diffs=norm.get("export_diffs") or base_cfg.export_diffs,
        ))
    return jobs


# ==========================================================================
# 3. MULTI-FORMAT & MULTI-SHARD INGESTION + DATA-DRIVEN CSV REPAIR
# ==========================================================================
_DATE_RES = (
    re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"),
    re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{4}"),
)
_TEXT_HINT_KW = ("desc", "name", "note", "comment", "addr", "text", "ds", "na", "tx", "str", "msg")


def _clean_token(p: str) -> str:
    p = p.strip()
    if p and (p[0] in "\"'" or p[-1] in "\"'"):
        p = p.strip('"').strip("'").strip()
    return p


def infer_col_type(vals: Sequence[str]) -> str:
    non_nulls = [v.strip() for v in vals if v and v.strip().lower() not in ("null", "none", "nan", "")]
    if not non_nulls:
        return "STR"
    try:
        if all(float(v).is_integer() for v in non_nulls):
            return "INT"
    except ValueError:
        pass
    try:
        for v in non_nulls:
            float(v)
        return "FLOAT"
    except ValueError:
        pass
    if all(_DATE_RES[0].match(v) or _DATE_RES[1].match(v) for v in non_nulls):
        return "DATE"
    return "STR"


def check_has_header(first_row: Sequence[str]) -> bool:
    non_empty = [p for p in first_row if p]
    if not non_empty:
        return False
    for p in non_empty:
        try:
            float(p)
            return False
        except ValueError:
            pass
        if _DATE_RES[0].match(p) or _DATE_RES[1].match(p):
            return False
    return True


def _dedup_headers(raw_headers: Sequence[str]) -> List[str]:
    seen: Dict[str, int] = {}
    headers: List[str] = []
    for idx, h in enumerate(raw_headers):
        clean_h = _clean_token(h).upper() or f"COL_{idx + 1}"
        k = seen.get(clean_h, 0)
        headers.append(f"{clean_h}_{k}" if k else clean_h)
        seen[clean_h] = k + 1
    return headers


def _build_learned_row_scorer(clean_rows: Sequence[Sequence[str]], n_cols: int):
    col_profiles: List[Dict[str, Any]] = []
    for c in range(n_cols):
        vals = [
            r[c].strip() for r in clean_rows
            if c < len(r) and r[c].strip().lower() not in ("", "null", "none", "nan")
        ]
        if not vals:
            col_profiles.append({"kind": "EMPTY"})
            continue
        n = len(vals)
        num_hits = 0
        date_hits = 0
        bool_hits = 0
        prefixes: Dict[str, int] = {}
        distinct_lower = set()
        for v in vals[:500]:
            vl = v.lower()
            distinct_lower.add(vl)
            if vl in ("0", "1", "true", "false", "y", "n", "yes", "no"):
                bool_hits += 1
            try:
                float(v)
                num_hits += 1
            except ValueError:
                pass
            if _DATE_RES[0].match(v) or _DATE_RES[1].match(v):
                date_hits += 1
            if "_" in v:
                pfx = v.split("_", 1)[0].upper()
                prefixes[pfx] = prefixes.get(pfx, 0) + 1

        sample_n = min(n, 500)
        if num_hits / sample_n >= 0.90:
            col_profiles.append({"kind": "NUM"})
        elif date_hits / sample_n >= 0.90:
            col_profiles.append({"kind": "DATE"})
        elif bool_hits / sample_n >= 0.90:
            col_profiles.append({"kind": "BOOL"})
        elif len(distinct_lower) <= 12 and sample_n >= 20:
            col_profiles.append({"kind": "ENUM", "values": distinct_lower})
        elif prefixes and max(prefixes.values()) / sample_n >= 0.80 and len(prefixes) <= 6:
            col_profiles.append({"kind": "PREFIX", "prefixes": tuple(f"{p}_" for p in prefixes)})
        else:
            col_profiles.append({"kind": "TEXT"})

    def score_row(row: Sequence[str]) -> int:
        s = 0
        for c, prof in enumerate(col_profiles):
            kind = prof["kind"]
            if kind == "EMPTY":
                continue
            v = row[c].strip()
            vl = v.lower()
            if vl in ("", "null", "none", "nan"):
                continue
            if kind == "NUM":
                try:
                    float(v)
                    s += 10
                except ValueError:
                    s -= 25
            elif kind == "DATE":
                s += 15 if (_DATE_RES[0].match(v) or _DATE_RES[1].match(v)) else -20
            elif kind == "BOOL":
                s += 15 if vl in ("0", "1", "true", "false", "y", "n", "yes", "no") else -15
            elif kind == "ENUM":
                s += 18 if vl in prof["values"] else -18
            elif kind == "PREFIX":
                s += 22 if v.upper().startswith(prof["prefixes"]) else -25
        return s

    return score_row, col_profiles


def _reconstruct_wide_row(
    parts: List[str],
    expected: int,
    cand_idx: Sequence[int],
    delim: str,
    score_fn,
) -> List[str]:
    p_len = len(parts)
    best: Optional[List[str]] = None
    best_score = -10**9
    for ci in cand_idx:
        back_len = expected - 1 - ci
        if back_len >= 0 and ci <= p_len - back_len:
            front = parts[:ci]
            back = parts[p_len - back_len:] if back_len > 0 else []
            merged = delim.join(parts[ci: p_len - back_len])
            row = front + [merged] + back
            sc = score_fn(row)
            if sc > best_score:
                best, best_score = row, sc
    return best if best is not None else parts[:expected]


def _repair_delimited_to_temp_csv(
    path: str,
    encoding: str,
    delim: str,
    has_header: bool,
    headers: List[str],
    user_keys: Sequence[str],
    temp_dir: str,
    tag: str,
) -> Tuple[str, int]:
    expected = len(headers)
    clean_sample: List[List[str]] = []
    with open(path, "r", encoding=encoding, errors="replace") as f:
        skipped_hdr = False
        for raw in f:
            line = raw.rstrip("\r\n")
            if not line.strip():
                continue
            if has_header and not skipped_hdr:
                skipped_hdr = True
                continue
            parts = [_clean_token(p) for p in line.split(delim)]
            if len(parts) == expected:
                clean_sample.append(parts)
                if len(clean_sample) >= 500:
                    break

    score_fn, col_profiles = _build_learned_row_scorer(clean_sample, expected)
    key_set = set(user_keys)
    text_cand = [
        i for i, h in enumerate(headers)
        if h not in key_set and (
            col_profiles[i]["kind"] == "TEXT" or any(k in h.lower() for k in _TEXT_HINT_KW)
        )
    ]
    if not text_cand:
        text_cand = [i for i, h in enumerate(headers) if h not in key_set] or list(range(expected))

    repaired_path = os.path.join(temp_dir, f"{tag}_repaired.csv")
    wide_count = 0
    short_count = 0
    row_count = 0

    with open(path, "r", encoding=encoding, errors="replace") as fin, \
         open(repaired_path, "w", encoding="utf-8", newline="") as fout:
        writer = csv.writer(fout, quoting=csv.QUOTE_MINIMAL)
        writer.writerow(headers)
        skipped_hdr = False
        for raw in fin:
            line = raw.rstrip("\r\n")
            if not line.strip():
                continue
            if has_header and not skipped_hdr:
                skipped_hdr = True
                continue
            parts = [_clean_token(p) for p in line.split(delim)]
            if len(parts) > expected:
                parts = _reconstruct_wide_row(parts, expected, text_cand, delim, score_fn)
                wide_count += 1
            elif len(parts) < expected:
                parts = parts + [""] * (expected - len(parts))
                short_count += 1
            writer.writerow(parts)
            row_count += 1

    if wide_count:
        print(f"   ⚠️ Repaired {wide_count:,} wide/unquoted-delimiter rows into {expected} columns.", flush=True)
    if short_count:
        print(f"   ⚠️ Padded {short_count:,} short/ragged rows to {expected} columns.", flush=True)
    return repaired_path, row_count


def _ingest_single_file_raw(
    con: duckdb.DuckDBPyConnection,
    path: str,
    raw_tbl: str,
    user_keys: Sequence[str],
    temp_dir: str,
) -> None:
    print(f"Loading: {path}", flush=True)
    inner_path = _strip_compression_ext(path)
    ext = os.path.splitext(inner_path)[1].lower()

    if ext in (".parquet", ".pq"):
        con.execute(f"CREATE TABLE {qident(raw_tbl)} AS SELECT * FROM read_parquet({qlit(path)})")
    elif ext in (".jsonl", ".ndjson", ".json"):
        con.execute(
            f"CREATE TABLE {qident(raw_tbl)} AS "
            f"SELECT * FROM read_json_auto({qlit(path)}, all_varchar=true)"
        )
    elif ext in (".xlsx", ".xls"):
        try:
            import pandas as pd
            df = pd.read_excel(path, dtype=str, keep_default_na=False)
            con.register("_tmp_excel_df", df)
            con.execute(f"CREATE TABLE {qident(raw_tbl)} AS SELECT * FROM _tmp_excel_df")
            con.unregister("_tmp_excel_df")
        except ImportError as exc:
            raise ImportError("Reading Excel inputs requires pandas: pip install pandas") from exc
    else:
        is_compressed = path != inner_path
        encoding = "utf-8" if is_compressed else detect_encoding(path)

        if is_compressed:
            probe_rows = con.execute(
                f"SELECT * FROM read_csv({qlit(path)}, auto_detect=true, all_varchar=true, header=false) LIMIT 50"
            ).fetchall()
            if not probe_rows:
                raise ValueError(f"File is empty: {path}")
            first_row = [str(x or "") for x in probe_rows[0]]
            has_hdr = check_has_header(first_row)
            if has_hdr:
                headers = _dedup_headers(first_row)
            else:
                headers = [
                    f"COL_{c + 1}_{infer_col_type([str(r[c] or '') for r in probe_rows if c < len(r)])}"
                    for c in range(len(first_row))
                ]
            cols_sql = "{" + ", ".join(f"{qlit(h)}: 'VARCHAR'" for h in headers) + "}"
            con.execute(
                f"CREATE TABLE {qident(raw_tbl)} AS "
                f"SELECT * FROM read_csv({qlit(path)}, auto_detect=true, header={str(has_hdr).lower()}, "
                f"columns={cols_sql}, ignore_errors=false)"
            )
        else:
            head_lines: List[str] = []
            with open(path, "r", encoding=encoding, errors="replace") as f:
                for raw in f:
                    ln = raw.rstrip("\r\n")
                    if ln.strip():
                        head_lines.append(ln)
                        if len(head_lines) >= 100:
                            break
            if not head_lines:
                raise ValueError(f"File is empty: {path}")

            header_line = head_lines[0]
            counts = {d: header_line.count(d) for d in ("|", "\t", ",", ";")}
            delim = max(counts, key=counts.get)
            if counts[delim] == 0:
                delim = ","
            print(f" Detected delimiter: {delim!r} (encoding: {encoding})", flush=True)

            parsed_head = list(csv.reader(head_lines, delimiter=delim))
            has_hdr = check_has_header(parsed_head[0])
            if has_hdr:
                headers = _dedup_headers(parsed_head[0])
            else:
                print(" ℹ️ No column headers found. Generating temporary type-based column names...", flush=True)
                n_cols = max(len(r) for r in parsed_head)
                headers = [
                    f"COL_{c + 1}_{infer_col_type([r[c] for r in parsed_head if c < len(r)])}"
                    for c in range(n_cols)
                ]

            cols_sql = "{" + ", ".join(f"{qlit(h)}: 'VARCHAR'" for h in headers) + "}"
            try:
                if encoding not in ("utf-8", "utf-8-sig"):
                    raise UnicodeError("Transcode non-UTF8 file before DuckDB read_csv")
                con.execute(
                    f"CREATE TABLE {qident(raw_tbl)} AS "
                    f"SELECT * FROM read_csv({qlit(path)}, delim={qlit(delim)}, quote='\"', escape='\"', "
                    f"header={str(has_hdr).lower()}, columns={cols_sql}, auto_detect=false, "
                    f"skip_empty_lines=true, ignore_errors=false)"
                )
            except Exception:
                repaired_csv, _ = _repair_delimited_to_temp_csv(
                    path, encoding, delim, has_hdr, headers, user_keys, temp_dir, raw_tbl
                )
                con.execute(
                    f"CREATE TABLE {qident(raw_tbl)} AS "
                    f"SELECT * FROM read_csv({qlit(repaired_csv)}, delim=',', quote='\"', escape='\"', "
                    f"header=true, columns={cols_sql}, auto_detect=false)"
                )


def ingest_inputs_to_duckdb(
    con: duckdb.DuckDBPyConnection,
    spec: str,
    table_name: str,
    user_keys: Sequence[str],
    temp_dir: str,
    merge_shards: bool = False,
) -> Tuple[List[str], int]:
    """Ingest either a single file or multiple shards (when merge_shards=True) into DuckDB."""
    paths = expand_shard_inputs(spec) if merge_shards else [resolve_input_path(spec)]
    raw_union = f"{table_name}_union"

    for idx, p in enumerate(paths):
        shard_tbl = f"{table_name}_shard_{idx}"
        _ingest_single_file_raw(con, p, shard_tbl, user_keys, temp_dir)
        # Standardize shard column names before unioning across shards
        desc = con.execute(f"DESCRIBE {qident(shard_tbl)}").fetchall()
        orig_cols = [r[0] for r in desc]
        clean_cols = _dedup_headers(orig_cols)
        cast_exprs = [
            f"CAST({qident(o)} AS VARCHAR) AS {qident(c)}"
            for o, c in zip(orig_cols, clean_cols)
        ]
        if idx == 0:
            con.execute(f"CREATE TABLE {qident(raw_union)} AS SELECT {', '.join(cast_exprs)} FROM {qident(shard_tbl)}")
        else:
            con.execute(
                f"CREATE OR REPLACE TABLE {qident(raw_union)} AS "
                f"SELECT * FROM {qident(raw_union)} UNION ALL BY NAME "
                f"SELECT {', '.join(cast_exprs)} FROM {qident(shard_tbl)}"
            )
        con.execute(f"DROP TABLE {qident(shard_tbl)}")

    desc = con.execute(f"DESCRIBE {qident(raw_union)}").fetchall()
    final_headers = [r[0] for r in desc]
    col_list = ", ".join(qident(h) for h in final_headers)
    con.execute(
        f"CREATE TABLE {qident(table_name)} AS "
        f"SELECT row_number() OVER () AS __row_id, {col_list} FROM {qident(raw_union)}"
    )
    con.execute(f"DROP TABLE {qident(raw_union)}")
    row_count = int(con.execute(f"SELECT COUNT(*) FROM {qident(table_name)}").fetchone()[0])
    shard_note = f" across {len(paths)} shards" if len(paths) > 1 else ""
    print(f"   ↳ Loaded {row_count:,} rows × {len(final_headers)} columns{shard_note}", flush=True)
    return final_headers, row_count


def apply_column_mapping(
    con: duckdb.DuckDBPyConnection,
    table_name: str,
    headers: List[str],
    col_map: Dict[str, str],
) -> List[str]:
    if not col_map:
        return headers
    renamed: List[str] = []
    for h in headers:
        target_name = col_map.get(h, h)
        if target_name != h:
            con.execute(f"ALTER TABLE {qident(table_name)} RENAME COLUMN {qident(h)} TO {qident(target_name)}")
        renamed.append(target_name)
    return renamed


# ==========================================================================
# 4. VECTORIZED SQL NORMALIZATION & AUTO-PK DETECTION
# ==========================================================================
def build_norm_expr(col_name: str, is_key: bool, cfg: Config) -> str:
    col_ref = f"CAST({qident(col_name)} AS VARCHAR)"
    if cfg.no_trim:
        cleaned = f"trim(trim({col_ref}, '\"'), '''')"
    else:
        cleaned = f"trim(trim(trim({col_ref}), '\"'), '''')"

    case_fn = (lambda expr: expr) if cfg.case_sensitive else (lambda expr: f"lower({expr})")

    dec_cast = f"TRY_CAST({cleaned} AS DECIMAL(38, 18))"
    dec_str = (
        f"regexp_replace(regexp_replace(CAST({dec_cast} AS VARCHAR), "
        f"'(\\.[0-9]*?[1-9])0+$', '\\1'), '\\.0+$', '')"
    )
    huge_cast = f"TRY_CAST({cleaned} AS HUGEINT)"
    dbl_cast = f"TRY_CAST({cleaned} AS DOUBLE)"
    dbl_str = (
        f"CASE WHEN {dbl_cast} = 0 THEN '0' ELSE "
        f"regexp_replace(regexp_replace(printf('%.15g', {dbl_cast}), "
        f"'(\\.[0-9]*?[1-9])0+(e|$)', '\\1\\2'), '\\.0+(e|$)', '\\1') END"
    )

    branches: List[str] = [
        f"WHEN {cleaned} IS NULL OR lower({cleaned}) IN ('', 'null', 'none', 'nan') THEN 'NULL'",
        f"WHEN regexp_matches({cleaned}, '^0[0-9]+$') THEN {case_fn(cleaned)}",
    ]

    if cfg.normalize_booleans:
        branches.append(f"WHEN lower({cleaned}) IN ('true', 't', 'yes', 'y') THEN 'true'")
        branches.append(f"WHEN lower({cleaned}) IN ('false', 'f', 'no', 'n') THEN 'false'")

    if cfg.normalize_dates:
        date_expr = (
            f"COALESCE("
            f"TRY_CAST({cleaned} AS DATE), "
            f"TRY_CAST(TRY_STRPTIME({cleaned}, '%m/%d/%Y') AS DATE), "
            f"TRY_CAST(TRY_STRPTIME({cleaned}, '%d-%m-%Y') AS DATE), "
            f"TRY_CAST(TRY_STRPTIME({cleaned}, '%Y/%m/%d') AS DATE))"
        )
        branches.append(f"WHEN {date_expr} IS NOT NULL THEN CAST({date_expr} AS VARCHAR)")

    branches.extend([
        f"WHEN {dec_cast} IS NOT NULL THEN {dec_str}",
        f"WHEN {huge_cast} IS NOT NULL THEN CAST({huge_cast} AS VARCHAR)",
        f"WHEN {dbl_cast} IS NOT NULL AND isfinite({dbl_cast}) THEN {dbl_str}",
        f"ELSE {case_fn(cleaned)}",
    ])
    return f"CASE {' '.join(branches)} END"


def materialize_normalized_table(
    con: duckdb.DuckDBPyConnection,
    raw_table: str,
    norm_table: str,
    headers: Sequence[str],
    keys: Sequence[str],
    cfg: Config,
) -> None:
    key_set = set(keys)
    exprs = ["__row_id"] + [
        f"{build_norm_expr(h, is_key=(h in key_set), cfg=cfg)} AS {qident(h)}"
        for h in headers
    ]
    con.execute(f"DROP TABLE IF EXISTS {qident(norm_table)}")
    con.execute(f"CREATE TABLE {qident(norm_table)} AS SELECT {', '.join(exprs)} FROM {qident(raw_table)}")


def is_column_ignored(col: str, ignore_set: set, ignore_patterns: Sequence[str], include_set: set, key_set: set) -> bool:
    up = col.strip().upper()
    if up in key_set:
        return False
    if up in ignore_set:
        return True
    if any(fnmatch.fnmatch(up, pat) for pat in ignore_patterns):
        return True
    if include_set and up not in include_set:
        return True
    return False


def detect_primary_keys_duckdb(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    common_cols: Sequence[str],
    na: int,
    nb: int,
) -> Tuple[List[str], float]:
    if not common_cols:
        raise ValueError("No common non-ignored columns found between Source and Target to evaluate primary keys.")

    max_rows = max(na, nb)
    total_rows = na + nb

    valid_cols: List[str] = []
    distinct_scores: Dict[str, float] = {}
    for col in common_cols:
        qc = qident(col)
        sa_null, sa_dist = con.execute(
            f"SELECT COUNT(*) FILTER (WHERE {qc} = 'NULL'), COUNT(DISTINCT {qc}) FROM {qident(src_norm)}"
        ).fetchone()
        sb_null, sb_dist = con.execute(
            f"SELECT COUNT(*) FILTER (WHERE {qc} = 'NULL'), COUNT(DISTINCT {qc}) FROM {qident(tgt_norm)}"
        ).fetchone()
        if (sa_null / max(na, 1) < 0.95) or (sb_null / max(nb, 1) < 0.95):
            valid_cols.append(col)
        distinct_scores[col] = (sa_dist / max(na, 1)) + (sb_dist / max(nb, 1))

    if not valid_cols:
        valid_cols = list(common_cols)

    ranked = sorted(valid_cols, key=lambda c: distinct_scores[c], reverse=True)
    cand_cols = ranked[:PK_CANDIDATE_POOL]
    max_k = min(len(cand_cols), PK_MAX_COMBO)

    results: List[Dict[str, Any]] = []
    zero_masks: List[int] = []

    for k in range(1, max_k + 1):
        arity_zero_dup_hits: List[Dict[str, Any]] = []
        for comb_idx in itertools.combinations(range(len(cand_cols)), k):
            mask = 0
            for i in comb_idx:
                mask |= 1 << i
            if any((z & mask) == z for z in zero_masks):
                continue

            cols = [cand_cols[i] for i in comb_idx]
            grp_sql = ", ".join(qident(c) for c in cols)
            join_sql = " AND ".join(f"a.{qident(c)} = b.{qident(c)}" for c in cols)

            dups_a = int(con.execute(
                f"SELECT COALESCE(SUM(cnt), 0) FROM ("
                f"SELECT COUNT(*) AS cnt FROM {qident(src_norm)} GROUP BY {grp_sql} HAVING COUNT(*) > 1)"
            ).fetchone()[0])
            dups_b = int(con.execute(
                f"SELECT COALESCE(SUM(cnt), 0) FROM ("
                f"SELECT COUNT(*) AS cnt FROM {qident(tgt_norm)} GROUP BY {grp_sql} HAVING COUNT(*) > 1)"
            ).fetchone()[0])

            is_zero_dup = (dups_a == 0 and dups_b == 0)
            uniq_rate = 1.0 - ((dups_a + dups_b) / max(total_rows, 1))

            overlap = int(con.execute(
                f"SELECT COUNT(*) FROM ("
                f"(SELECT DISTINCT {grp_sql} FROM {qident(src_norm)}) a "
                f"INNER JOIN (SELECT DISTINCT {grp_sql} FROM {qident(tgt_norm)}) b ON {join_sql})"
            ).fetchone()[0])
            match_rate = (overlap / max_rows) if max_rows > 0 else 0.0

            rec = {
                "cols": cols,
                "k": k,
                "is_zero_dup": is_zero_dup,
                "uniqueness_rate": uniq_rate,
                "match_rate": match_rate,
            }
            results.append(rec)
            if is_zero_dup:
                zero_masks.append(mask)
                if match_rate > 0.80:
                    arity_zero_dup_hits.append(rec)

        if arity_zero_dup_hits:
            arity_zero_dup_hits.sort(key=lambda x: (x["match_rate"], x["uniqueness_rate"]), reverse=True)
            best = arity_zero_dup_hits[0]
            print(f"🔍 Auto-detected Primary Key ({len(best['cols'])} column(s)): {best['cols']}", flush=True)
            print("   ↳ Duplicate check: 0 duplicate rows in both files", flush=True)
            return best["cols"], best["match_rate"] * 100.0

    if results:
        results.sort(key=lambda x: (x["is_zero_dup"], x["uniqueness_rate"], x["match_rate"], -x["k"]), reverse=True)
        best = results[0]
        print(f"🔍 Auto-detected Primary Key ({len(best['cols'])} column(s)): {best['cols']}", flush=True)
        if best["is_zero_dup"]:
            print("   ↳ Duplicate check: 0 duplicate rows in both files", flush=True)
        else:
            print(f"   ↳ Uniqueness check: {best['uniqueness_rate'] * 100:.2f}% unique", flush=True)
        return best["cols"], best["match_rate"] * 100.0

    print("⚠️ Warning: Could not find a suitable key combination in both files.", flush=True)
    return list(common_cols), 0.0


# ==========================================================================
# 5. RECONCILIATION CORE, AGGREGATES & DIFF EXPORTS
# ==========================================================================
class DuplicateKeyError(RuntimeError):
    """Raised when --dup-mode error encounters duplicate primary keys."""


@dataclass
class ReconStats:
    key_match_rate_pct: float
    count_matched: int
    count_value_mismatch: int
    count_only_src: int
    count_only_tgt: int
    dup_a_count: int
    dup_b_count: int
    col_counts: Dict[str, int]
    col_examples: Dict[str, Tuple[List[str], str, str]]


def _get_col_tols(col: str, cfg: Config) -> Tuple[float, float]:
    tol_spec = cfg.col_tolerances.get(col, {})
    return float(tol_spec.get("abs_tol", cfg.abs_tol)), float(tol_spec.get("rel_tol", cfg.rel_tol))


def _col_diff_predicate(col: str, cfg: Config) -> str:
    qc = qident(col)
    abs_tol, rel_tol = _get_col_tols(col, cfg)
    if abs_tol <= 0.0 and rel_tol <= 0.0:
        return f"(s.{qc} IS DISTINCT FROM t.{qc})"

    sa = f"TRY_CAST(s.{qc} AS DOUBLE)"
    ta = f"TRY_CAST(t.{qc} AS DOUBLE)"
    both_num = f"({sa} IS NOT NULL AND {ta} IS NOT NULL AND isfinite({sa}) AND isfinite({ta}))"
    within_tol = f"(ABS({sa} - {ta}) <= GREATEST({abs_tol}, {rel_tol} * GREATEST(ABS({sa}), ABS({ta}))))"
    return f"(CASE WHEN {both_num} THEN NOT {within_tol} ELSE (s.{qc} IS DISTINCT FROM t.{qc}) END)"


def reconcile_duckdb(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    na: int,
    nb: int,
    cfg: Config,
) -> ReconStats:
    key_grp = ", ".join(qident(k) for k in keys)
    key_join = " AND ".join(f"s.{qident(k)} = t.{qident(k)}" for k in keys)

    if cfg.dup_mode == "multiset":
        order_cols = ", ".join([qident(c) for c in val_cols] + ["__row_id"])
    else:
        order_cols = "__row_id"

    con.execute(
        f"CREATE TABLE src_ranked AS "
        f"SELECT *, row_number() OVER (PARTITION BY {key_grp} ORDER BY {order_cols}) AS __occ "
        f"FROM {qident(src_norm)}"
    )
    con.execute(
        f"CREATE TABLE tgt_ranked AS "
        f"SELECT *, row_number() OVER (PARTITION BY {key_grp} ORDER BY {order_cols}) AS __occ "
        f"FROM {qident(tgt_norm)}"
    )

    if cfg.dup_mode == "error":
        dups_a = int(con.execute("SELECT COUNT(*) FROM src_ranked WHERE __occ > 1").fetchone()[0])
        dups_b = int(con.execute("SELECT COUNT(*) FROM tgt_ranked WHERE __occ > 1").fetchone()[0])
        if dups_a or dups_b:
            raise DuplicateKeyError(
                f"Duplicate primary keys detected (--dup-mode error): "
                f"Source duplicates={dups_a:,}, Target duplicates={dups_b:,}."
            )

    if cfg.dup_mode == "multiset":
        con.execute("CREATE TABLE src_dups AS SELECT __row_id FROM src_ranked WHERE FALSE")
        con.execute("CREATE TABLE tgt_dups AS SELECT __row_id FROM tgt_ranked WHERE FALSE")
        con.execute("CREATE TABLE src_active AS SELECT * FROM src_ranked")
        con.execute("CREATE TABLE tgt_active AS SELECT * FROM tgt_ranked")
        align_join = f"{key_join} AND s.__occ = t.__occ"
    else:
        con.execute("CREATE TABLE src_dups AS SELECT __row_id FROM src_ranked WHERE __occ > 1")
        con.execute("CREATE TABLE tgt_dups AS SELECT __row_id FROM tgt_ranked WHERE __occ > 1")
        con.execute("CREATE TABLE src_active AS SELECT * FROM src_ranked WHERE __occ = 1")
        con.execute("CREATE TABLE tgt_active AS SELECT * FROM tgt_ranked WHERE __occ = 1")
        align_join = key_join

    dup_a_count = int(con.execute("SELECT COUNT(*) FROM src_dups").fetchone()[0])
    dup_b_count = int(con.execute("SELECT COUNT(*) FROM tgt_dups").fetchone()[0])

    con.execute(
        f"CREATE TABLE aligned_pairs AS "
        f"SELECT s.__row_id AS src_row_id, t.__row_id AS tgt_row_id "
        f"FROM src_active s INNER JOIN tgt_active t ON {align_join}"
    )
    con.execute(
        f"CREATE TABLE only_src AS "
        f"SELECT s.__row_id AS src_row_id FROM src_active s "
        f"LEFT JOIN tgt_active t ON {align_join} WHERE t.__row_id IS NULL"
    )
    con.execute(
        f"CREATE TABLE only_tgt AS "
        f"SELECT t.__row_id AS tgt_row_id FROM tgt_active t "
        f"LEFT JOIN src_active s ON {align_join} WHERE s.__row_id IS NULL"
    )

    n_aligned = int(con.execute("SELECT COUNT(*) FROM aligned_pairs").fetchone()[0])
    count_only_src = int(con.execute("SELECT COUNT(*) FROM only_src").fetchone()[0])
    count_only_tgt = int(con.execute("SELECT COUNT(*) FROM only_tgt").fetchone()[0])

    max_rows = max(na, nb)
    key_match_rate_pct = (n_aligned / max_rows * 100.0) if max_rows > 0 else 0.0

    con.execute("CREATE TABLE mismatch_pairs (src_row_id BIGINT PRIMARY KEY, tgt_row_id BIGINT)")
    col_counts: Dict[str, int] = {}
    col_examples: Dict[str, Tuple[List[str], str, str]] = {}

    for start in range(0, len(val_cols), COL_COMPARE_BATCH):
        batch = val_cols[start: start + COL_COMPARE_BATCH]
        diff_exprs = [_col_diff_predicate(c, cfg) for c in batch]
        any_diff = " OR ".join(diff_exprs)

        agg_parts: List[str] = []
        for idx, c in enumerate(batch):
            d = diff_exprs[idx]
            agg_parts.append(f"COALESCE(SUM(CASE WHEN {d} THEN 1 ELSE 0 END), 0)")
            agg_parts.append(f"MIN(CASE WHEN {d} THEN p.src_row_id END)")

        row = con.execute(
            f"SELECT {', '.join(agg_parts)} "
            f"FROM aligned_pairs p "
            f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
            f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id"
        ).fetchone()

        for idx, c in enumerate(batch):
            cnt = int(row[2 * idx])
            if cnt > 0:
                col_counts[c] = cnt
                ex_src_id = int(row[2 * idx + 1])
                k_select = ", ".join(f"s.{qident(k)}" for k in keys)
                ex_row = con.execute(
                    f"SELECT {k_select}, s.{qident(c)}, t.{qident(c)} "
                    f"FROM aligned_pairs p "
                    f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
                    f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id "
                    f"WHERE p.src_row_id = {ex_src_id}"
                ).fetchone()
                ex_keys = [str(v) for v in ex_row[: len(keys)]]
                col_examples[c] = (ex_keys, str(ex_row[len(keys)]), str(ex_row[len(keys) + 1]))

        con.execute(
            f"INSERT OR IGNORE INTO mismatch_pairs "
            f"SELECT p.src_row_id, p.tgt_row_id "
            f"FROM aligned_pairs p "
            f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
            f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id "
            f"WHERE {any_diff}"
        )

    count_value_mismatch = int(con.execute("SELECT COUNT(*) FROM mismatch_pairs").fetchone()[0])
    count_matched = n_aligned - count_value_mismatch

    return ReconStats(
        key_match_rate_pct=key_match_rate_pct,
        count_matched=count_matched,
        count_value_mismatch=count_value_mismatch,
        count_only_src=count_only_src,
        count_only_tgt=count_only_tgt,
        dup_a_count=dup_a_count,
        dup_b_count=dup_b_count,
        col_counts=col_counts,
        col_examples=col_examples,
    )


def compute_column_aggregates(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    val_cols: Sequence[str],
) -> List[List[Any]]:
    rows: List[List[Any]] = []
    for c in val_cols:
        qc = qident(c)
        num_expr = (
            f"CASE WHEN {qc} <> 'NULL' AND isfinite(TRY_CAST({qc} AS DOUBLE)) "
            f"THEN TRY_CAST({qc} AS DOUBLE) END"
        )
        s_stats = con.execute(
            f"SELECT COUNT(*), COUNT(*) FILTER (WHERE {qc} = 'NULL'), COUNT(DISTINCT {qc}), "
            f"SUM({num_expr}), AVG({num_expr}), MIN({num_expr}), MAX({num_expr}) "
            f"FROM {qident(src_norm)}"
        ).fetchone()
        t_stats = con.execute(
            f"SELECT COUNT(*), COUNT(*) FILTER (WHERE {qc} = 'NULL'), COUNT(DISTINCT {qc}), "
            f"SUM({num_expr}), AVG({num_expr}), MIN({num_expr}), MAX({num_expr}) "
            f"FROM {qident(tgt_norm)}"
        ).fetchone()

        s_sum, t_sum = s_stats[3], t_stats[3]
        sum_diff = (t_sum - s_sum) if (s_sum is not None and t_sum is not None) else ""
        rows.append([
            c,
            int(s_stats[1]),
            int(t_stats[1]),
            int(s_stats[2]),
            int(t_stats[2]),
            round(s_sum, 6) if s_sum is not None else "",
            round(t_sum, 6) if t_sum is not None else "",
            round(sum_diff, 6) if sum_diff != "" else "",
            round(s_stats[4], 6) if s_stats[4] is not None else "",
            round(t_stats[4], 6) if t_stats[4] is not None else "",
            round(s_stats[5], 6) if s_stats[5] is not None else "",
            round(t_stats[5], 6) if t_stats[5] is not None else "",
            round(s_stats[6], 6) if s_stats[6] is not None else "",
            round(t_stats[6], 6) if t_stats[6] is not None else "",
        ])
    return rows


def _union_discrepancies_sql(
    src_norm: str,
    tgt_norm: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
) -> str:
    s_keys = ", ".join(f"s.{qident(k)} AS {qident(k)}" for k in keys)
    t_keys = ", ".join(f"t.{qident(k)} AS {qident(k)}" for k in keys)
    s_vals = ", ".join(f"s.{qident(c)} AS {qident('source_' + c)}" for c in val_cols)
    t_vals = ", ".join(f"t.{qident(c)} AS {qident('target_' + c)}" for c in val_cols)
    null_s = ", ".join(f"'NULL' AS {qident('source_' + c)}" for c in val_cols)
    null_t = ", ".join(f"'NULL' AS {qident('target_' + c)}" for c in val_cols)

    def _with_opt(prefix: str, extra: str) -> str:
        return f"{prefix}, {extra}" if extra else prefix

    parts = [
        f"SELECT {_with_opt(s_keys + ', \'VALUE_MISMATCH\' AS status', _with_opt(s_vals, t_vals).strip(', '))} "
        f"FROM mismatch_pairs p "
        f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
        f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id",

        f"SELECT {_with_opt(s_keys + ', \'ONLY_IN_SRC\' AS status', _with_opt(s_vals, null_t).strip(', '))} "
        f"FROM only_src o JOIN {qident(src_norm)} s ON o.src_row_id = s.__row_id",

        f"SELECT {_with_opt(t_keys + ', \'ONLY_IN_TGT\' AS status', _with_opt(null_s, t_vals).strip(', '))} "
        f"FROM only_tgt o JOIN {qident(tgt_norm)} t ON o.tgt_row_id = t.__row_id",

        f"SELECT {_with_opt(s_keys + ', \'DUPLICATE_IN_SOURCE_A\' AS status', _with_opt(s_vals, null_t).strip(', '))} "
        f"FROM src_dups d JOIN {qident(src_norm)} s ON d.__row_id = s.__row_id",

        f"SELECT {_with_opt(t_keys + ', \'DUPLICATE_IN_TARGET_B\' AS status', _with_opt(null_s, t_vals).strip(', '))} "
        f"FROM tgt_dups d JOIN {qident(tgt_norm)} t ON d.__row_id = t.__row_id",
    ]
    return " UNION ALL ".join(parts)


def export_all_diffs(
    con: duckdb.DuckDBPyConnection,
    export_path: str,
    src_norm: str,
    tgt_norm: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(export_path)), exist_ok=True)
    sql = _union_discrepancies_sql(src_norm, tgt_norm, keys, val_cols)
    low = export_path.lower()
    if low.endswith((".parquet", ".pq")):
        con.execute(f"COPY ({sql}) TO {qlit(export_path)} (FORMAT PARQUET, COMPRESSION ZSTD)")
    elif low.endswith(".csv.gz"):
        con.execute(f"COPY ({sql}) TO {qlit(export_path)} (FORMAT CSV, HEADER TRUE, COMPRESSION GZIP)")
    elif low.endswith(".duckdb"):
        out_con = duckdb.connect(export_path)
        out_con.close()
        con.execute(f"ATTACH {qlit(export_path)} AS diff_out")
        con.execute(f"CREATE OR REPLACE TABLE diff_out.discrepancies AS {sql}")
        con.execute("DETACH diff_out")
    else:
        con.execute(f"COPY ({sql}) TO {qlit(export_path)} (FORMAT CSV, HEADER TRUE)")
    print(f" 📦 Exported full discrepancy dataset to: {export_path}", flush=True)


def plan_sample(counts: Dict[str, int], n_match: int, cfg: Config, out_dir: str) -> Dict[str, int]:
    total = sum(counts[s] for s in STATUS_ORDER)
    take: Dict[str, int] = {}
    if total == 0:
        print(f"\n✅ Files are identical! Generating report in: {out_dir}", flush=True)
        take["MATCH"] = min(cfg.matched_sample_rows, n_match)
    elif total < 10:
        print(f"\n⚠️ Mismatches ({total}) < 10. Adding 10 matching sample records...", flush=True)
        take = {s: counts[s] for s in STATUS_ORDER}
        take["MATCH"] = min(10, n_match)
    else:
        print(f"\n⚠️ Discrepancies found ({total:,})! Creating report in: {out_dir}", flush=True)
        if total > cfg.max_sample_rows:
            present = [s for s in STATUS_ORDER if counts[s] > 0]
            per_status = max(1, min(10, cfg.max_sample_rows // len(present)))
            take = {s: min(counts[s], per_status) for s in present}
            slots = cfg.max_sample_rows - sum(take.values())
            for s in present:
                if slots <= 0:
                    break
                extra = min(counts[s] - take[s], slots)
                take[s] += extra
                slots -= extra
        else:
            take = {s: counts[s] for s in STATUS_ORDER}
    return take


def collect_excel_sample(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    take: Dict[str, int],
) -> List[List[str]]:
    s_keys = ", ".join(f"s.{qident(k)}" for k in keys)
    t_keys = ", ".join(f"t.{qident(k)}" for k in keys)
    s_vals = ", ".join(f"s.{qident(c)}" for c in val_cols)
    t_vals = ", ".join(f"t.{qident(c)}" for c in val_cols)
    null_vals = ", ".join("'NULL'" for _ in val_cols)
    s_order = ", ".join(f"s.{qident(k)}" for k in keys)
    t_order = ", ".join(f"t.{qident(k)}" for k in keys)

    def _build_sel(k_part: str, status_lit: str, left_v: str, right_v: str) -> str:
        if val_cols:
            return f"SELECT {k_part}, '{status_lit}', {left_v}, '', {right_v} "
        return f"SELECT {k_part}, '{status_lit}', '' "

    queries: Dict[str, str] = {
        "VALUE_MISMATCH": (
            _build_sel(s_keys, "VALUE_MISMATCH", s_vals, t_vals)
            + f"FROM mismatch_pairs p "
              f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
              f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id "
              f"ORDER BY {s_order}"
        ),
        "ONLY_IN_SRC": (
            _build_sel(s_keys, "ONLY_IN_SRC", s_vals, null_vals)
            + f"FROM only_src o JOIN {qident(src_norm)} s ON o.src_row_id = s.__row_id "
              f"ORDER BY {s_order}"
        ),
        "ONLY_IN_TGT": (
            _build_sel(t_keys, "ONLY_IN_TGT", null_vals, t_vals)
            + f"FROM only_tgt o JOIN {qident(tgt_norm)} t ON o.tgt_row_id = t.__row_id "
              f"ORDER BY {t_order}"
        ),
        "DUPLICATE_IN_SOURCE_A": (
            _build_sel(s_keys, "DUPLICATE_IN_SOURCE_A", s_vals, null_vals)
            + f"FROM src_dups d JOIN {qident(src_norm)} s ON d.__row_id = s.__row_id "
              f"ORDER BY s.__row_id"
        ),
        "DUPLICATE_IN_TARGET_B": (
            _build_sel(t_keys, "DUPLICATE_IN_TARGET_B", null_vals, t_vals)
            + f"FROM tgt_dups d JOIN {qident(tgt_norm)} t ON d.__row_id = t.__row_id "
              f"ORDER BY t.__row_id"
        ),
        "MATCH": (
            _build_sel(s_keys, "MATCH", s_vals, t_vals)
            + f"FROM aligned_pairs p "
              f"LEFT JOIN mismatch_pairs m ON p.src_row_id = m.src_row_id "
              f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
              f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id "
              f"WHERE m.src_row_id IS NULL "
              f"ORDER BY {s_order}"
        ),
    }

    rows: List[List[str]] = []
    for status in list(STATUS_ORDER) + ["MATCH"]:
        n = take.get(status, 0)
        if n <= 0:
            continue
        fetched = con.execute(f"{queries[status]} LIMIT {int(n)}").fetchall()
        rows.extend([str(v) if v is not None else "NULL" for v in r] for r in fetched)
    return rows


# ==========================================================================
# 6. PER-PAIR & MASTER BATCH EXCEL REPORTING
# ==========================================================================
_FONT_HEADER = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_FONT_BOLD = Font(name="Calibri", size=11, bold=True)
_FONT_ITALIC = Font(name="Calibri", size=11, italic=True)
_FONT_TITLE = Font(name="Calibri", size=14, bold=True, color="366092")
_FONT_LINK = Font(name="Calibri", size=11, underline="single", color="0563C1")
_FILL_HEADER = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
_FILL_UID = PatternFill(start_color="ED7D31", end_color="ED7D31", fill_type="solid")
_FILL_GREEN = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
_FILL_RED = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
_FILL_YELLOW = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
_FILL_NEUTRAL = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
_FILL_SLATE = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
_SIDE = Side(style="thin", color="000000")
_BORDER = Border(left=_SIDE, right=_SIDE, top=_SIDE, bottom=_SIDE)
_CENTER = Alignment(horizontal="center", vertical="center")
_LEFT = Alignment(horizontal="left")


def _xl(v) -> str:
    v = str(v)
    if ILLEGAL_CHARACTERS_RE.search(v):
        v = ILLEGAL_CHARACTERS_RE.sub("", v)
    return v[:32767]


def _put(ws, row: int, col: int, value):
    cell = ws.cell(row=row, column=col, value=_xl(value) if isinstance(value, str) else value)
    if cell.data_type == "f":
        cell.data_type = "s"
    return cell


def _cells_equal(va: Any, vb: Any, col_name: str, cfg: Config) -> bool:
    sa = str(va) if va is not None else "NULL"
    sb = str(vb) if vb is not None else "NULL"
    if not cfg.case_sensitive:
        sa, sb = sa.lower(), sb.lower()
    if sa == sb:
        return True
    abs_tol, rel_tol = _get_col_tols(col_name, cfg)
    if abs_tol > 0.0 or rel_tol > 0.0:
        try:
            fa, fb = float(sa), float(sb)
            if math.isfinite(fa) and math.isfinite(fb):
                return abs(fa - fb) <= max(abs_tol, rel_tol * max(abs(fa), abs(fb)))
        except ValueError:
            pass
    return False


def _autofit_columns(ws, min_w: int = 12, max_w: int = 50, skip_cols: Optional[set] = None) -> None:
    skip = skip_cols or set()
    for ci in range(1, ws.max_column + 1):
        if ci in skip:
            continue
        letter = get_column_letter(ci)
        longest = max(
            (len(str(ws.cell(row=r, column=ci).value or "")) for r in range(1, min(ws.max_row + 1, 250))),
            default=min_w,
        )
        ws.column_dimensions[letter].width = min(max(longest + 4, min_w), max_w)


def write_excel_report(
    path: str,
    *,
    summary: List[list],
    keys: Sequence[str],
    val_cols: Sequence[str],
    rows: List[List[str]],
    profile: List[tuple],
    aggregates: List[List[Any]],
    only_src_cols: Sequence[str],
    only_tgt_cols: Sequence[str],
    cfg: Config,
) -> None:
    wb = openpyxl.Workbook()

    # 1. Summary
    ws_s = wb.active
    ws_s.title = "Summary"
    for r, (label, value) in enumerate(summary, 1):
        c1, c2 = _put(ws_s, r, 1, label), _put(ws_s, r, 2, value)
        c1.border = c2.border = _BORDER
        c1.alignment = c2.alignment = _LEFT
        if r == 1:
            c1.font = _FONT_TITLE
        elif isinstance(label, str) and label.startswith("   ↳"):
            c1.font = _FONT_ITALIC
        elif label:
            c1.font = _FONT_BOLD
    ws_s.column_dimensions["A"].width = 38
    ws_s.column_dimensions["B"].width = 62

    # 2. Reconciliation Report
    ws = wb.create_sheet("Reconciliation Report")
    key_set = {k.strip().upper() for k in keys}
    nk, nv = len(keys), len(val_cols)
    status_idx = nk + 1
    sep_idx = nk + 1 + nv + 1

    export_cols = (
        list(keys)
        + ["status"]
        + [f"source_{c}" for c in val_cols]
        + [" "]
        + [f"target_{c}" for c in val_cols]
    )
    for ci, name in enumerate(export_cols, 1):
        is_key_col = name.strip().upper() in key_set
        cell = _put(ws, 1, ci, name)
        cell.font, cell.alignment, cell.border = _FONT_HEADER, _CENTER, _BORDER
        cell.fill = _FILL_UID if is_key_col else _FILL_HEADER
    ws.cell(row=1, column=sep_idx).fill = _FILL_SLATE

    for ri, row in enumerate(rows, 2):
        status_val = row[status_idx - 1]
        for ci, v in enumerate(row, 1):
            cell = _put(ws, ri, ci, v)
            cell.border = _BORDER
        ws.cell(row=ri, column=status_idx).font = _FONT_BOLD

        is_paired = status_val in ("VALUE_MISMATCH", "MATCH")
        for k in range(nv):
            ca = ws.cell(row=ri, column=status_idx + 1 + k)
            cb = ws.cell(row=ri, column=sep_idx + 1 + k)
            if not is_paired:
                ca.fill = cb.fill = _FILL_NEUTRAL
            elif _cells_equal(ca.value, cb.value, val_cols[k], cfg):
                ca.fill = cb.fill = _FILL_GREEN
            else:
                ca.fill = cb.fill = _FILL_RED
                ca.font = cb.font = _FONT_BOLD
        ws.cell(row=ri, column=sep_idx).fill = _FILL_SLATE

    ws.column_dimensions[get_column_letter(sep_idx)].width = 4
    _autofit_columns(ws, min_w=12, max_w=48, skip_cols={sep_idx})
    ws.freeze_panes = ws.cell(row=2, column=nk + 1)
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(export_cols))}{len(rows) + 1}"

    # 3. Column Mismatch Profile
    if profile:
        wp = wb.create_sheet("Column Mismatch Profile")
        heads = ["Column", "Mismatching Rows", "% of Key-Matched Rows", "Example Key", "Example Source", "Example Target"]
        for ci, h in enumerate(heads, 1):
            c = _put(wp, 1, ci, h)
            c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
        for ri, rec in enumerate(profile, 2):
            for ci, v in enumerate(rec, 1):
                _put(wp, ri, ci, v).border = _BORDER
        _autofit_columns(wp, min_w=16, max_w=52)
        wp.freeze_panes = "A2"
        wp.auto_filter.ref = f"A1:F{len(profile) + 1}"

    # 4. Numeric Aggregates
    if aggregates:
        wa = wb.create_sheet("Numeric Aggregates")
        agg_heads = [
            "Column", "Src Nulls", "Tgt Nulls", "Src Distinct", "Tgt Distinct",
            "Src Sum", "Tgt Sum", "Sum Diff (Tgt-Src)",
            "Src Avg", "Tgt Avg", "Src Min", "Tgt Min", "Src Max", "Tgt Max",
        ]
        for ci, h in enumerate(agg_heads, 1):
            c = _put(wa, 1, ci, h)
            c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
        for ri, rec in enumerate(aggregates, 2):
            for ci, v in enumerate(rec, 1):
                cell = _put(wa, ri, ci, v)
                cell.border = _BORDER
                if ci == 8 and isinstance(v, (int, float)) and v != 0:
                    cell.fill = _FILL_RED
                    cell.font = _FONT_BOLD
        _autofit_columns(wa, min_w=13, max_w=40)
        wa.freeze_panes = "B2"
        wa.auto_filter.ref = f"A1:N{len(aggregates) + 1}"

    # 5. Schema Drift
    if only_src_cols or only_tgt_cols:
        wd = wb.create_sheet("Schema Drift")
        d_heads = ["Column Name", "Present In", "Status"]
        for ci, h in enumerate(d_heads, 1):
            c = _put(wd, 1, ci, h)
            c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
        drift_rows = (
            [(c, "Source Only", "Not compared (missing in Target)") for c in only_src_cols]
            + [(c, "Target Only", "Not compared (missing in Source)") for c in only_tgt_cols]
        )
        for ri, rec in enumerate(drift_rows, 2):
            for ci, v in enumerate(rec, 1):
                _put(wd, ri, ci, v).border = _BORDER
        _autofit_columns(wd, min_w=20, max_w=50)
        wd.freeze_panes = "A2"

    wb.save(path)


def write_master_batch_excel(
    master_path: str,
    *,
    batch_overview: List[List[Any]],
    results: Sequence[PairRunResult],
    unpaired_src: Sequence[str],
    unpaired_tgt: Sequence[str],
) -> None:
    """Create Master_Batch_Summary.xlsx rolling up all 8+ file pairs into one executive scorecard."""
    wb = openpyxl.Workbook()

    # 1. Batch Overview
    ws_o = wb.active
    ws_o.title = "Batch Overview"
    for r, (label, value) in enumerate(batch_overview, 1):
        c1, c2 = _put(ws_o, r, 1, label), _put(ws_o, r, 2, value)
        c1.border = c2.border = _BORDER
        c1.alignment = c2.alignment = _LEFT
        if r == 1:
            c1.font = _FONT_TITLE
        elif isinstance(label, str) and label.startswith("   ↳"):
            c1.font = _FONT_ITALIC
        elif label:
            c1.font = _FONT_BOLD
    ws_o.column_dimensions["A"].width = 40
    ws_o.column_dimensions["B"].width = 65

    # 2. Pair Scorecard
    ws_p = wb.create_sheet("Pair Scorecard")
    headers = [
        "#", "Feed Name", "Status", "Source File", "Target File", "Primary Key(s)",
        "Source Rows", "Target Rows", "Key Match %", "Record Match %",
        "Matched", "Value Mismatches", "Only in Src", "Only in Tgt",
        "Src Dups", "Tgt Dups", "Total Discrepancies", "Schema Drift Cols",
        "Top Mismatched Columns", "Elapsed (s)", "Detail Report", "Error / Notes",
    ]
    for ci, h in enumerate(headers, 1):
        c = _put(ws_p, 1, ci, h)
        c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER

    master_dir = os.path.dirname(os.path.abspath(master_path))
    for ri, res in enumerate(results, 2):
        rec_vals = [
            res.index,
            res.feed_name,
            res.status,
            os.path.basename(res.source_file),
            os.path.basename(res.target_file),
            ", ".join(res.keys) if res.keys else "-",
            res.source_rows,
            res.target_rows,
            f"{res.key_match_rate_pct:.2f}%",
            f"{res.overall_match_rate_pct:.2f}%",
            res.matched,
            res.value_mismatch,
            res.only_in_src,
            res.only_in_tgt,
            res.duplicates_src,
            res.duplicates_tgt,
            res.total_discrepancies,
            res.schema_drift_count,
            res.top_mismatched_cols,
            round(res.elapsed_seconds, 2),
            "Open Report" if res.excel_report and os.path.exists(res.excel_report) else "-",
            res.error_message,
        ]
        for ci, val in enumerate(rec_vals, 1):
            cell = _put(ws_p, ri, ci, val)
            cell.border = _BORDER
            if ci == 3:
                cell.font = _FONT_BOLD
                cell.alignment = _CENTER
                if res.status == "PASS":
                    cell.fill = _FILL_GREEN
                elif res.status == "FAIL":
                    cell.fill = _FILL_RED
                else:
                    cell.fill = _FILL_YELLOW
            elif ci == 21 and res.excel_report and os.path.exists(res.excel_report):
                rel_link = os.path.relpath(res.excel_report, start=master_dir).replace("\\", "/")
                cell.hyperlink = rel_link
                cell.font = _FONT_LINK
                cell.alignment = _CENTER

    _autofit_columns(ws_p, min_w=12, max_w=46)
    ws_p.freeze_panes = "D2"
    if results:
        ws_p.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(results) + 1}"

    # 3. Unpaired Files (only when orphan files exist)
    if unpaired_src or unpaired_tgt:
        ws_u = wb.create_sheet("Unpaired Files")
        u_heads = ["Side", "File Name", "Full Path", "Reason"]
        for ci, h in enumerate(u_heads, 1):
            c = _put(ws_u, 1, ci, h)
            c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
        u_rows = (
            [("Source Only", os.path.basename(p), p, "No matching Target file found") for p in unpaired_src]
            + [("Target Only", os.path.basename(p), p, "No matching Source file found") for p in unpaired_tgt]
        )
        for ri, rec in enumerate(u_rows, 2):
            for ci, val in enumerate(rec, 1):
                cell = _put(ws_u, ri, ci, val)
                cell.border = _BORDER
                if ci == 1:
                    cell.fill = _FILL_YELLOW
                    cell.font = _FONT_BOLD
        _autofit_columns(ws_u, min_w=18, max_w=70)
        ws_u.freeze_panes = "A2"

    wb.save(master_path)


def write_json_file(path: str, payload: Dict[str, Any]) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)


# ==========================================================================
# 7. SINGLE-PAIR & BULK BATCH ORCHESTRATION
# ==========================================================================
def execute_single_pair(
    cfg: Config,
    *,
    pair_index: int = 1,
    explicit_out_dir: Optional[str] = None,
    quiet_console: bool = False,
) -> PairRunResult:
    """Execute one Source-vs-Target reconciliation (standalone or as 1 pair inside a bulk batch)."""
    start_time = dt.datetime.now()
    t_total = time.perf_counter()

    src_label = os.path.basename(cfg.path_a.rstrip("\\/")) or "Source"
    src_file_base = re.sub(r"[^\w.-]+", "_", os.path.splitext(src_label)[0]).strip("_") or f"Pair_{pair_index}"
    tgt_label = os.path.basename(cfg.path_b.rstrip("\\/")) or "Target"
    feed_name = cfg.feed_name or src_file_base

    if explicit_out_dir:
        version_dir = explicit_out_dir
    else:
        _, version_dir = get_next_version_dir(cfg.output_dir, src_file_base)
    os.makedirs(version_dir, exist_ok=True)
    log_path = os.path.join(version_dir, f"{src_file_base}_Reconciliation_Execution.log")

    with tee_stdout(log_path, quiet_console=quiet_console):
        try:
            return _execute_single_inner(
                cfg=cfg,
                pair_index=pair_index,
                feed_name=feed_name,
                start_time=start_time,
                t_total=t_total,
                version_dir=version_dir,
                log_path=log_path,
                src_file_name=src_label,
                src_file_base=src_file_base,
                tgt_file_name=tgt_label,
            )
        except DuplicateKeyError as exc:
            msg = str(exc)
            print(f"\n❌ Duplicate key failure: {msg}", flush=True)
            return PairRunResult(
                index=pair_index, feed_name=feed_name, status="FAIL", exit_code=2,
                source_file=cfg.path_a, target_file=cfg.path_b,
                elapsed_seconds=time.perf_counter() - t_total,
                log_path=log_path, error_message=msg,
            )
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            print(f"\n❌ Run failed: {msg}", flush=True)
            return PairRunResult(
                index=pair_index, feed_name=feed_name, status="ERROR", exit_code=1,
                source_file=cfg.path_a, target_file=cfg.path_b,
                elapsed_seconds=time.perf_counter() - t_total,
                log_path=log_path, error_message=msg,
            )


def _execute_single_inner(
    *,
    cfg: Config,
    pair_index: int,
    feed_name: str,
    start_time: dt.datetime,
    t_total: float,
    version_dir: str,
    log_path: str,
    src_file_name: str,
    src_file_base: str,
    tgt_file_name: str,
) -> PairRunResult:
    bar = "=" * 74
    print(bar, flush=True)
    print(f" Feed: {feed_name} | Started: {start_time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
    print(f" Engine: DuckDB v{duckdb.__version__} (out-of-core vectorized core)", flush=True)
    print(f" Output Folder: {version_dir}", flush=True)
    print(f"{bar}\n", flush=True)

    spill_dir = tempfile.mkdtemp(prefix="duckdb_recon_", dir=version_dir)
    db_path = os.path.join(spill_dir, "recon_work.duckdb")
    con = duckdb.connect(db_path)

    try:
        con.execute(f"SET memory_limit = {qlit(cfg.memory_limit)}")
        con.execute(f"SET temp_directory = {qlit(spill_dir)}")
        if cfg.threads > 0:
            con.execute(f"SET threads = {int(cfg.threads)}")

        # 1. Load
        print("Loading inputs into DuckDB...", flush=True)
        with phase("load source"):
            headers_a, count_a_initial = ingest_inputs_to_duckdb(
                con, cfg.path_a, "src_raw", cfg.key_columns, spill_dir, merge_shards=cfg.merge_shards
            )
            headers_a = apply_column_mapping(con, "src_raw", headers_a, cfg.col_map)
        with phase("load target"):
            headers_b, count_b_initial = ingest_inputs_to_duckdb(
                con, cfg.path_b, "tgt_raw", cfg.key_columns, spill_dir, merge_shards=cfg.merge_shards
            )

        set_a, set_b = set(headers_a), set(headers_b)
        ignore_set = set(cfg.ignore_columns)
        include_set = set(cfg.include_columns)
        user_key_set = set(cfg.key_columns)

        # 2. Vectorized Normalization
        with phase("vectorized normalization"):
            materialize_normalized_table(con, "src_raw", "src_norm", headers_a, cfg.key_columns, cfg)
            materialize_normalized_table(con, "tgt_raw", "tgt_norm", headers_b, cfg.key_columns, cfg)
            con.execute("DROP TABLE src_raw")
            con.execute("DROP TABLE tgt_raw")

        # 3. Primary Keys
        if cfg.key_columns:
            keys = list(cfg.key_columns)
            print(f"\n🔑 Using User-Defined Primary Key(s) / UID(s): {keys}", flush=True)
            for k in keys:
                if k not in set_a or k not in set_b:
                    print("\n❌ HEADER MISMATCH DETECTED!", flush=True)
                    raise KeyError(f"Key '{k}' missing from dataset headers.")
        else:
            common_pk_candidates = [
                c for c in headers_a
                if c in set_b and not is_column_ignored(c, ignore_set, cfg.ignore_patterns, include_set, user_key_set)
            ]
            with phase("primary-key detection"):
                keys, _ = detect_primary_keys_duckdb(
                    con, "src_norm", "tgt_norm", common_pk_candidates, count_a_initial, count_b_initial
                )
            for k in keys:
                k_expr = build_norm_expr(k, is_key=True, cfg=cfg)
                con.execute(f"UPDATE src_norm SET {qident(k)} = {k_expr}")
                con.execute(f"UPDATE tgt_norm SET {qident(k)} = {k_expr}")

        key_set = set(keys)
        val_cols = [
            c for c in headers_a
            if c in set_b and c not in key_set
            and not is_column_ignored(c, ignore_set, cfg.ignore_patterns, include_set, key_set)
        ]
        only_src_cols = [
            c for c in headers_a
            if c not in set_b and c not in key_set
            and not is_column_ignored(c, ignore_set, cfg.ignore_patterns, include_set, key_set)
        ]
        only_tgt_cols = [
            c for c in headers_b
            if c not in set_a and c not in key_set
            and not is_column_ignored(c, ignore_set, cfg.ignore_patterns, include_set, key_set)
        ]
        if only_src_cols or only_tgt_cols:
            print("\n⚠️ Schema drift - columns present in only one file are NOT compared:", flush=True)
            if only_src_cols:
                print(f"   ↳ Only in Source: {only_src_cols}", flush=True)
            if only_tgt_cols:
                print(f"   ↳ Only in Target: {only_tgt_cols}", flush=True)

        # 4. Reconcile & Control Totals
        print("\nMerging datasets on primary keys...", flush=True)
        print("Executing column-by-column comparison...", flush=True)
        with phase("align + compare"):
            rc = reconcile_duckdb(
                con, "src_norm", "tgt_norm", keys, val_cols, count_a_initial, count_b_initial, cfg
            )
        print(f"   ↳ Source/Target key match rate: {rc.key_match_rate_pct:.2f}%", flush=True)

        if rc.dup_a_count or rc.dup_b_count:
            print("\n⚠️ WARNING: Found duplicate primary key combinations!", flush=True)
            if rc.dup_a_count:
                print(f"   ↳ File A: {rc.dup_a_count:,} duplicate rows isolated.", flush=True)
            if rc.dup_b_count:
                print(f"   ↳ File B: {rc.dup_b_count:,} duplicate rows isolated.", flush=True)

        with phase("control-total aggregates"):
            aggregates = compute_column_aggregates(con, "src_norm", "tgt_norm", val_cols)

        unique_keys_evaluated = rc.count_matched + rc.count_value_mismatch + rc.count_only_src + rc.count_only_tgt
        total_discrepancies = (
            rc.count_value_mismatch + rc.count_only_src + rc.count_only_tgt + rc.dup_a_count + rc.dup_b_count
        )
        overall_match_rate_pct = (
            (rc.count_matched / unique_keys_evaluated * 100.0) if unique_keys_evaluated else 100.0
        )
        mismatch_rate_pct = 100.0 - overall_match_rate_pct

        print(
            f"📊 Overall Unique-Key Match Rate: {overall_match_rate_pct:.2f}% "
            f"({rc.count_matched:,} / {unique_keys_evaluated:,} matched)",
            flush=True,
        )

        # 5. Diff Export + Excel + JSON
        export_target = cfg.export_diffs
        if export_target and os.path.isdir(export_target):
            export_target = os.path.join(export_target, f"{src_file_base}_full_diffs.parquet")
        if export_target and total_discrepancies > 0:
            with phase("export full diffs"):
                export_all_diffs(con, export_target, "src_norm", "tgt_norm", keys, val_cols)

        counts = {
            "VALUE_MISMATCH": rc.count_value_mismatch,
            "ONLY_IN_SRC": rc.count_only_src,
            "ONLY_IN_TGT": rc.count_only_tgt,
            "DUPLICATE_IN_SOURCE_A": rc.dup_a_count,
            "DUPLICATE_IN_TARGET_B": rc.dup_b_count,
        }
        take = plan_sample(counts, rc.count_matched, cfg, version_dir)
        sample_rows = collect_excel_sample(con, "src_norm", "tgt_norm", keys, val_cols, take)

        end_dt = dt.datetime.now()
        end_timestamp = end_dt.strftime("%Y-%m-%d %H:%M:%S")
        start_timestamp = start_time.strftime("%Y-%m-%d %H:%M:%S")
        tol_desc = (
            f"abs_tol={cfg.abs_tol}, rel_tol={cfg.rel_tol}"
            if (cfg.abs_tol or cfg.rel_tol or cfg.col_tolerances)
            else "Exact (0 tolerance)"
        )

        summary_rows = [
            ["Reconciliation Summary", ""],
            ["Feed Name", feed_name],
            ["Validation Start Timestamp", start_timestamp],
            ["Validation End Timestamp", end_timestamp],
            ["Execution Engine", f"DuckDB v{duckdb.__version__}"],
            ["", ""],
            ["Source Input", src_file_name],
            ["Target Input", tgt_file_name],
            ["Primary Key / UID Column(s)", ", ".join(keys)],
            ["Duplicate Handling Mode", cfg.dup_mode],
            ["Numeric Tolerance", tol_desc],
            ["", ""],
            ["Total Rows - Source File A", count_a_initial],
            ["Total Rows - Target File B", count_b_initial],
            ["Key Match Rate", f"{rc.key_match_rate_pct:.2f}%"],
            ["Overall Unique-Key Match Rate", f"{overall_match_rate_pct:.2f}%"],
            ["", ""],
            ["Unique Keys Evaluated", unique_keys_evaluated],
            ["   ↳ Matched Records", rc.count_matched],
            ["   ↳ Value Mismatches", rc.count_value_mismatch],
            ["   ↳ Missing in Target (Only in Src)", rc.count_only_src],
            ["   ↳ Missing in Source (Only in Tgt)", rc.count_only_tgt],
            ["Duplicate Rows Isolated (Total)", rc.dup_a_count + rc.dup_b_count],
            ["   ↳ Duplicates in Source File A", rc.dup_a_count],
            ["   ↳ Duplicates in Target File B", rc.dup_b_count],
            ["Total Discrepancies", total_discrepancies],
        ]

        n_pairs = max(rc.count_matched + rc.count_value_mismatch, 1)
        sorted_mismatches = sorted(rc.col_counts.items(), key=lambda kv: kv[1], reverse=True)
        profile = []
        for c, cnt in sorted_mismatches:
            ex_keys, ex_src, ex_tgt = rc.col_examples[c]
            profile.append((c, cnt, f"{cnt / n_pairs * 100:.2f}%", ", ".join(ex_keys), ex_src, ex_tgt))

        top_cols_str = ", ".join(f"{c} ({cnt:,})" for c, cnt in sorted_mismatches[:5])

        excel_filename = f"{src_file_base}_Reconciliation_Report.xlsx"
        excel_path = os.path.join(version_dir, excel_filename)
        print(f"Formatting {len(sample_rows):,} rows into Excel ({excel_filename})...", flush=True)
        with phase("write Excel"):
            write_excel_report(
                excel_path,
                summary=summary_rows,
                keys=keys,
                val_cols=val_cols,
                rows=sample_rows,
                profile=profile,
                aggregates=aggregates,
                only_src_cols=only_src_cols,
                only_tgt_cols=only_tgt_cols,
                cfg=cfg,
            )

        elapsed = time.perf_counter() - t_total
        passed = (total_discrepancies == 0) or (mismatch_rate_pct <= cfg.max_mismatch_pct)
        status_str = "PASS" if passed else "FAIL"
        summary_json_path = os.path.join(version_dir, f"{src_file_base}_summary.json")

        write_json_file(
            summary_json_path,
            {
                "feed_name": feed_name,
                "status": status_str,
                "start_timestamp": start_timestamp,
                "end_timestamp": end_timestamp,
                "elapsed_seconds": round(elapsed, 3),
                "source_file": cfg.path_a,
                "target_file": cfg.path_b,
                "keys": list(keys),
                "compared_columns": list(val_cols),
                "schema_drift": {"only_in_source": only_src_cols, "only_in_target": only_tgt_cols},
                "metrics": {
                    "source_rows": count_a_initial,
                    "target_rows": count_b_initial,
                    "unique_keys_evaluated": unique_keys_evaluated,
                    "matched": rc.count_matched,
                    "value_mismatch": rc.count_value_mismatch,
                    "only_in_src": rc.count_only_src,
                    "only_in_tgt": rc.count_only_tgt,
                    "duplicates_src": rc.dup_a_count,
                    "duplicates_tgt": rc.dup_b_count,
                    "total_discrepancies": total_discrepancies,
                    "key_match_rate_pct": round(rc.key_match_rate_pct, 4),
                    "overall_match_rate_pct": round(overall_match_rate_pct, 4),
                },
                "column_mismatches": rc.col_counts,
                "artifacts": {
                    "excel_report": excel_path,
                    "summary_json": summary_json_path,
                    "execution_log": log_path,
                    "full_diffs_export": export_target,
                },
            },
        )

        print(f" Saved Excel: {excel_path}", flush=True)
        print(f" Saved JSON Summary: {summary_json_path}", flush=True)
        print(f"\n✅ Completed [{status_str}] in {elapsed:.2f}s -> {version_dir}", flush=True)

        return PairRunResult(
            index=pair_index,
            feed_name=feed_name,
            status=status_str,
            exit_code=0 if passed else 2,
            source_file=cfg.path_a,
            target_file=cfg.path_b,
            keys=list(keys),
            source_rows=count_a_initial,
            target_rows=count_b_initial,
            unique_keys_evaluated=unique_keys_evaluated,
            matched=rc.count_matched,
            value_mismatch=rc.count_value_mismatch,
            only_in_src=rc.count_only_src,
            only_in_tgt=rc.count_only_tgt,
            duplicates_src=rc.dup_a_count,
            duplicates_tgt=rc.dup_b_count,
            total_discrepancies=total_discrepancies,
            key_match_rate_pct=rc.key_match_rate_pct,
            overall_match_rate_pct=overall_match_rate_pct,
            schema_drift_count=len(only_src_cols) + len(only_tgt_cols),
            top_mismatched_cols=top_cols_str,
            elapsed_seconds=elapsed,
            excel_report=excel_path,
            summary_json=summary_json_path,
            log_path=log_path,
        )
    finally:
        con.close()
        shutil.rmtree(spill_dir, ignore_errors=True)


def _parallel_pair_worker(args: Tuple[Config, int, str]) -> PairRunResult:
    """Top-level picklable worker entry point for Windows ProcessPoolExecutor."""
    job_cfg, idx, pair_dir = args
    return execute_single_pair(job_cfg, pair_index=idx, explicit_out_dir=pair_dir, quiet_console=True)


def run_bulk_batch(
    base_cfg: Config,
    jobs: Sequence[Config],
    unpaired_src: Sequence[str] = (),
    unpaired_tgt: Sequence[str] = (),
    source_desc: str = "",
    target_desc: str = "",
) -> int:
    """Run N Source-vs-Target pairs and produce Master_Batch_Summary.xlsx + batch_summary.json."""
    batch_start = dt.datetime.now()
    t0 = time.perf_counter()

    _, batch_dir = get_next_version_dir(base_cfg.output_dir, "Batch_Reconciliation")
    os.makedirs(batch_dir, exist_ok=True)
    batch_log = os.path.join(batch_dir, "Batch_Execution.log")

    with tee_stdout(batch_log):
        bar = "#" * 78
        print(bar, flush=True)
        print(f" BULK RECONCILIATION STARTED: {batch_start.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
        print(f" Total Paired Feeds: {len(jobs)} | Parallel Workers: {base_cfg.parallel_jobs}", flush=True)
        if unpaired_src or unpaired_tgt:
            print(f" ⚠️ Unpaired Files: Source={len(unpaired_src)}, Target={len(unpaired_tgt)}", flush=True)
        print(f" Batch Output Folder: {batch_dir}", flush=True)
        print(f"{bar}\n", flush=True)

        for idx, j in enumerate(jobs, 1):
            print(f"  [{idx:02d}/{len(jobs):02d}] {j.feed_name}: {os.path.basename(j.path_a)}  <-->  {os.path.basename(j.path_b)}", flush=True)
        print("", flush=True)

        # Prepare per-pair output subdirectories & thread allocation
        worker_count = max(1, min(int(base_cfg.parallel_jobs), max(len(jobs), 1)))
        auto_threads = max(1, (os.cpu_count() or 4) // worker_count) if (worker_count > 1 and base_cfg.threads == 0) else base_cfg.threads

        prepared: List[Tuple[Config, int, str]] = []
        for idx, j in enumerate(jobs, 1):
            safe_feed = re.sub(r"[^\w.-]+", "_", j.feed_name or f"Feed_{idx}").strip("_")
            pair_dir = os.path.join(batch_dir, f"{idx:02d}_{safe_feed}")
            adj_cfg = replace(j, threads=auto_threads)
            prepared.append((adj_cfg, idx, pair_dir))

        results: List[PairRunResult] = []
        if worker_count == 1:
            for job_cfg, idx, pair_dir in prepared:
                print(f"\n>>> Running Pair [{idx}/{len(jobs)}]: {job_cfg.feed_name} <<<", flush=True)
                res = execute_single_pair(job_cfg, pair_index=idx, explicit_out_dir=pair_dir, quiet_console=False)
                results.append(res)
        else:
            print(f"Executing {len(prepared)} pairs across {worker_count} parallel workers...\n", flush=True)
            with concurrent.futures.ProcessPoolExecutor(max_workers=worker_count) as pool:
                future_map = {pool.submit(_parallel_pair_worker, item): item for item in prepared}
                for fut in concurrent.futures.as_completed(future_map):
                    res = fut.result()
                    results.append(res)
                    badge = "✅ PASS" if res.status == "PASS" else ("⚠️ FAIL" if res.status == "FAIL" else "❌ ERROR")
                    print(
                        f"  [{res.index:02d}/{len(jobs):02d}] {badge} | {res.feed_name} | "
                        f"Match: {res.overall_match_rate_pct:.2f}% | Discrepancies: {res.total_discrepancies:,} | "
                        f"{res.elapsed_seconds:.2f}s",
                        flush=True,
                    )
            results.sort(key=lambda r: r.index)

        elapsed_batch = time.perf_counter() - t0
        end_ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        start_ts = batch_start.strftime("%Y-%m-%d %H:%M:%S")

        n_pass = sum(1 for r in results if r.status == "PASS")
        n_fail = sum(1 for r in results if r.status == "FAIL")
        n_err = sum(1 for r in results if r.status == "ERROR")
        n_unpaired = len(unpaired_src) + len(unpaired_tgt)

        tot_src_rows = sum(r.source_rows for r in results)
        tot_tgt_rows = sum(r.target_rows for r in results)
        tot_matched = sum(r.matched for r in results)
        tot_discrep = sum(r.total_discrepancies for r in results)

        batch_status = "PASS" if (n_fail == 0 and n_err == 0 and n_unpaired == 0 and len(results) > 0) else "FAIL"

        overview_rows = [
            ["Bulk Reconciliation Executive Summary", ""],
            ["Batch Overall Status", batch_status],
            ["Batch Start Timestamp", start_ts],
            ["Batch End Timestamp", end_ts],
            ["Total Elapsed Seconds", f"{elapsed_batch:.2f}s"],
            ["Execution Engine", f"DuckDB v{duckdb.__version__} ({worker_count} worker(s))"],
            ["", ""],
            ["Source Input", source_desc],
            ["Target Input", target_desc],
            ["Total File Pairs Evaluated", len(results)],
            ["   ↳ Passed Pairs", n_pass],
            ["   ↳ Failed Pairs (Discrepancies)", n_fail],
            ["   ↳ Error Pairs (Runtime/Schema)", n_err],
            ["Unpaired / Orphan Files", n_unpaired],
            ["   ↳ Unpaired in Source", len(unpaired_src)],
            ["   ↳ Unpaired in Target", len(unpaired_tgt)],
            ["", ""],
            ["Aggregate Source Rows (All Pairs)", tot_src_rows],
            ["Aggregate Target Rows (All Pairs)", tot_tgt_rows],
            ["Aggregate Matched Unique Keys", tot_matched],
            ["Aggregate Discrepancies", tot_discrep],
        ]

        master_excel = os.path.join(batch_dir, "Master_Batch_Summary.xlsx")
        write_master_batch_excel(
            master_excel,
            batch_overview=overview_rows,
            results=results,
            unpaired_src=unpaired_src,
            unpaired_tgt=unpaired_tgt,
        )

        batch_json = os.path.join(batch_dir, "batch_summary.json")
        write_json_file(
            batch_json,
            {
                "batch_status": batch_status,
                "start_timestamp": start_ts,
                "end_timestamp": end_ts,
                "elapsed_seconds": round(elapsed_batch, 3),
                "counts": {
                    "total_pairs": len(results),
                    "passed": n_pass,
                    "failed": n_fail,
                    "errors": n_err,
                    "unpaired_source": len(unpaired_src),
                    "unpaired_target": len(unpaired_tgt),
                },
                "unpaired_files": {"source": list(unpaired_src), "target": list(unpaired_tgt)},
                "pairs": [r.__dict__ for r in results],
                "artifacts": {
                    "master_excel": master_excel,
                    "batch_json": batch_json,
                    "batch_log": batch_log,
                },
            },
        )

        print(f"\n{bar}", flush=True)
        print(f" BULK SUMMARY: {n_pass} Passed | {n_fail} Failed | {n_err} Errors | {n_unpaired} Unpaired", flush=True)
        print(f" 📊 Master Excel Scorecard: {master_excel}", flush=True)
        print(f" 📄 Batch JSON Summary:     {batch_json}", flush=True)
        print(f" ⏱  Total Batch Elapsed:   {elapsed_batch:.2f}s", flush=True)
        print(bar, flush=True)

        if n_err > 0 or len(results) == 0:
            return 1
        if n_fail > 0 or n_unpaired > 0:
            return 2
        return 0


def run(cfg: Config) -> int:
    """Top-level router: dispatches Manifest Bulk, Job-List Bulk, Folder-to-Folder Bulk, Shard-Merge, or Single-Pair."""
    # 1. Manifest CSV / YAML / JSON
    if cfg.manifest_path:
        jobs = load_manifest_jobs(cfg.manifest_path, cfg)
        return run_bulk_batch(cfg, jobs, source_desc=f"Manifest: {cfg.manifest_path}", target_desc="Per manifest row")

    # 2. Explicit batch_jobs list (from YAML config or DEFAULT_BATCH_JOBS)
    if cfg.batch_jobs:
        jobs = build_configs_from_dict_list(cfg.batch_jobs, cfg)
        return run_bulk_batch(cfg, jobs, source_desc="Configured batch_jobs list", target_desc="Configured batch_jobs list")

    # 3. Both inputs are directories (and NOT --merge-shards) -> Smart Folder-to-Folder Bulk Pairing
    if os.path.isdir(cfg.path_a) and os.path.isdir(cfg.path_b) and not cfg.merge_shards:
        pairs, unpaired_s, unpaired_t = pair_directory_files(cfg.path_a, cfg.path_b, cfg.pair_prefixes)
        jobs = [
            replace(cfg, path_a=src_p, path_b=tgt_p, feed_name=feed)
            for feed, src_p, tgt_p in pairs
        ]
        return run_bulk_batch(
            cfg, jobs,
            unpaired_src=unpaired_s, unpaired_tgt=unpaired_t,
            source_desc=os.path.abspath(cfg.path_a), target_desc=os.path.abspath(cfg.path_b),
        )

    # 4. Single-Pair (or Multi-Shard Merged Single Dataset when --merge-shards is set)
    res = execute_single_pair(cfg)
    return res.exit_code


# ==========================================================================
# 8. CLI & CONFIG LOADER
# ==========================================================================
def _csv_list(s: Optional[str]) -> Optional[List[str]]:
    return None if s is None else [x for x in (p.strip() for p in s.split(",")) if x]


def _load_job_file(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        if path.lower().endswith(".json"):
            return json.load(f)
        try:
            import yaml
            return yaml.safe_load(f) or {}
        except ImportError as exc:
            raise ImportError("YAML config files require PyYAML: pip install pyyaml") from exc


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Single, Bulk Folder, Manifest & Multi-Shard File Reconciliation Engine (DuckDB)."
    )
    ap.add_argument("--config", help="optional YAML or JSON job configuration file")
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
    ap.add_argument("--normalize-booleans", action="store_true", help="normalize Y/N, true/false, yes/no")
    ap.add_argument("--case-sensitive", action="store_true", help="preserve text case during comparison")
    ap.add_argument("--no-trim", action="store_true", help="do not trim leading/trailing whitespace")
    ap.add_argument("--dup-mode", choices=("first", "multiset", "error"), help="duplicate key policy")
    ap.add_argument("--export-diffs", help="file path (or directory in bulk mode) to export 100%% of discrepancies")
    ap.add_argument("--max-sample", type=int, help="max mismatch rows in Excel")
    ap.add_argument("--matched-sample", type=int, help="matched rows when files are identical")
    ap.add_argument("--max-mismatch-pct", type=float, help="allow up to N%% mismatches before returning exit code 2")
    ap.add_argument("--memory-limit", help="DuckDB memory cap per worker (default: '4GB')")
    ap.add_argument("--threads", type=int, help="DuckDB threads per worker (default: 0 = auto)")
    ap.add_argument("--merge-shards", action="store_true", help="union multiple shard files into 1 logical dataset")
    ap.add_argument("--parallel-jobs", type=int, help="number of file pairs to validate in parallel (default: 1)")
    ap.add_argument("--pair-prefixes", help="comma-separated filename prefixes to strip during folder pairing (e.g. 'APT_,TGT_')")
    a = ap.parse_args(argv)

    raw_cfg: Dict[str, Any] = {}
    if a.config:
        raw_cfg.update(_load_job_file(a.config))

    cfg = Config(
        path_a=a.src or raw_cfg.get("src", DEFAULT_PATH_A),
        path_b=a.tgt or raw_cfg.get("tgt", DEFAULT_PATH_B),
        output_dir=a.out or raw_cfg.get("out", DEFAULT_OUTPUT_DIR),
        key_columns=_csv_list(a.keys) if a.keys is not None else raw_cfg.get("keys", list(DEFAULT_KEY_COLUMNS)),
        ignore_columns=_csv_list(a.ignore) if a.ignore is not None else raw_cfg.get("ignore", list(DEFAULT_IGNORE_COLUMNS)),
        ignore_patterns=_csv_list(a.ignore_pattern) if a.ignore_pattern is not None else raw_cfg.get("ignore_patterns", []),
        include_columns=_csv_list(a.include_cols) if a.include_cols is not None else raw_cfg.get("include_columns", []),
        col_map=_parse_col_map_flexible(a.col_map) if a.col_map is not None else raw_cfg.get("col_map", {}),
        max_sample_rows=a.max_sample if a.max_sample is not None else raw_cfg.get("max_sample", MAX_EXCEL_SAMPLE_ROWS),
        matched_sample_rows=a.matched_sample if a.matched_sample is not None else raw_cfg.get("matched_sample", MATCHED_SAMPLE_ROWS),
        abs_tol=a.abs_tol if a.abs_tol is not None else float(raw_cfg.get("abs_tol", 0.0)),
        rel_tol=a.rel_tol if a.rel_tol is not None else float(raw_cfg.get("rel_tol", 0.0)),
        col_tolerances=raw_cfg.get("col_tolerances", {}),
        normalize_dates=a.normalize_dates or bool(raw_cfg.get("normalize_dates", False)),
        normalize_booleans=a.normalize_booleans or bool(raw_cfg.get("normalize_booleans", False)),
        case_sensitive=a.case_sensitive or bool(raw_cfg.get("case_sensitive", False)),
        no_trim=a.no_trim or bool(raw_cfg.get("no_trim", False)),
        dup_mode=a.dup_mode or raw_cfg.get("dup_mode", "first"),
        export_diffs=a.export_diffs or raw_cfg.get("export_diffs"),
        max_mismatch_pct=a.max_mismatch_pct if a.max_mismatch_pct is not None else float(raw_cfg.get("max_mismatch_pct", 0.0)),
        memory_limit=a.memory_limit or raw_cfg.get("memory_limit", "4GB"),
        threads=a.threads if a.threads is not None else int(raw_cfg.get("threads", 0)),
        merge_shards=a.merge_shards or bool(raw_cfg.get("merge_shards", False)),
        parallel_jobs=a.parallel_jobs if a.parallel_jobs is not None else int(raw_cfg.get("parallel_jobs", 1)),
        pair_prefixes=_csv_list(a.pair_prefixes) if a.pair_prefixes is not None else raw_cfg.get("pair_prefixes", []),
        manifest_path=a.manifest or raw_cfg.get("manifest"),
        batch_jobs=raw_cfg.get("jobs", list(DEFAULT_BATCH_JOBS)),
    )
    return run(cfg)


if __name__ == "__main__":
    sys.exit(main())