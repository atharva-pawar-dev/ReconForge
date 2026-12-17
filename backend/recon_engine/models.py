"""Domain models, exceptions, and result contracts for ReconForge."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

ENGINE_VERSION = "2.0.0"
SUMMARY_SCHEMA_VERSION = "2.0"

STATUS_ORDER: Tuple[str, ...] = (
    "VALUE_MISMATCH",
    "ONLY_IN_SRC",
    "ONLY_IN_TGT",
    "DUPLICATE_IN_SOURCE_A",
    "DUPLICATE_IN_TARGET_B",
)

EXTENDED_STATUS_ORDER: Tuple[str, ...] = STATUS_ORDER + (
    "INVALID_KEY_IN_SOURCE_A",
    "INVALID_KEY_IN_TARGET_B",
)


class ReconEngineError(RuntimeError):
    """Base runtime error for ReconForge engine failures."""


class ConfigurationError(ValueError):
    """Raised when configuration, column mapping, or CLI arguments are invalid."""


class ManifestValidationError(ConfigurationError):
    """Raised when one or more manifest rows fail validation before execution."""

    def __init__(self, errors: List[str]):
        self.errors = list(errors)
        joined = "; ".join(errors)
        super().__init__(f"Manifest validation failed ({len(errors)} error(s)): {joined}")


class DuplicateKeyError(ReconEngineError):
    """Raised when --dup-mode error encounters duplicate primary keys."""

    def __init__(self, message: str, duplicates_src: int = 0, duplicates_tgt: int = 0):
        super().__init__(message)
        self.duplicates_src = duplicates_src
        self.duplicates_tgt = duplicates_tgt


class KeyReviewRequiredError(ReconEngineError):
    """Raised when Auto-PK cannot certify a reliable key without user review."""

    def __init__(self, message: str, candidates: Optional[List[Dict[str, Any]]] = None):
        super().__init__(message)
        self.candidates = candidates or []


@dataclass
class IngestionIssue:
    file_path: str
    side: str
    row_number: int
    issue_type: str
    action: str
    confidence: float
    expected_cols: int
    actual_cols: int
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ShardInfo:
    shard_index: int
    file_path: str
    file_name: str
    row_count: int
    columns: List[str]
    sha256: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class IngestionSummary:
    side: str
    files: List[str]
    format: str
    compression: Optional[str]
    encoding: str
    encoding_method: str
    delimiter: Optional[str]
    has_header: bool
    header_confidence: float
    original_headers: List[str]
    canonical_headers: List[str]
    header_map: Dict[str, str]
    raw_row_count: int
    loaded_row_count: int
    repaired_wide_rows: int = 0
    padded_short_rows: int = 0
    quarantined_rows: int = 0
    encoding_warnings: List[str] = field(default_factory=list)
    shards: List[ShardInfo] = field(default_factory=list)
    issues: List[IngestionIssue] = field(default_factory=list)
    sha256: str = ""
    schema_fingerprint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class FileInspection:
    path: str
    exists: bool
    size_bytes: int
    detected_format: str
    compression: Optional[str]
    encoding: str
    encoding_method: str
    delimiter: Optional[str]
    has_header: bool
    header_confidence: float
    row_count_exact: Optional[int]
    row_count_estimate: Optional[int]
    column_count: int
    columns: List[Dict[str, Any]]
    preview_rows: List[Dict[str, Any]]
    schema_fingerprint: str
    warnings: List[str] = field(default_factory=list)
    shards: List[Dict[str, Any]] = field(default_factory=list)
    sha256: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PKCandidate:
    columns: List[str]
    arity: int
    is_unique: bool
    verified_full_data: bool
    sampled_ranking_used: bool
    uniqueness_rate_src: float
    uniqueness_rate_tgt: float
    null_rate_src: float
    null_rate_tgt: float
    duplicates_src: int
    duplicates_tgt: int
    null_keys_src: int
    null_keys_tgt: int
    overlap_count: int
    overlap_rate: float
    confidence: float
    score: float
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FolderPairProposal:
    pair_id: str
    feed_name: str
    source_path: str
    target_path: str
    source_name: str
    target_name: str
    confidence: float
    rule: str
    reason: str
    status: str  # "AUTO_PAIRED" | "NEEDS_REVIEW"
    included: bool = True
    alternatives: List[Dict[str, Any]] = field(default_factory=list)
    key_override: List[str] = field(default_factory=list)
    normalized_source_key: str = ""
    normalized_target_key: str = ""
    source_rel_path: str = ""
    target_rel_path: str = ""
    removed_prefixes: List[str] = field(default_factory=list)
    removed_env_aliases: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DriftDiagnostic:
    column: str
    classifier_id: str
    confidence_pct: float
    sample_count: int
    matched_pattern_count: int
    denominator: int
    evidence_summary: str
    example_source: str
    example_target: str
    example_transform: str
    explanation: str
    is_advisory: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ColumnAggregate:
    column: str
    is_numeric: bool
    distinct_is_approximate: bool
    distinct_method: str
    src_nulls: int
    tgt_nulls: int
    src_distinct: int
    tgt_distinct: int
    src_sum: Optional[str] = None
    tgt_sum: Optional[str] = None
    sum_diff: Optional[str] = None
    src_avg: Optional[str] = None
    tgt_avg: Optional[str] = None
    src_min: Optional[str] = None
    tgt_min: Optional[str] = None
    src_max: Optional[str] = None
    tgt_max: Optional[str] = None

    def to_excel_row(self) -> List[Any]:
        def _num_or_blank(val: Optional[str]) -> Any:
            if val is None or val == "":
                return ""
            try:
                f = float(val)
                return round(f, 6)
            except ValueError:
                return val

        return [
            self.column,
            self.src_nulls,
            self.tgt_nulls,
            self.src_distinct,
            self.tgt_distinct,
            _num_or_blank(self.src_sum),
            _num_or_blank(self.tgt_sum),
            _num_or_blank(self.sum_diff),
            _num_or_blank(self.src_avg),
            _num_or_blank(self.tgt_avg),
            _num_or_blank(self.src_min),
            _num_or_blank(self.tgt_min),
            _num_or_blank(self.src_max),
            _num_or_blank(self.tgt_max),
        ]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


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
    # Extended unambiguous counts
    valid_key_rows_src: int = 0
    valid_key_rows_tgt: int = 0
    distinct_keys_src: int = 0
    distinct_keys_tgt: int = 0
    aligned_count: int = 0
    invalid_key_src_count: int = 0
    invalid_key_tgt_count: int = 0
    approx_tolerance_fallback_cols: List[str] = field(default_factory=list)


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
    # Extended v2.0 fields
    valid_key_rows_src: int = 0
    valid_key_rows_tgt: int = 0
    distinct_keys_src: int = 0
    distinct_keys_tgt: int = 0
    aligned_records: int = 0
    invalid_keys_src: int = 0
    invalid_keys_tgt: int = 0
    quarantined_src: int = 0
    quarantined_tgt: int = 0
    repaired_rows_src: int = 0
    repaired_rows_tgt: int = 0
    diff_db_path: str = ""
    audit_html_path: str = ""
    full_diffs_path: str = ""
    ingestion_issues_path: str = ""
    source_sha256: str = ""
    target_sha256: str = ""
    config_fingerprint: str = ""
    source_schema_fingerprint: str = ""
    target_schema_fingerprint: str = ""
    compared_columns: List[str] = field(default_factory=list)
    schema_drift: Dict[str, List[str]] = field(default_factory=dict)
    column_mismatches: Dict[str, int] = field(default_factory=dict)
    diagnostics: List[Dict[str, Any]] = field(default_factory=list)
    aggregates: List[Dict[str, Any]] = field(default_factory=list)
    peak_rss_mb: float = 0.0
    timings: Dict[str, float] = field(default_factory=dict)
    error_class: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class BatchRunResult:
    exit_code: int
    batch_status: str
    batch_dir: str
    start_timestamp: str
    end_timestamp: str
    elapsed_seconds: float
    pairs: List[PairRunResult]
    unpaired_src: List[str] = field(default_factory=list)
    unpaired_tgt: List[str] = field(default_factory=list)
    ambiguous_candidates: List[Dict[str, Any]] = field(default_factory=list)
    master_excel: str = ""
    batch_json: str = ""
    batch_log: str = ""
    audit_html: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


ProgressCallback = Callable[[Dict[str, Any]], None]
CancelChecker = Callable[[], bool]
