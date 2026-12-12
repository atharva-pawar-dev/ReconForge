/** Typed REST and WebSocket contracts matching ReconForge FastAPI schemas. */

export type RunMode = "single" | "folder" | "manifest" | "shards";
export type DupMode = "first" | "multiset" | "error";
export type DateOrder = "MDY" | "DMY" | "ISO_ONLY";
export type ShortRowPolicy = "pad" | "quarantine" | "error";
export type RunLifecycleStatus =
  | "QUEUED"
  | "RUNNING"
  | "SUCCEEDED"
  | "FAILED"
  | "CANCEL_REQUESTED"
  | "CANCELLED"
  | "INTERRUPTED";

export interface RuleSettings {
  key_columns: string[];
  ignore_columns: string[];
  ignore_patterns: string[];
  include_columns: string[];
  col_map: Record<string, string>;
  abs_tol: number;
  rel_tol: number;
  col_tolerances: Record<string, { abs_tol: number; rel_tol: number }>;
  normalize_dates: boolean;
  date_order: DateOrder;
  normalize_booleans: boolean;
  bool_allow_tf: boolean;
  bool_allow_numeric: boolean;
  case_sensitive: boolean;
  no_trim: boolean;
  treat_nan_as_null: boolean;
  dup_mode: DupMode;
  short_row_policy: ShortRowPolicy;
  max_mismatch_pct: number;
  max_sample_rows: number;
  matched_sample_rows: number;
  memory_limit: string;
  threads: number;
  parallel_jobs: number;
  pair_prefixes: string[];
  pii_mask_enabled: boolean;
  pii_mask_columns: string[];
  header_override_src: boolean | null;
  header_override_tgt: boolean | null;
  delimiter_override_src: string | null;
  delimiter_override_tgt: string | null;
}

export const DEFAULT_RULES: RuleSettings = {
  key_columns: [],
  ignore_columns: [],
  ignore_patterns: [],
  include_columns: [],
  col_map: {},
  abs_tol: 0,
  rel_tol: 0,
  col_tolerances: {},
  normalize_dates: false,
  date_order: "MDY",
  normalize_booleans: false,
  bool_allow_tf: true,
  bool_allow_numeric: false,
  case_sensitive: false,
  no_trim: false,
  treat_nan_as_null: true,
  dup_mode: "first",
  short_row_policy: "pad",
  max_mismatch_pct: 0,
  max_sample_rows: 100,
  matched_sample_rows: 20,
  memory_limit: "2GB",
  threads: 0,
  parallel_jobs: 2,
  pair_prefixes: [],
  pii_mask_enabled: false,
  pii_mask_columns: [],
  header_override_src: null,
  header_override_tgt: null,
  delimiter_override_src: null,
  delimiter_override_tgt: null,
};

export interface AuthSessionResponse {
  auth_required: boolean;
  authenticated: boolean;
  role: "operator" | "viewer" | null;
  method?: string | null;
}

export interface HealthResponse {
  status: string;
  application: string;
  version?: string;
  duckdb_version?: string;
  bind_host?: string;
  bind_port?: number;
  is_loopback_only?: boolean;
  auth_required?: boolean;
  authenticated?: boolean;
  role?: "operator" | "viewer";
  local_processing_badge?: string;
  kpi_definitions?: Record<string, string>;
}

export interface ReadyResponse {
  ready: boolean;
  version: string;
  checks: Record<string, boolean>;
}

export interface ColumnInspectionMeta {
  name: string;
  canonical_name: string;
  inferred_type: string;
}

export interface FileInspection {
  path: string;
  exists: boolean;
  size_bytes: number;
  detected_format: string;
  compression: string | null;
  encoding: string;
  encoding_method: string;
  delimiter: string | null;
  has_header: boolean;
  header_confidence: number;
  row_count_exact: number | null;
  row_count_estimate: number | null;
  column_count: number;
  columns: ColumnInspectionMeta[];
  preview_rows: Record<string, string>[];
  schema_fingerprint: string;
  warnings: string[];
  shards: { shard_index: number; file_name: string; file_path: string; row_count?: number }[];
}

