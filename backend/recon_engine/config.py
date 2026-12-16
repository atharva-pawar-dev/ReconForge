"""Validated reconciliation job configuration and defaults."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .models import ConfigurationError

DEFAULT_PATH_A = os.environ.get("RECONFORGE_DEFAULT_SRC", "")
DEFAULT_PATH_B = os.environ.get("RECONFORGE_DEFAULT_TGT", "")
DEFAULT_OUTPUT_DIR = os.environ.get(
    "RECONFORGE_DEFAULT_OUT",
    os.path.join(os.getcwd(), "runs", "cli_outputs"),
)

DEFAULT_BATCH_JOBS: List[Dict[str, Any]] = []
DEFAULT_KEY_COLUMNS: List[str] = []
DEFAULT_IGNORE_COLUMNS: List[str] = []

MAX_EXCEL_SAMPLE_ROWS = 100
MATCHED_SAMPLE_ROWS = 20

PK_CANDIDATE_POOL = 24
PK_MAX_COMBO = 6
COL_COMPARE_BATCH = 25

SUPPORTED_DATA_EXTS = {
    ".psv", ".csv", ".tsv", ".txt", ".dat", ".file",
    ".parquet", ".pq", ".jsonl", ".ndjson", ".json", ".xlsx", ".xls",
}
COMPRESSION_EXTS = (".gz", ".zst", ".zstd")
DEFAULT_KNOWN_PREFIXES = (
    "apt_", "src_", "tgt_", "source_", "target_", "raw_", "stg_", "stage_", "ods_", "dw_",
)

_MEM_LIMIT_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|TB|KIB|MIB|GIB|TIB)\s*$", re.IGNORECASE)
_MEM_UNITS: Dict[str, int] = {
    "B": 1,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "TB": 1000**4,
    "KIB": 1024,
    "MIB": 1024**2,
    "GIB": 1024**3,
    "TIB": 1024**4,
}


def parse_memory_limit_bytes(mem_str: str) -> int:
    """Parse DuckDB memory limit string (e.g. '4GB', '512MB') into bytes."""
    m = _MEM_LIMIT_RE.match(str(mem_str or ""))
    if not m:
        raise ConfigurationError(
            f"Invalid memory_limit={mem_str!r}; expected a positive size with unit such as '512MB' or '4GB'."
        )
    val = float(m.group(1))
    unit = m.group(2).upper()
    if val <= 0 or not math.isfinite(val):
        raise ConfigurationError(f"memory_limit must be > 0; got {mem_str!r}.")
    bytes_val = int(val * _MEM_UNITS[unit])
    if bytes_val < 128 * 1024 * 1024:
        raise ConfigurationError(f"memory_limit={mem_str!r} is too small (minimum 128MB).")
    return bytes_val


def format_memory_limit_bytes(num_bytes: int) -> str:
    mb = max(128, num_bytes // (1024 * 1024))
    return f"{mb}MB"


def get_system_memory_budget_bytes() -> int:
    """Return a conservative process/DuckDB memory budget (~65% of host RAM, fallback 6GB)."""
    env_budget = os.environ.get("RECONFORGE_TOTAL_MEMORY_BUDGET")
    if env_budget:
        return parse_memory_limit_bytes(env_budget)
    try:
        import psutil
        total = int(psutil.virtual_memory().total)
        return max(512 * 1024 * 1024, int(total * 0.65))
    except Exception:
        return 6 * 1024 * 1024 * 1024


def split_multi_token(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, (list, tuple)):
        return [str(x).strip() for x in val if str(x).strip()]
    s = str(val).strip()
    if not s:
        return []
    return [p.strip() for p in re.split(r"[|,;]", s) if p.strip()]


def parse_col_map_flexible(val: Any) -> Dict[str, str]:
    if not val:
        return {}
    if isinstance(val, dict):
        out: Dict[str, str] = {}
        for k, v in val.items():
            sk, sv = str(k).strip().upper(), str(v).strip().upper()
            if not sk or not sv:
                raise ConfigurationError(f"Invalid empty column map entry: {k!r} -> {v!r}")
            out[sk] = sv
        return out
    out = {}
    for pair in split_multi_token(val):
        if ":" not in pair:
            raise ConfigurationError(f"Invalid col_map entry {pair!r}; expected SRC_COL:TGT_COL")
        s_c, t_c = pair.split(":", 1)
        sk, sv = s_c.strip().upper(), t_c.strip().upper()
        if not sk or not sv:
            raise ConfigurationError(f"Invalid col_map entry {pair!r}; expected non-empty SRC_COL:TGT_COL")
        if sk in out and out[sk] != sv:
            raise ConfigurationError(f"Conflicting column mapping for source column {sk!r}.")
        out[sk] = sv
    return out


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
    environment_aliases: List[str] = field(default_factory=list)
    manifest_path: Optional[str] = None
    batch_jobs: List[Dict[str, Any]] = field(default_factory=lambda: list(DEFAULT_BATCH_JOBS))

    # Extended v2.0 options (all defaulted for full backward compatibility)
    date_order: str = "MDY"          # "MDY" | "DMY" | "ISO_ONLY"
    bool_allow_tf: bool = True
    bool_allow_numeric: bool = False
    treat_nan_as_null: bool = True
    null_tokens: Tuple[str, ...] = ("", "null", "none", "nan")
    short_row_policy: str = "pad"    # "pad" | "quarantine" | "error"
    header_override_src: Optional[bool] = None
    header_override_tgt: Optional[bool] = None
    delimiter_override_src: Optional[str] = None
    delimiter_override_tgt: Optional[str] = None
    allow_key_ignore_override: bool = False
    require_reliable_pk: bool = True
    pk_large_table_threshold: int = 2_000_000
    pk_sample_size: int = 1_000_000
    approx_distinct_threshold: int = 5_000_000
    pii_mask_enabled: bool = False
    pii_mask_columns: List[str] = field(default_factory=list)
    total_memory_budget_bytes: Optional[int] = None
    persist_diff_db: bool = True
    generate_html_certificate: bool = True

    def __post_init__(self) -> None:
        self.key_columns = [str(k).strip().upper() for k in self.key_columns if str(k).strip()]
        self.ignore_columns = [str(i).strip().upper() for i in self.ignore_columns if str(i).strip()]
        self.ignore_patterns = [str(p).strip().upper() for p in self.ignore_patterns if str(p).strip()]
        self.include_columns = [str(c).strip().upper() for c in self.include_columns if str(c).strip()]
        self.pair_prefixes = [str(p).strip().lower() for p in self.pair_prefixes if str(p).strip()]
        self.environment_aliases = [str(e).strip().lower() for e in self.environment_aliases if str(e).strip()]
        self.pii_mask_columns = [str(c).strip().upper() for c in self.pii_mask_columns if str(c).strip()]

        if isinstance(self.col_map, str):
            self.col_map = parse_col_map_flexible(self.col_map)
        else:
            self.col_map = {
                str(k).strip().upper(): str(v).strip().upper()
                for k, v in (self.col_map or {}).items()
                if str(k).strip() and str(v).strip()
            }

        normalized_col_tols: Dict[str, Dict[str, float]] = {}
        for k, v in (self.col_tolerances or {}).items():
            ck = str(k).strip().upper()
            if not ck:
                continue
            if not isinstance(v, dict):
                raise ConfigurationError(f"col_tolerances[{ck!r}] must be a dict with abs_tol/rel_tol.")
            c_abs = float(v.get("abs_tol", self.abs_tol))
            c_rel = float(v.get("rel_tol", self.rel_tol))
            if c_abs < 0 or not math.isfinite(c_abs):
                raise ConfigurationError(f"Negative or non-finite abs_tol for column {ck!r}: {c_abs}")
            if c_rel < 0 or not math.isfinite(c_rel):
                raise ConfigurationError(f"Negative or non-finite rel_tol for column {ck!r}: {c_rel}")
            normalized_col_tols[ck] = {"abs_tol": c_abs, "rel_tol": c_rel}
        self.col_tolerances = normalized_col_tols

        self.dup_mode = str(self.dup_mode).strip().lower()
        if self.dup_mode not in ("first", "multiset", "error"):
            raise ConfigurationError(
                f"Invalid dup_mode={self.dup_mode!r}; expected 'first', 'multiset', or 'error'."
            )

        self.date_order = str(self.date_order).strip().upper()
        if self.date_order not in ("MDY", "DMY", "ISO_ONLY"):
            raise ConfigurationError(
                f"Invalid date_order={self.date_order!r}; expected 'MDY', 'DMY', or 'ISO_ONLY'."
            )

        self.short_row_policy = str(self.short_row_policy).strip().lower()
        if self.short_row_policy not in ("pad", "quarantine", "error"):
            raise ConfigurationError(
                f"Invalid short_row_policy={self.short_row_policy!r}; expected 'pad', 'quarantine', or 'error'."
            )

        self.abs_tol = float(self.abs_tol)
        self.rel_tol = float(self.rel_tol)
        if self.abs_tol < 0 or not math.isfinite(self.abs_tol):
            raise ConfigurationError(f"abs_tol must be >= 0 and finite; got {self.abs_tol}")
        if self.rel_tol < 0 or not math.isfinite(self.rel_tol):
            raise ConfigurationError(f"rel_tol must be >= 0 and finite; got {self.rel_tol}")

        self.max_mismatch_pct = float(self.max_mismatch_pct)
        if self.max_mismatch_pct < 0 or self.max_mismatch_pct > 100 or not math.isfinite(self.max_mismatch_pct):
            raise ConfigurationError(f"max_mismatch_pct must be between 0 and 100; got {self.max_mismatch_pct}")

        self.max_sample_rows = int(self.max_sample_rows)
        self.matched_sample_rows = int(self.matched_sample_rows)
        if self.max_sample_rows < 0 or self.matched_sample_rows < 0:
            raise ConfigurationError("max_sample_rows and matched_sample_rows must be >= 0.")

        self.parallel_jobs = int(self.parallel_jobs)
        if self.parallel_jobs < 1:
            raise ConfigurationError(f"parallel_jobs must be >= 1; got {self.parallel_jobs}")

        self.threads = int(self.threads)
        if self.threads < 0:
            raise ConfigurationError(f"threads must be >= 0; got {self.threads}")

        parse_memory_limit_bytes(self.memory_limit)

        base_tokens = ["", "null", "none"]
        if self.treat_nan_as_null:
            base_tokens.append("nan")
        self.null_tokens = tuple(base_tokens)

        # Validate col_map does not map two distinct source columns to the same target name directly
        seen_targets: Dict[str, str] = {}
        for src_c, tgt_c in self.col_map.items():
            if tgt_c in seen_targets and seen_targets[tgt_c] != src_c:
                raise ConfigurationError(
                    f"Column mapping collision: both {seen_targets[tgt_c]!r} and {src_c!r} map to {tgt_c!r}."
                )
            seen_targets[tgt_c] = src_c

    def fingerprint(self) -> str:
        """Compute deterministic SHA-256 fingerprint of comparison-affecting rules."""
        rule_payload = {
            "key_columns": self.key_columns,
            "ignore_columns": sorted(self.ignore_columns),
            "ignore_patterns": sorted(self.ignore_patterns),
            "include_columns": sorted(self.include_columns),
            "col_map": dict(sorted(self.col_map.items())),
            "abs_tol": self.abs_tol,
            "rel_tol": self.rel_tol,
            "col_tolerances": dict(sorted(self.col_tolerances.items())),
            "normalize_dates": self.normalize_dates,
            "date_order": self.date_order,
            "normalize_booleans": self.normalize_booleans,
            "bool_allow_tf": self.bool_allow_tf,
            "bool_allow_numeric": self.bool_allow_numeric,
            "case_sensitive": self.case_sensitive,
            "no_trim": self.no_trim,
            "treat_nan_as_null": self.treat_nan_as_null,
            "dup_mode": self.dup_mode,
            "short_row_policy": self.short_row_policy,
            "max_mismatch_pct": self.max_mismatch_pct,
            "merge_shards": self.merge_shards,
            "pii_mask_enabled": self.pii_mask_enabled,
            "pii_mask_columns": sorted(self.pii_mask_columns),
        }
        canonical = json.dumps(rule_payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_snapshot_dict(self) -> Dict[str, Any]:
        return {
            "path_a": self.path_a,
            "path_b": self.path_b,
            "output_dir": self.output_dir,
            "feed_name": self.feed_name,
            "key_columns": list(self.key_columns),
            "ignore_columns": list(self.ignore_columns),
            "ignore_patterns": list(self.ignore_patterns),
            "include_columns": list(self.include_columns),
            "col_map": dict(self.col_map),
            "max_sample_rows": self.max_sample_rows,
            "matched_sample_rows": self.matched_sample_rows,
            "abs_tol": self.abs_tol,
            "rel_tol": self.rel_tol,
            "col_tolerances": dict(self.col_tolerances),
            "normalize_dates": self.normalize_dates,
            "date_order": self.date_order,
            "normalize_booleans": self.normalize_booleans,
            "bool_allow_tf": self.bool_allow_tf,
            "bool_allow_numeric": self.bool_allow_numeric,
            "case_sensitive": self.case_sensitive,
            "no_trim": self.no_trim,
            "treat_nan_as_null": self.treat_nan_as_null,
            "dup_mode": self.dup_mode,
            "short_row_policy": self.short_row_policy,
            "export_diffs": self.export_diffs,
            "max_mismatch_pct": self.max_mismatch_pct,
            "memory_limit": self.memory_limit,
            "threads": self.threads,
            "merge_shards": self.merge_shards,
            "parallel_jobs": self.parallel_jobs,
            "pair_prefixes": list(self.pair_prefixes),
            "environment_aliases": list(self.environment_aliases),
            "manifest_path": self.manifest_path,
            "pii_mask_enabled": self.pii_mask_enabled,
            "pii_mask_columns": list(self.pii_mask_columns),
            "persist_diff_db": self.persist_diff_db,
            "generate_html_certificate": self.generate_html_certificate,
            "config_fingerprint": self.fingerprint(),
        }