export interface PKCandidate {
  columns: string[];
  arity: number;
  is_unique: boolean;
  verified_full_data: boolean;
  sampled_ranking_used: boolean;
  uniqueness_rate_src: number;
  uniqueness_rate_tgt: number;
  null_rate_src: number;
  null_rate_tgt: number;
  duplicates_src: number;
  duplicates_tgt: number;
  null_keys_src: number;
  null_keys_tgt: number;
  overlap_count: number;
  overlap_rate: number;
  confidence: number;
  score: number;
  reason: string;
}

export interface FolderPairProposal {
  pair_id: string;
  feed_name: string;
  source_path: string;
  target_path: string;
  source_name: string;
  target_name: string;
  confidence: number;
  rule: string;
  reason: string;
  status: "AUTO_PAIRED" | "NEEDS_REVIEW";
  included: boolean;
  alternatives: { target_name: string; target_path: string; confidence: number }[];
  key_override: string[];
  source_columns?: string[];
  target_columns?: string[];
  source_row_estimate?: number | null;
  target_row_estimate?: number | null;
  inspect_warning?: string;
}

export interface InspectResponse {
  mode: RunMode;
  source?: FileInspection;
  target?: FileInspection;
  common_columns?: string[];
  only_in_source?: string[];
  only_in_target?: string[];
  pk_candidates?: PKCandidate[];
  pk_review_required?: boolean;
  pk_review_reason?: string;
  source_dir?: string;
  target_dir?: string;
  proposals?: FolderPairProposal[];
  unpaired_source?: string[];
  unpaired_target?: string[];
  auto_paired_count?: number;
  needs_review_count?: number;
  manifest_path?: string;
  job_count?: number;
  jobs?: {
    index: number;
    feed_name: string;
    source_path: string;
    target_path: string;
    key_columns: string[];
    dup_mode: string;
    abs_tol: number;
    rel_tol: number;
  }[];
}

export interface DriftDiagnostic {
  column: string;
  classifier_id: string;
  confidence_pct: number;
  sample_count: number;
  matched_pattern_count: number;
  denominator: number;
  evidence_summary: string;
  example_source: string;
  example_target: string;
  example_transform: string;
  explanation: string;
  is_advisory: boolean;
}

export interface ColumnAggregate {
  column: string;
  is_numeric: boolean;
  distinct_is_approximate: boolean;
  distinct_method: string;
  src_nulls: number;
  tgt_nulls: number;
  src_distinct: number;
  tgt_distinct: number;
  src_sum: string | null;
  tgt_sum: string | null;
  sum_diff: string | null;
  src_avg: string | null;
  tgt_avg: string | null;
  src_min: string | null;
  tgt_min: string | null;
  src_max: string | null;
  tgt_max: string | null;
}

export interface PairSummary {
  index: number;
  feed_name: string;
  status: "PASS" | "FAIL" | "ERROR";
  exit_code: number;
  source_file_name: string;
  target_file_name: string;
  keys: string[];
  source_rows: number;
  target_rows: number;
  valid_key_rows_src: number;
  valid_key_rows_tgt: number;
  distinct_keys_src: number;
  distinct_keys_tgt: number;
  aligned_records: number;
  unique_keys_evaluated: number;
  matched: number;
  value_mismatch: number;
  only_in_src: number;
  only_in_tgt: number;
  duplicates_src: number;
  duplicates_tgt: number;
  invalid_keys_src: number;
  invalid_keys_tgt: number;
  quarantined_src: number;
  quarantined_tgt: number;
  repaired_rows_src: number;
  repaired_rows_tgt: number;
  total_discrepancies: number;
  key_match_rate_pct: number;
  overall_match_rate_pct: number;
  schema_drift_count: number;
  top_mismatched_cols: string;
  elapsed_seconds: number;
  error_message: string;
  compared_columns: string[];
  schema_drift: { only_in_source?: string[]; only_in_target?: string[] };
  column_mismatches: Record<string, number>;
  diagnostics: DriftDiagnostic[];
  aggregates: ColumnAggregate[];
  source_sha256: string;
  target_sha256: string;
  config_fingerprint: string;
  peak_rss_mb: number;
}

export interface RunArtifact {
  artifact_id: string;
  run_id: string;
  pair_index: number | null;
  feed_name: string | null;
  kind: string;
  file_name: string;
  media_type: string;
  size_bytes: number;
  created_at: string;
  download_url: string;
}

export interface RunRecord {
  run_id: string;
  name: string;
  mode: RunMode;
  status: RunLifecycleStatus;
  outcome: string | null;
  exit_code: number | null;
  profile_id: string | null;
  config_fingerprint: string;
  engine_version: string;
  created_at: string;
  started_at: string | null;
  ended_at: string | null;
  elapsed_seconds: number;
  total_pairs: number;
  completed_pairs: number;
  passed_pairs: number;
  failed_pairs: number;
  error_pairs: number;
  unpaired_count: number;
  source_rows: number;
  target_rows: number;
  unique_keys_evaluated: number;
  matched_records: number;
  total_discrepancies: number;
  overall_match_rate_pct: number;
  error_message: string | null;
  config: Record<string, any>;
  summary?: Record<string, any> | null;
  pairs?: PairSummary[];
  artifacts?: RunArtifact[];
}

export interface DiffRowItem {
  diff_id: number;
  status: string;
  src_row_id: number | null;
  tgt_row_id: number | null;
  pk_text: string;
  keys: Record<string, string>;
  diff_cols: string[];
  values: Record<string, { source: string | null; target: string | null }>;
}

export interface DiffQueryResponse {
  total: number;
  limit: number;
  cursor: number;
  next_cursor: number | null;
  keys: string[];
  columns: string[];
  status_counts: Record<string, number>;
  column_mismatches: Record<string, number>;
  rows: DiffRowItem[];
}

export interface SavedProfile {
  profile_id: string;
  name: string;
  description: string;
  version: number;
  schema_version: string;
  rules: RuleSettings;
  created_at: string;
  updated_at: string;
}

export interface FsBrowseEntry {
  name: string;
  path: string;
  kind: "directory" | "file";
  extension?: string;
  size_bytes: number;
}

export interface FsBrowseResponse {
  current_path: string;
  parent_path: string | null;
  allowed_roots: { label: string; path: string }[];
  entries: FsBrowseEntry[];
}

export interface DemoGenerateResponse {
  seed: number;
  rows_per_feed: number;
  source_dir: string;
  target_dir: string;
  manifest_yaml: string;
  manifest_json: string;
  paired_feed_count: number;
  unpaired_source_count: number;
}

export interface RunComparisonResponse {
  baseline_run: {
    run_id: string;
    name: string;
    created_at: string;
    overall_match_rate_pct: number;
    total_discrepancies: number;
  };
  candidate_run: {
    run_id: string;
    name: string;
    created_at: string;
    overall_match_rate_pct: number;
    total_discrepancies: number;
  };
  totals: {
    resolved_keys: number;
    remaining_keys: number;
    regressed_keys: number;
    match_rate_delta_pct: number;
  };
  feeds: {
    feed_name: string;
    comparable: boolean;
    reason?: string;
    keys?: string[];
    comparable_columns: string[];
    baseline_status?: string;
    candidate_status?: string;
    baseline_match_rate_pct: number | null;
    candidate_match_rate_pct: number | null;
    match_rate_delta_pct?: number;
    resolved_keys: number;
    remaining_keys: number;
    regressed_keys: number;
    column_deltas: Record<string, { baseline: number; candidate: number; delta: number }>;
  }[];
}

export interface WsRunEvent {
  schema_version: string;
  run_id: string;
  seq: number;
  event_type: string;
  timestamp?: string;
  payload: {
    status?: RunLifecycleStatus;
    outcome?: string;
    phase?: string;
    pair_index?: number;
    total_pairs?: number;
    feed_name?: string;
    percent?: number;
    rows_processed?: number;
    rows_per_sec?: number;
    elapsed_seconds?: number;
    note?: string;
    overall_match_rate_pct?: number;
    total_discrepancies?: number;
  };
}
