"""Single-pair execution, deterministic 5-pass folder pairing, manifest validation, and parallel batch orchestration."""
from __future__ import annotations

import concurrent.futures
import csv
import datetime as dt
import json
import multiprocessing
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import duckdb

from .config import (
    COMPRESSION_EXTS,
    DEFAULT_KNOWN_PREFIXES,
    SUPPORTED_DATA_EXTS,
    Config,
    format_memory_limit_bytes,
    get_system_memory_budget_bytes,
    parse_col_map_flexible,
    parse_memory_limit_bytes,
    split_multi_token,
)
from .diagnostics import run_drift_diagnostics
from .exporters import (
    collect_excel_sample,
    export_all_diffs,
    plan_sample,
    write_audit_certificate_html,
    write_excel_report,
    write_json_file,
    write_master_batch_excel,
)
from .ingest import (
    create_input_view,
    is_candidate_data_file,
    resolve_input_path,
    strip_compression_ext,
)
from .models import (
    ENGINE_VERSION,
    SUMMARY_SCHEMA_VERSION,
    BatchRunResult,
    CancelChecker,
    ConfigurationError,
    DuplicateKeyError,
    FolderPairProposal,
    KeyReviewRequiredError,
    ManifestValidationError,
    PairRunResult,
    ProgressCallback,
    ReconEngineError,
)
from .normalize import (
    is_column_ignored,
    qlit,
    resolve_compared_columns,
    validate_and_plan_column_mapping,
)
from .pk_discovery import discover_primary_keys, verify_user_keys
from .reconcile import (
    compute_column_aggregates,
    mask_pii_value_py,
    materialize_needed_raw_rows,
    materialize_normalized_from_view,
    persist_pair_diff_database,
    reconcile_duckdb,
    resolve_pii_masked_columns,
)

KPI_DEFINITIONS: Dict[str, str] = {
    "key_match_rate_pct": "aligned_records / max(source_rows, target_rows) * 100.0",
    "overall_match_rate_pct": (
        "matched / unique_keys_evaluated * 100.0, where unique_keys_evaluated = "
        "matched + value_mismatch + only_in_src + only_in_tgt (0% if invalid keys exist and 0 valid keys evaluated)"
    ),
    "total_discrepancies": (
        "value_mismatch + only_in_src + only_in_tgt + duplicates_src + duplicates_tgt + "
        "invalid_keys_src + invalid_keys_tgt + quarantined_src + quarantined_tgt"
    ),
}


def _measure_rss_mb() -> float:
    try:
        import psutil
        proc = psutil.Process(os.getpid())
        return round(proc.memory_info().rss / (1024 * 1024), 2)
    except Exception:
        return 0.0


class _Tee:
    """Mirror stdout into a persistent execution log file (or silence console in parallel worker/API mode)."""

    def __init__(self, stream, log_path: str, quiet_console: bool = False):
        self._stream = stream
        self._log = open(log_path, "w", encoding="utf-8")
        self._quiet = quiet_console

    def write(self, msg: str) -> int:
        if not self._quiet and self._stream is not None:
            try:
                self._stream.write(msg)
            except Exception:
                pass
        self._log.write(msg)
        self.flush()
        return len(msg)

    def flush(self) -> None:
        if not self._quiet and self._stream is not None:
            try:
                self._stream.flush()
            except Exception:
                pass
        self._log.flush()

    def close(self) -> None:
        self._log.close()

    def __getattr__(self, name: str):
        return getattr(self._stream, name)


@contextmanager
def tee_stdout(log_path: str, quiet_console: bool = False):
    if quiet_console:
        # In background API threads or parallel workers, avoid mutating process-global sys.stdout if concurrent
        # Instead redirect only when running single-threaded CLI, or write log cleanly
        pass
    original = sys.stdout
    try:
        if hasattr(original, "reconfigure"):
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


# ==========================================================================
# DETERMINISTIC MULTI-LEVEL NORMALIZATION & FOLDER PAIRING ENGINE
# ==========================================================================
import math
import unicodedata
from dataclasses import dataclass as _dataclass, field as _field

_TRAILING_TS_RES = (
    # ISO datetime with optional millis / Z / offset: 2026-11-24T08-30-29Z or 2026-11-24_08:30:29
    re.compile(r"(?:^|[._\s-])\d{4}-\d{2}-\d{2}(?:[tT_.\s-]\d{2}(?:[:-]?\d{2}){1,2}[zZ]?)?(?=$|[._\s-])"),
    # Compact date + time: 20261124_083029 or 20261124T083029Z
    re.compile(r"(?:^|[._\s-])\d{8}[tT_.\s-]\d{6}[zZ]?(?=$|[._\s-])"),
    # 12-17 digit compact timestamps / epochs (e.g. 20261009120000)
    re.compile(r"(?:^|[._\s-])\d{12,17}(?=$|[._\s-])"),
    # 8-digit calendar date boundaries (YYYYMMDD where MM 01-12 and DD 01-31)
    re.compile(r"(?:^|[._\s-])(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?=$|[._\s-])"),
)
_EXTRACT_ID_RE = re.compile(
    r"(?:^|[._\s-])(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32})(?=$|[._\s-])",
    re.IGNORECASE,
)

_DIR_ENV_HINTS: Set[str] = {
    "aws", "gcp", "azure", "oci", "s3", "gcs",
    "src", "tgt", "source", "target", "prod", "uat",
    "dev", "qa", "staging", "legacy", "cloud",
}

_DEFAULT_SYSTEM_SUFFIXES: Tuple[str, ...] = (
    "src", "tgt", "source", "target", "extract", "out", "export", "dump",
)


def _norm_unicode_lower(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip().casefold()


def _collapse_separators(text: str) -> str:
    return re.sub(r"[\s.\-_]+", "_", _norm_unicode_lower(text)).strip("_")


def _strip_extract_timestamps_and_ids(stem: str) -> Tuple[str, List[str]]:
    """Strip extraction UUIDs and extract timestamps at valid boundaries while keeping core names intact."""
    cleaned = stem
    removed: List[str] = []
    for _ in range(8):
        prev = cleaned
        m_id = _EXTRACT_ID_RE.search(cleaned)
        if m_id:
            candidate = (_EXTRACT_ID_RE.sub("_", cleaned, count=1)).strip("_.- ")
            if candidate:
                removed.append(m_id.group(0).strip("_.- "))
                cleaned = re.sub(r"__+", "_", candidate)
        for rx in _TRAILING_TS_RES:
            m_ts = rx.search(cleaned)
            if m_ts:
                candidate = rx.sub("_", cleaned, count=1).strip("_.- ")
                if candidate:
                    removed.append(m_ts.group(0).strip("_.- "))
                    cleaned = re.sub(r"__+", "_", candidate)
        if cleaned == prev:
            break
    return cleaned, removed


@_dataclass
class NormalizedFilenameInfo:
    exact_lower: str
    base_stem: str
    ts_stripped_stem: str
    canonical_key: str
    tokens: Tuple[str, ...] = ()
    removed_prefixes: List[str] = _field(default_factory=list)
    removed_env_aliases: List[str] = _field(default_factory=list)
    removed_timestamps_ids: List[str] = _field(default_factory=list)


def normalize_dataset_filename(
    filename: str,
    extra_prefixes: Sequence[str] = (),
    environment_aliases: Sequence[str] = (),
) -> NormalizedFilenameInfo:
    """
    Normalize a dataset filename with Unicode NFKC, separator unification, boundary-safe
    prefix/suffix stripping, extraction UUID/timestamp stripping, and boundary environment aliases.
    """
    nfkc_name = unicodedata.normalize("NFKC", filename or "").strip()
    exact_lower = nfkc_name.casefold()

    no_comp, _ = strip_compression_ext(nfkc_name)
    ext = os.path.splitext(no_comp)[1].casefold()
    raw_stem = (no_comp[: -len(ext)] if ext else no_comp).strip()
    raw_lower = _norm_unicode_lower(raw_stem)
    base_stem = _collapse_separators(raw_lower)

    ts_raw, removed_ts_ids = _strip_extract_timestamps_and_ids(raw_lower)
    ts_stem = _collapse_separators(ts_raw) or base_stem

    # Normalize prefixes cleanly (both default & user multiword/hyphen/underscore prefixes)
    raw_prefixes = list(extra_prefixes) + [p.rstrip("_") for p in DEFAULT_KNOWN_PREFIXES]
    norm_prefixes = sorted(
        {p_clean for p_clean in (_collapse_separators(p) for p in raw_prefixes) if p_clean},
        key=lambda x: (-len(x), x),
    )
    norm_envs = sorted(
        {e_clean for e_clean in (_collapse_separators(e) for e in environment_aliases) if e_clean},
        key=lambda x: (-len(x), x),
    )

    canonical = ts_stem
    removed_prefixes: List[str] = []
    removed_env_aliases: List[str] = []

    for _ in range(10):
        changed = False

        # 1. Re-strip any newly exposed extract IDs/timestamps at token boundaries
        next_ts, more_ts = _strip_extract_timestamps_and_ids(canonical)
        next_ts = _collapse_separators(next_ts)
        if next_ts and next_ts != canonical:
            canonical = next_ts
            for tok in more_ts:
                if tok not in removed_ts_ids:
                    removed_ts_ids.append(tok)
            changed = True

        # 2. Boundary-safe leading prefix stripping (allows stacked wrappers like src_apt_...)
        for pfx in norm_prefixes:
            if canonical.startswith(pfx + "_") and len(canonical) > len(pfx) + 1:
                canonical = canonical[len(pfx) + 1:].strip("_")
                if pfx not in removed_prefixes:
                    removed_prefixes.append(pfx)
                changed = True
                break
        if changed:
            continue

        # 3. Boundary-safe trailing system suffix stripping (_src, _tgt, _extract, etc.)
        for sfx in _DEFAULT_SYSTEM_SUFFIXES:
            if canonical.endswith("_" + sfx) and len(canonical) > len(sfx) + 1:
                canonical = canonical[: -(len(sfx) + 1)].strip("_")
                changed = True
                break
        if changed:
            continue

        # 4. Boundary-only environment alias stripping (never middle tokens!)
        for env in norm_envs:
            if canonical.startswith(env + "_") and len(canonical) > len(env) + 1:
                canonical = canonical[len(env) + 1:].strip("_")
                if env not in removed_env_aliases:
                    removed_env_aliases.append(env)
                changed = True
                break
            if canonical.endswith("_" + env) and len(canonical) > len(env) + 1:
                canonical = canonical[: -(len(env) + 1)].strip("_")
                if env not in removed_env_aliases:
                    removed_env_aliases.append(env)
                changed = True
                break

        if not changed:
            break

    canonical = _collapse_separators(canonical) or ts_stem or base_stem
    tokens = tuple(t for t in canonical.split("_") if t)
    return NormalizedFilenameInfo(
        exact_lower=exact_lower,
        base_stem=base_stem,
        ts_stripped_stem=ts_stem,
        canonical_key=canonical,
        tokens=tokens,
        removed_prefixes=removed_prefixes,
        removed_env_aliases=removed_env_aliases,
        removed_timestamps_ids=removed_ts_ids,
    )


def extract_file_stems(
    filename: str,
    extra_prefixes: Sequence[str] = (),
    environment_aliases: Sequence[str] = (),
) -> Tuple[str, str, str, str]:
    """Return (exact_lower, base_stem, ts_stripped_stem, canonical_key) with Unicode/boundary normalization."""
    info = normalize_dataset_filename(filename, extra_prefixes, environment_aliases)
    return info.exact_lower, info.base_stem, info.ts_stripped_stem, info.canonical_key


def _tokenize_stem(stem: str) -> Set[str]:
    return {tok for tok in re.split(r"[^a-z0-9]+", stem.casefold()) if len(tok) >= 2 and not tok.isdigit()}


@_dataclass
class _ScannedFile:
    abs_path: str
    name: str
    rel_path: str
    rel_dir_key: str
    size_bytes: int
    info: NormalizedFilenameInfo


def _scan_directory_tree(
    root_dir: str,
    extra_prefixes: Sequence[str],
    environment_aliases: Sequence[str],
) -> Tuple[List[_ScannedFile], List[Dict[str, Any]]]:
    """Safely discover candidate data files recursively (no symlink escapes), plus unsupported files."""
    root_real = os.path.realpath(root_dir)
    candidates: List[_ScannedFile] = []
    unsupported: List[Dict[str, Any]] = []

    for cur_root, dir_names, file_names in os.walk(root_real, followlinks=False):
        # Deterministically sort and skip symlinked subdirectories
        dir_names[:] = sorted(
            d for d in dir_names
            if not d.startswith(".") and not os.path.islink(os.path.join(cur_root, d))
        )
        for fname in sorted(file_names):
            if fname.startswith("~$") or fname.startswith("."):
                continue
            fpath = os.path.join(cur_root, fname)
            if os.path.islink(fpath):
                continue
            real_f = os.path.realpath(fpath)
            if not (real_f == root_real or real_f.startswith(root_real + os.sep)):
                continue
            rel_p = os.path.relpath(real_f, root_real).replace("\\", "/")
            rel_d = os.path.dirname(rel_p).replace("\\", "/")
            rel_dir_key = "" if rel_d in ("", ".") else _collapse_separators(rel_d.replace("/", "_"))
            if is_candidate_data_file(real_f):
                try:
                    sz = os.path.getsize(real_f)
                except OSError:
                    sz = 0
                candidates.append(
                    _ScannedFile(
                        abs_path=os.path.abspath(real_f),
                        name=fname,
                        rel_path=rel_p,
                        rel_dir_key=rel_dir_key,
                        size_bytes=sz,
                        info=normalize_dataset_filename(fname, extra_prefixes, environment_aliases),
                    )
                )
            else:
                ext = os.path.splitext(fname)[1].casefold() or "(none)"
                unsupported.append({
                    "name": fname,
                    "path": os.path.abspath(real_f),
                    "rel_path": rel_p,
                    "extension": ext,
                    "reason": f"Unsupported file extension ({ext})",
                })
    candidates.sort(key=lambda item: item.rel_path.casefold())
    return candidates, unsupported


def _derive_effective_env_aliases(
    src_dir: str,
    tgt_dir: str,
    configured_aliases: Sequence[str],
) -> List[str]:
    merged: List[str] = []
    seen: Set[str] = set()
    for a in configured_aliases:
        clean = _collapse_separators(a)
        if clean and clean not in seen:
            seen.add(clean)
            merged.append(clean)
    for d in (src_dir, tgt_dir):
        base = _collapse_separators(os.path.basename(os.path.abspath(d)))
        for tok in base.split("_"):
            if tok in _DIR_ENV_HINTS and tok not in seen:
                seen.add(tok)
                merged.append(tok)
    return merged


def _format_feed_name(canonical_key: str, fallback_name: str) -> str:
    raw_feed = canonical_key or os.path.splitext(fallback_name)[0]
    parts = [part.capitalize() if not part.isupper() else part for part in raw_feed.split("_") if part]
    return "_".join(parts) or raw_feed or fallback_name


def _make_auto_proposal(
    idx_hint: int,
    sf: _ScannedFile,
    tf: _ScannedFile,
    *,
    conf: float,
    rule_id: str,
    reason: str,
    removed_prefixes: Optional[List[str]] = None,
) -> FolderPairProposal:
    p_list = list(dict.fromkeys((removed_prefixes or []) + sf.info.removed_prefixes + tf.info.removed_prefixes))
    e_list = list(dict.fromkeys(sf.info.removed_env_aliases + tf.info.removed_env_aliases))
    return FolderPairProposal(
        pair_id=f"pair_{idx_hint:02d}",
        feed_name=_format_feed_name(sf.info.canonical_key, sf.name),
        source_path=sf.abs_path,
        target_path=tf.abs_path,
        source_name=sf.name,
        target_name=tf.name,
        confidence=conf,
        rule=rule_id,
        reason=reason,
        status="AUTO_PAIRED",
        included=True,
        alternatives=[],
        normalized_source_key=sf.info.canonical_key,
        normalized_target_key=tf.info.canonical_key,
        source_rel_path=sf.rel_path,
        target_rel_path=tf.rel_path,
        removed_prefixes=p_list,
        removed_env_aliases=e_list,
    )


def _discover_uniform_folder_wrappers(
    rem_s: List[_ScannedFile],
    rem_t: List[_ScannedFile],
    ambiguous_rel_src: Set[str],
    ambiguous_rel_tgt: Set[str],
) -> List[Tuple[_ScannedFile, _ScannedFile, str, str]]:
    """
    Level 2 Structural Wrapper Discovery:
    Identify a folder-wide export wrapper prefix (or suffix) shared uniformly by >=75%
    (and >=3) files on one side when stripping it produces unique exact 1-to-1 canonical
    matches against the opposite side with zero internal collisions.
    """
    cand_s = [s for s in rem_s if s.rel_path not in ambiguous_rel_src]
    cand_t = [t for t in rem_t if t.rel_path not in ambiguous_rel_tgt]
    matches: List[Tuple[_ScannedFile, _ScannedFile, str, str]] = []

    def _try_direction(
        wrapped_side: List[_ScannedFile],
        plain_side: List[_ScannedFile],
        side_label: str,
    ) -> Optional[Tuple[List[Tuple[_ScannedFile, _ScannedFile]], str]]:
        if len(wrapped_side) < 3 or len(plain_side) < 3:
            return None

        plain_by_key: Dict[str, List[_ScannedFile]] = {}
        for pf in plain_side:
            if pf.info.canonical_key:
                plain_by_key.setdefault(pf.info.canonical_key, []).append(pf)

        min_required = max(3, math.ceil(0.75 * len(wrapped_side)))
        best_result: Optional[Tuple[int, int, List[Tuple[_ScannedFile, _ScannedFile]], str]] = None

        # Check leading token wrappers (4 down to 1 tokens) and trailing token wrappers (3 down to 1 tokens)
        for position in ("prefix", "suffix"):
            max_k = 4 if position == "prefix" else 3
            for k in range(max_k, 0, -1):
                buckets: Dict[Tuple[str, ...], List[_ScannedFile]] = {}
                for wf in wrapped_side:
                    toks = wf.info.tokens
                    if len(toks) <= k:
                        continue
                    w_toks = toks[:k] if position == "prefix" else toks[-k:]
                    buckets.setdefault(w_toks, []).append(wf)

                for w_toks, grp in buckets.items():
                    if len(grp) < min_required:
                        continue
                    wrapper_str = "_".join(w_toks)
                    # Guard: wrapper must not appear in the same boundary position on plain side
                    if any(
                        (position == "prefix" and pf.info.tokens[:k] == w_toks)
                        or (position == "suffix" and pf.info.tokens[-k:] == w_toks)
                        for pf in plain_side
                        if len(pf.info.tokens) > k
                    ):
                        continue

                    stripped_map: Dict[str, List[_ScannedFile]] = {}
                    for wf in grp:
                        rem_toks = wf.info.tokens[k:] if position == "prefix" else wf.info.tokens[:-k]
                        s_key = "_".join(rem_toks)
                        if not s_key:
                            continue
                        stripped_map.setdefault(s_key, []).append(wf)

                    # Stripping must remain collision-free internally!
                    if any(len(v) != 1 for v in stripped_map.values()):
                        continue

                    bijective_pairs: List[Tuple[_ScannedFile, _ScannedFile]] = []
                    for s_key, wf_list in stripped_map.items():
                        pf_list = plain_by_key.get(s_key, [])
                        if len(pf_list) == 1:
                            bijective_pairs.append((wf_list[0], pf_list[0]))

                    if len(bijective_pairs) >= max(3, math.ceil(0.75 * len(grp))):
                        score_key = (len(bijective_pairs), k)
                        if best_result is None or score_key > (best_result[0], best_result[1]):
                            label = (
                                f"Removed uniform {side_label} wrapper {wrapper_str!r} "
                                f"({len(grp)}/{len(wrapped_side)} files)"
                            )
                            best_result = (len(bijective_pairs), k, bijective_pairs, label)
                            # Keep wrapper string for metadata
                            best_result_wrapper = wrapper_str
        if best_result is None:
            return None
        return best_result[2], f"{best_result[3]}||{best_result_wrapper}"

    # Try Target-wrapped first (e.g. McLiveboard_archives_ in Target), then Source-wrapped
    res_t = _try_direction(cand_t, cand_s, "Target")
    if res_t:
        pairs_list, meta_label = res_t
        desc_text, wrapper_tok = meta_label.split("||", 1)
        for tf, sf in pairs_list:
            matches.append((sf, tf, wrapper_tok, desc_text))
        return matches

    res_s = _try_direction(cand_s, cand_t, "Source")
    if res_s:
        pairs_list, meta_label = res_s
        desc_text, wrapper_tok = meta_label.split("||", 1)
        for sf, tf in pairs_list:
            matches.append((sf, tf, wrapper_tok, desc_text))
    return matches


def discover_directory_pairs_detailed(
    src_dir: str,
    tgt_dir: str,
    extra_prefixes: Sequence[str] = (),
    environment_aliases: Sequence[str] = (),
) -> Dict[str, Any]:
    """
    Deterministic multi-level recursive folder pairing:
      Level 1 (Passes 1-4): Exact / normalized / timestamp-stripped / prefix+env-alias canonical match (0.91..1.00)
      Level 2: Structural identity — matching relative subdirectory+stem (0.90) & side-wide uniform folder wrappers (0.89)
      Level 3 (Pass 5): Conservative token similarity suggestions ONLY -> `NEEDS_REVIEW` (`included=False`)
    Never pairs ambiguously or by alphabetical/positional order.
    """
    if not os.path.isdir(src_dir):
        raise FileNotFoundError(f"Source directory not found: {src_dir}")
    if not os.path.isdir(tgt_dir):
        raise FileNotFoundError(f"Target directory not found: {tgt_dir}")

    effective_envs = _derive_effective_env_aliases(src_dir, tgt_dir, environment_aliases)
    eff_custom_prefixes = sorted(
        {p_clean for p_clean in (_collapse_separators(p) for p in extra_prefixes) if p_clean}
    )

    src_entries, unsupported_s = _scan_directory_tree(src_dir, extra_prefixes, effective_envs)
    tgt_entries, unsupported_t = _scan_directory_tree(tgt_dir, extra_prefixes, effective_envs)

    src_by_rel = {e.rel_path: e for e in src_entries}
    tgt_by_rel = {e.rel_path: e for e in tgt_entries}

    unpaired_s: Set[str] = set(src_by_rel.keys())
    unpaired_t: Set[str] = set(tgt_by_rel.keys())
    proposals: List[FolderPairProposal] = []
    ambiguous_src: Set[str] = set()
    ambiguous_tgt: Set[str] = set()
    conflict_reasons: Dict[str, str] = {}

    def _slot_val(entry: _ScannedFile, kind: str, include_rel_dir: bool) -> str:
        if kind == "exact":
            val = entry.info.exact_lower
        elif kind == "base":
            val = entry.info.base_stem
        elif kind == "ts":
            val = entry.info.ts_stripped_stem
        else:
            val = entry.info.canonical_key
        if not val:
            return ""
        return f"{entry.rel_dir_key}/{val}" if (include_rel_dir and entry.rel_dir_key) else val

    # Detect if either side contains nested directories so structural path disambiguation runs first
    has_subdirs = any(e.rel_dir_key for e in src_entries) or any(e.rel_dir_key for e in tgt_entries)

    pass_specs: List[Tuple[str, bool, float, str, str]] = []
    if has_subdirs:
        pass_specs.append(("exact", True, 1.00, "EXACT_PATH_AND_FILENAME", "Exact relative path & filename match"))
        pass_specs.append(("canonical", True, 0.90, "STRUCTURAL_PATH_IDENTITY", "Matched relative directory structure & normalized dataset name"))
    pass_specs.extend([
        ("exact", False, 1.00, "EXACT_FILENAME", "Exact filename match"),
        ("base", False, 0.97, "NORMALIZED_BASENAME", "Normalized basename match (ignoring format, compression, separators)"),
        ("ts", False, 0.94, "TIMESTAMP_STRIPPED", "Matched after stripping extraction timestamps/UUIDs"),
        ("canonical", False, 0.91, "AFFIX_AND_TIMESTAMP_STRIPPED", "Matched after stripping configured prefixes, suffixes, env aliases, and timestamps"),
    ])

    for kind, use_rel_dir, conf, rule_id, rule_desc in pass_specs:
        s_buckets: Dict[str, List[str]] = {}
        t_buckets: Dict[str, List[str]] = {}
        for r_path in sorted(unpaired_s):
            k = _slot_val(src_by_rel[r_path], kind, use_rel_dir)
            if k:
                s_buckets.setdefault(k, []).append(r_path)
        for r_path in sorted(unpaired_t):
            k = _slot_val(tgt_by_rel[r_path], kind, use_rel_dir)
            if k:
                t_buckets.setdefault(k, []).append(r_path)

        for key in sorted(s_buckets.keys()):
            s_list = s_buckets[key]
            t_list = t_buckets.get(key, [])
            if len(s_list) == 1 and len(t_list) == 1:
                sf = src_by_rel[s_list[0]]
                tf = tgt_by_rel[t_list[0]]
                proposals.append(
                    _make_auto_proposal(
                        len(proposals) + 1,
                        sf,
                        tf,
                        conf=conf,
                        rule_id=rule_id,
                        reason=f"{rule_desc} (key={sf.info.canonical_key!r})",
                    )
                )
                unpaired_s.remove(sf.rel_path)
                unpaired_t.remove(tf.rel_path)
            elif len(s_list) >= 1 and len(t_list) >= 1 and (len(s_list) > 1 or len(t_list) > 1):
                for sr in s_list:
                    if sr in ambiguous_src:
                        continue
                    ambiguous_src.add(sr)
                    sf = src_by_rel[sr]
                    conflict_reasons[sf.abs_path] = (
                        f"Duplicate/ambiguous normalized key {sf.info.canonical_key!r}: "
                        f"{len(s_list)} source vs {len(t_list)} target candidate(s)"
                    )
                    alts = [
                        {
                            "target_name": tgt_by_rel[tr].name,
                            "target_path": tgt_by_rel[tr].abs_path,
                            "confidence": 0.55,
                        }
                        for tr in t_list
                    ]
                    proposals.append(FolderPairProposal(
                        pair_id=f"review_{len(proposals) + 1:02d}",
                        feed_name=_format_feed_name(sf.info.canonical_key, sf.name),
                        source_path=sf.abs_path,
                        target_path=tgt_by_rel[t_list[0]].abs_path,
                        source_name=sf.name,
                        target_name=tgt_by_rel[t_list[0]].name,
                        confidence=0.55,
                        rule="AMBIGUOUS_STEM_COLLISION",
                        reason=(
                            f"Ambiguous collision on stem {key!r}: {len(s_list)} source file(s) matched "
                            f"{len(t_list)} target file(s); manual confirmation required"
                        ),
                        status="NEEDS_REVIEW",
                        included=False,
                        alternatives=alts,
                        normalized_source_key=sf.info.canonical_key,
                        normalized_target_key=tgt_by_rel[t_list[0]].info.canonical_key,
                        source_rel_path=sf.rel_path,
                        target_rel_path=tgt_by_rel[t_list[0]].rel_path,
                    ))
                for tr in t_list:
                    ambiguous_tgt.add(tr)
                    tf = tgt_by_rel[tr]
                    conflict_reasons[tf.abs_path] = (
                        f"Duplicate/ambiguous normalized key {tf.info.canonical_key!r}: "
                        f"{len(s_list)} source vs {len(t_list)} target candidate(s)"
                    )

    # Detect single-side duplicate canonical filenames among remaining unpaired files
    rem_s_canon: Dict[str, List[_ScannedFile]] = {}
    for sr in sorted(unpaired_s):
        e = src_by_rel[sr]
        rem_s_canon.setdefault(e.info.canonical_key, []).append(e)
    for k, grp in rem_s_canon.items():
        if len(grp) > 1:
            for e in grp:
                conflict_reasons.setdefault(
                    e.abs_path, f"Duplicate normalized source filename ({k!r})"
                )
    rem_t_canon: Dict[str, List[_ScannedFile]] = {}
    for tr in sorted(unpaired_t):
        e = tgt_by_rel[tr]
        rem_t_canon.setdefault(e.info.canonical_key, []).append(e)
    for k, grp in rem_t_canon.items():
        if len(grp) > 1:
            for e in grp:
                conflict_reasons.setdefault(
                    e.abs_path, f"Duplicate normalized target filename ({k!r})"
                )

    # Level 2B: Side-wide uniform folder wrapper discovery (strictly bijective >=75% & >=3 files)
    if unpaired_s and unpaired_t:
        rem_s_objs = [src_by_rel[r] for r in sorted(unpaired_s)]
        rem_t_objs = [tgt_by_rel[r] for r in sorted(unpaired_t)]
        structural_hits = _discover_uniform_folder_wrappers(
            rem_s_objs, rem_t_objs, ambiguous_src, ambiguous_tgt
        )
        for sf, tf, wrapper_tok, desc_text in structural_hits:
            if sf.rel_path not in unpaired_s or tf.rel_path not in unpaired_t:
                continue
            unwrapped_s = sf.info.canonical_key
            unwrapped_t = tf.info.canonical_key
            if unwrapped_t.startswith(wrapper_tok + "_"):
                unwrapped_t = unwrapped_t[len(wrapper_tok) + 1:].strip("_")
            elif unwrapped_t.endswith("_" + wrapper_tok):
                unwrapped_t = unwrapped_t[: -(len(wrapper_tok) + 1)].strip("_")
            if unwrapped_s.startswith(wrapper_tok + "_"):
                unwrapped_s = unwrapped_s[len(wrapper_tok) + 1:].strip("_")
            elif unwrapped_s.endswith("_" + wrapper_tok):
                unwrapped_s = unwrapped_s[: -(len(wrapper_tok) + 1)].strip("_")

            prop = _make_auto_proposal(
                len(proposals) + 1,
                sf,
                tf,
                conf=0.89,
                rule_id="STRUCTURAL_FOLDER_WRAPPER",
                reason=f"{desc_text}; exact normalized key={unwrapped_s!r}",
                removed_prefixes=[wrapper_tok],
            )
            prop.normalized_source_key = unwrapped_s
            prop.normalized_target_key = unwrapped_t
            prop.feed_name = _format_feed_name(unwrapped_s, sf.name)
            proposals.append(prop)
            unpaired_s.remove(sf.rel_path)
            unpaired_t.remove(tf.rel_path)

    # Level 3: Conservative token-boundary similarity suggestions ONLY (`NEEDS_REVIEW`, never `AUTO_PAIRED`)
    for sr in sorted(unpaired_s):
        if sr in ambiguous_src:
            continue
        sf = src_by_rel[sr]
        s_affix = sf.info.canonical_key
        s_tokens = _tokenize_stem(s_affix)
        if not s_tokens:
            continue
        scored_t: List[Tuple[float, _ScannedFile, str]] = []
        for tr in sorted(unpaired_t):
            tf = tgt_by_rel[tr]
            t_affix = tf.info.canonical_key
            t_tokens = _tokenize_stem(t_affix)
            if not t_tokens:
                continue
            inter = len(s_tokens & t_tokens)
            union = len(s_tokens | t_tokens)
            if inter > 0 and union > 0:
                jaccard = inter / union
                suffix_match = (
                    (len(s_affix) >= 4 and t_affix.endswith("_" + s_affix))
                    or (len(t_affix) >= 4 and s_affix.endswith("_" + t_affix))
                )
                if jaccard >= 0.50:
                    conf = round(min(0.84, (0.50 + 0.38 * jaccard) if suffix_match else (0.40 + 0.35 * jaccard)), 2)
                    note = (
                        f"Core dataset stem {s_affix!r} matched after stripping extract ID/timestamp and differing prefix; operator confirmation required"
                        if suffix_match
                        else "Token-boundary similarity suggestion only; fuzzy matches never auto-pair without operator review"
                    )
                    scored_t.append((conf, tf, note))
        if scored_t:
            scored_t.sort(key=lambda x: (-x[0], x[1].rel_path))
            top_conf, top_tf, top_note = scored_t[0]
            alts = [
                {"target_name": tf.name, "target_path": tf.abs_path, "confidence": sc}
                for sc, tf, _ in scored_t[:4]
            ]
            proposals.append(FolderPairProposal(
                pair_id=f"review_{len(proposals) + 1:02d}",
                feed_name=_format_feed_name(sf.info.canonical_key, sf.name),
                source_path=sf.abs_path,
                target_path=top_tf.abs_path,
                source_name=sf.name,
                target_name=top_tf.name,
                confidence=top_conf,
                rule="TOKEN_SIMILARITY_SUGGESTION",
                reason=top_note,
                status="NEEDS_REVIEW",
                included=False,
                alternatives=alts,
                normalized_source_key=sf.info.canonical_key,
                normalized_target_key=top_tf.info.canonical_key,
                source_rel_path=sf.rel_path,
                target_rel_path=top_tf.rel_path,
                removed_prefixes=list(sf.info.removed_prefixes),
                removed_env_aliases=list(sf.info.removed_env_aliases),
            ))
            conflict_reasons.setdefault(
                sf.abs_path,
                f"Different filename prefix/structure (closest candidate: {top_tf.name}; requires confirmation)",
            )

    proposals.sort(key=lambda p: (0 if p.status == "AUTO_PAIRED" else 1, p.feed_name.casefold(), p.source_name.casefold()))
    for idx, p in enumerate(proposals, 1):
        p.pair_id = f"pair_{idx:02d}"

    orphan_src = [src_by_rel[r].abs_path for r in sorted(unpaired_s)]
    orphan_tgt = [tgt_by_rel[r].abs_path for r in sorted(unpaired_t)]

    unmatched_reasons: Dict[str, str] = {}
    for sr in sorted(unpaired_s):
        sf = src_by_rel[sr]
        unmatched_reasons[sf.abs_path] = conflict_reasons.get(
            sf.abs_path,
            f"No matching target filename (normalized key={sf.info.canonical_key!r})",
        )
    for tr in sorted(unpaired_t):
        tf = tgt_by_rel[tr]
        unmatched_reasons[tf.abs_path] = conflict_reasons.get(
            tf.abs_path,
            f"No matching source filename (normalized key={tf.info.canonical_key!r})",
        )

    src_files_payload = [
        {
            "name": e.name,
            "path": e.abs_path,
            "rel_path": e.rel_path,
            "size_bytes": e.size_bytes,
            "normalized_key": e.info.canonical_key,
            "removed_prefixes": e.info.removed_prefixes,
            "removed_env_aliases": e.info.removed_env_aliases,
            "unmatched_reason": unmatched_reasons.get(e.abs_path),
        }
        for e in src_entries
    ]
    tgt_files_payload = [
        {
            "name": e.name,
            "path": e.abs_path,
            "rel_path": e.rel_path,
            "size_bytes": e.size_bytes,
            "normalized_key": e.info.canonical_key,
            "removed_prefixes": e.info.removed_prefixes,
            "removed_env_aliases": e.info.removed_env_aliases,
            "unmatched_reason": unmatched_reasons.get(e.abs_path),
        }
        for e in tgt_entries
    ]

    return {
        "proposals": proposals,
        "orphan_src": orphan_src,
        "orphan_tgt": orphan_tgt,
        "source_files": src_files_payload,
        "target_files": tgt_files_payload,
        "unsupported_source": unsupported_s,
        "unsupported_target": unsupported_t,
        "unmatched_reasons": unmatched_reasons,
        "effective_normalization": {
            "default_prefixes": [p.rstrip("_") for p in DEFAULT_KNOWN_PREFIXES],
            "custom_prefixes": eff_custom_prefixes,
            "environment_aliases": effective_envs,
        },
    }


def propose_directory_pairs(
    src_dir: str,
    tgt_dir: str,
    extra_prefixes: Sequence[str] = (),
    environment_aliases: Sequence[str] = (),
) -> Tuple[List[FolderPairProposal], List[str], List[str]]:
    """
    Deterministic multi-level folder file pairing between `src_dir` and `tgt_dir`.
    Backward-compatible tuple return: `(proposals, orphan_src, orphan_tgt)`.
    """
    details = discover_directory_pairs_detailed(
        src_dir, tgt_dir, extra_prefixes, environment_aliases
    )
    return details["proposals"], details["orphan_src"], details["orphan_tgt"]


def pair_directory_files(
    src_dir: str,
    tgt_dir: str,
    extra_prefixes: Sequence[str] = (),
) -> Tuple[List[Tuple[str, str, str]], List[str], List[str]]:
    """Legacy-compatible tuple wrapper returning only unambiguous AUTO_PAIRED pairs + unpaired lists."""
    proposals, orphan_src, orphan_tgt = propose_directory_pairs(src_dir, tgt_dir, extra_prefixes)
    auto_pairs = [
        (p.feed_name, p.source_path, p.target_path)
        for p in proposals
        if p.status == "AUTO_PAIRED" and p.included
    ]
    return auto_pairs, orphan_src, orphan_tgt


def validate_one_to_one_pairs(jobs: Sequence[Config]) -> None:
    """Ensure no two active batch pairs share the same source or target file."""
    seen_src: Dict[str, str] = {}
    seen_tgt: Dict[str, str] = {}
    errors: List[str] = []
    for idx, j in enumerate(jobs, 1):
        label = j.feed_name or f"Pair #{idx}"
        sa = os.path.normcase(os.path.abspath(j.path_a)) if j.path_a else ""
        tb = os.path.normcase(os.path.abspath(j.path_b)) if j.path_b else ""
        if not j.merge_shards:
            if sa in seen_src:
                errors.append(f"Source file {os.path.basename(j.path_a)!r} is claimed by both {seen_src[sa]!r} and {label!r}")
            else:
                seen_src[sa] = label
            if tb in seen_tgt:
                errors.append(f"Target file {os.path.basename(j.path_b)!r} is claimed by both {seen_tgt[tb]!r} and {label!r}")
            else:
                seen_tgt[tb] = label
    if errors:
        raise ConfigurationError("Batch pairing violates one-to-one mapping: " + "; ".join(errors))


# ==========================================================================
# MANIFEST & JOB LIST VALIDATION
# ==========================================================================
def _parse_bool_opt(val: Any, default: bool) -> bool:
    if val in (None, ""):
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("true", "1", "yes", "y"):
        return True
    if s in ("false", "0", "no", "n"):
        return False
    raise ConfigurationError(f"Invalid boolean value {val!r}")


def build_configs_from_dict_list(
    items: Sequence[Dict[str, Any]],
    base_cfg: Config,
    base_dir: Optional[str] = None,
    source_label: str = "Batch job",
) -> List[Config]:
    """Validate ALL job entries up front and collect all row-level errors together before execution."""
    if not items:
        raise ManifestValidationError([f"{source_label} contains zero job entries."])

    jobs: List[Config] = []
    errors: List[str] = []

    for idx, item in enumerate(items, 1):
        if not isinstance(item, dict):
            errors.append(f"Row #{idx}: expected mapping/object, got {type(item).__name__}")
            continue
        norm = {str(k).strip().lower(): v for k, v in item.items() if k is not None}
        src_val = norm.get("src") or norm.get("source") or norm.get("path_a")
        tgt_val = norm.get("tgt") or norm.get("target") or norm.get("path_b")
        if not src_val or not tgt_val:
            errors.append(f"Row #{idx}: missing required 'src' or 'tgt' field")
            continue

        merge_sh = False
        try:
            merge_sh = _parse_bool_opt(norm.get("merge_shards"), base_cfg.merge_shards)
        except Exception as exc:
            errors.append(f"Row #{idx}: {exc}")
            continue

        try:
            if merge_sh and any(ch in str(src_val) for ch in ("*", "?", ";", ",")):
                src_resolved = os.path.join(base_dir, str(src_val)) if (base_dir and not os.path.isabs(str(src_val))) else str(src_val)
            else:
                src_resolved = resolve_input_path(str(src_val), base_dir=base_dir)
        except Exception as exc:
            errors.append(f"Row #{idx} (src={src_val!r}): {exc}")
            src_resolved = ""

        try:
            if merge_sh and any(ch in str(tgt_val) for ch in ("*", "?", ";", ",")):
                tgt_resolved = os.path.join(base_dir, str(tgt_val)) if (base_dir and not os.path.isabs(str(tgt_val))) else str(tgt_val)
            else:
                tgt_resolved = resolve_input_path(str(tgt_val), base_dir=base_dir)
        except Exception as exc:
            errors.append(f"Row #{idx} (tgt={tgt_val!r}): {exc}")
            tgt_resolved = ""

        if not src_resolved or not tgt_resolved:
            continue

        try:
            feed_name = str(
                norm.get("name")
                or norm.get("feed")
                or norm.get("feed_name")
                or os.path.splitext(os.path.basename(src_resolved.rstrip("\\/*")))[0]
            )
            keys = split_multi_token(norm["keys"]) if norm.get("keys") not in (None, "", []) else list(base_cfg.key_columns)
            ignore = split_multi_token(norm["ignore"]) if norm.get("ignore") not in (None, "", []) else list(base_cfg.ignore_columns)
            ignore_pat = (
                split_multi_token(norm["ignore_patterns"])
                if norm.get("ignore_patterns") not in (None, "", [])
                else list(base_cfg.ignore_patterns)
            )
            include_c = (
                split_multi_token(norm["include_columns"])
                if norm.get("include_columns") not in (None, "", [])
                else list(base_cfg.include_columns)
            )
            cmap = parse_col_map_flexible(norm["col_map"]) if norm.get("col_map") else dict(base_cfg.col_map)
            abs_t = float(norm["abs_tol"]) if norm.get("abs_tol") not in (None, "") else base_cfg.abs_tol
            rel_t = float(norm["rel_tol"]) if norm.get("rel_tol") not in (None, "") else base_cfg.rel_tol
            d_mode = str(norm["dup_mode"]).strip().lower() if norm.get("dup_mode") not in (None, "") else base_cfg.dup_mode
            n_dates = _parse_bool_opt(norm.get("normalize_dates"), base_cfg.normalize_dates)
            n_bools = _parse_bool_opt(norm.get("normalize_booleans"), base_cfg.normalize_booleans)
            c_sens = _parse_bool_opt(norm.get("case_sensitive"), base_cfg.case_sensitive)
            n_trim = _parse_bool_opt(norm.get("no_trim"), base_cfg.no_trim)
            d_ord = str(norm["date_order"]).strip().upper() if norm.get("date_order") not in (None, "") else base_cfg.date_order
            exp_d = str(norm["export_diffs"]).strip() if norm.get("export_diffs") not in (None, "") else base_cfg.export_diffs

            job_cfg = replace(
                base_cfg,
                path_a=src_resolved,
                path_b=tgt_resolved,
                feed_name=feed_name,
                key_columns=keys,
                ignore_columns=ignore,
                ignore_patterns=ignore_pat,
                include_columns=include_c,
                col_map=cmap,
                abs_tol=abs_t,
                rel_tol=rel_t,
                dup_mode=d_mode,
                normalize_dates=n_dates,
                normalize_booleans=n_bools,
                case_sensitive=c_sens,
                no_trim=n_trim,
                date_order=d_ord,
                merge_shards=merge_sh,
                export_diffs=exp_d,
            )
            jobs.append(job_cfg)
        except Exception as exc:
            errors.append(f"Row #{idx}: {exc}")

    if errors:
        raise ManifestValidationError(errors)

    validate_one_to_one_pairs(jobs)
    return jobs


def load_manifest_jobs(manifest_path: str, base_cfg: Config) -> List[Config]:
    """Load and validate batch jobs from CSV, JSON, or YAML manifest."""
    if not os.path.isfile(manifest_path):
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")
    manifest_abs = os.path.abspath(manifest_path)
    manifest_dir = os.path.dirname(manifest_abs)
    low = manifest_abs.lower()

    raw_items: List[Dict[str, Any]] = []
    try:
        if low.endswith(".csv"):
            with open(manifest_abs, "r", encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                if not reader.fieldnames:
                    raise ManifestValidationError(["CSV manifest has no header row."])
                for row in reader:
                    norm_row = {
                        str(k).strip().lower(): (v.strip() if isinstance(v, str) else v)
                        for k, v in row.items()
                        if k is not None
                    }
                    if not any(norm_row.values()):
                        continue
                    raw_items.append(norm_row)
        elif low.endswith(".json"):
            with open(manifest_abs, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "jobs" in data:
                raw_items = list(data["jobs"])
            elif isinstance(data, list):
                raw_items = data
            else:
                raise ManifestValidationError(["JSON manifest must be a list of job objects or {'jobs': [...]}."])
        else:
            import yaml
            with open(manifest_abs, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if isinstance(data, dict) and "jobs" in data:
                raw_items = list(data["jobs"])
            elif isinstance(data, list):
                raw_items = data
            else:
                raise ManifestValidationError(["YAML manifest must be a list of job objects or {'jobs': [...]}."])
    except ManifestValidationError:
        raise
    except Exception as exc:
        raise ManifestValidationError([f"Failed to parse manifest {os.path.basename(manifest_abs)!r}: {exc}"]) from exc

    return build_configs_from_dict_list(
        raw_items, base_cfg, base_dir=manifest_dir, source_label=f"Manifest {os.path.basename(manifest_abs)}"
    )


# ==========================================================================
# SINGLE-PAIR EXECUTION
# ==========================================================================
def execute_single_pair(
    cfg: Config,
    *,
    pair_index: int = 1,
    total_pairs: int = 1,
    run_id: str = "cli_local",
    explicit_out_dir: Optional[str] = None,
    quiet_console: bool = False,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_check: Optional[CancelChecker] = None,
) -> PairRunResult:
    """Execute one Source-vs-Target reconciliation with full audit artifacts and isolated DuckDB resources."""
    start_time = dt.datetime.now()
    t_total = time.perf_counter()

    if not cfg.path_a or not cfg.path_b:
        err_msg = "ConfigurationError: Both Source (--src) and Target (--tgt) paths must be specified."
        return PairRunResult(
            index=pair_index,
            feed_name=cfg.feed_name or f"Pair_{pair_index}",
            status="ERROR",
            exit_code=1,
            source_file=cfg.path_a or "",
            target_file=cfg.path_b or "",
            elapsed_seconds=0.0,
            error_message=err_msg,
            error_class="ConfigurationError",
        )

    src_label = os.path.basename(cfg.path_a.rstrip("\\/*")) or "Source"
    src_file_base = re.sub(r"[^\w.-]+", "_", os.path.splitext(src_label)[0]).strip("_") or f"Pair_{pair_index}"
    tgt_label = os.path.basename(cfg.path_b.rstrip("\\/*")) or "Target"
    feed_name = cfg.feed_name or src_file_base

    if explicit_out_dir:
        version_dir = os.path.abspath(explicit_out_dir)
    else:
        _, version_dir = get_next_version_dir(os.path.abspath(cfg.output_dir), src_file_base)
    os.makedirs(version_dir, exist_ok=True)
    log_path = os.path.join(version_dir, f"{src_file_base}_Reconciliation_Execution.log")

    def _emit(phase_name: str, pct: float, rows_done: int = 0, note: str = "") -> None:
        if progress_cb:
            elapsed = max(0.001, time.perf_counter() - t_total)
            progress_cb({
                "phase": phase_name,
                "pair_index": pair_index,
                "total_pairs": total_pairs,
                "feed_name": feed_name,
                "percent": round(pct, 1),
                "rows_processed": rows_done,
                "rows_per_sec": round(rows_done / elapsed, 1) if rows_done > 0 else 0.0,
                "elapsed_seconds": round(elapsed, 3),
                "note": note,
            })

    with tee_stdout(log_path, quiet_console=quiet_console):
        try:
            return _execute_single_inner(
                cfg=cfg,
                pair_index=pair_index,
                total_pairs=total_pairs,
                run_id=run_id,
                feed_name=feed_name,
                start_time=start_time,
                t_total=t_total,
                version_dir=version_dir,
                log_path=log_path,
                src_file_name=src_label,
                src_file_base=src_file_base,
                tgt_file_name=tgt_label,
                emit=_emit,
                cancel_check=cancel_check,
            )
        except DuplicateKeyError as exc:
            msg = str(exc)
            print(f"\n❌ Duplicate key policy failure: {msg}", flush=True)
            _emit("POLICY_FAILED", 100.0, note=msg)
            return PairRunResult(
                index=pair_index,
                feed_name=feed_name,
                status="FAIL",
                exit_code=2,
                source_file=cfg.path_a,
                target_file=cfg.path_b,
                duplicates_src=exc.duplicates_src,
                duplicates_tgt=exc.duplicates_tgt,
                total_discrepancies=exc.duplicates_src + exc.duplicates_tgt,
                elapsed_seconds=time.perf_counter() - t_total,
                log_path=log_path,
                error_message=msg,
                error_class="DuplicateKeyError",
                peak_rss_mb=_measure_rss_mb(),
            )
        except KeyReviewRequiredError as exc:
            msg = str(exc)
            print(f"\n⚠️ Auto-PK review required: {msg}", flush=True)
            _emit("KEY_REVIEW_REQUIRED", 100.0, note=msg)
            return PairRunResult(
                index=pair_index,
                feed_name=feed_name,
                status="ERROR",
                exit_code=1,
                source_file=cfg.path_a,
                target_file=cfg.path_b,
                elapsed_seconds=time.perf_counter() - t_total,
                log_path=log_path,
                error_message=msg,
                error_class="KeyReviewRequiredError",
                peak_rss_mb=_measure_rss_mb(),
            )
        except Exception as exc:
            tb = traceback.format_exc()
            msg = f"{type(exc).__name__}: {exc}"
            print(f"\n❌ Run failed: {msg}\n{tb}", flush=True)
            _emit("ERROR", 100.0, note=msg)
            return PairRunResult(
                index=pair_index,
                feed_name=feed_name,
                status="ERROR",
                exit_code=1,
                source_file=cfg.path_a,
                target_file=cfg.path_b,
                elapsed_seconds=time.perf_counter() - t_total,
                log_path=log_path,
                error_message=msg,
                error_class=type(exc).__name__,
                peak_rss_mb=_measure_rss_mb(),
            )


def _execute_single_inner(
    *,
    cfg: Config,
    pair_index: int,
    total_pairs: int,
    run_id: str,
    feed_name: str,
    start_time: dt.datetime,
    t_total: float,
    version_dir: str,
    log_path: str,
    src_file_name: str,
    src_file_base: str,
    tgt_file_name: str,
    emit,
    cancel_check: Optional[CancelChecker],
) -> PairRunResult:
    bar = "=" * 74
    print(bar, flush=True)
    print(f" Feed: {feed_name} | Run ID: {run_id} | Started: {start_time.strftime('%Y-%m-%d %H:%M:%S')}", flush=True)
    print(f" Engine: ReconForge v{ENGINE_VERSION} / DuckDB v{duckdb.__version__}", flush=True)
    print(f" Output Folder: {version_dir}", flush=True)
    print(f"{bar}\n", flush=True)

    timings: Dict[str, float] = {}
    peak_rss = _measure_rss_mb()

    def _track_rss() -> None:
        nonlocal peak_rss
        peak_rss = max(peak_rss, _measure_rss_mb())

    spill_dir = tempfile.mkdtemp(prefix="duckdb_spill_", dir=version_dir)
    work_db_path = os.path.join(spill_dir, "recon_work.duckdb")
    con = duckdb.connect(work_db_path)
    succeeded = False

    try:
        con.execute(f"SET memory_limit = {qlit(cfg.memory_limit)}")
        con.execute(f"SET temp_directory = {qlit(spill_dir)}")
        eff_threads = cfg.threads if cfg.threads > 0 else min(8, max(1, os.cpu_count() or 4))
        con.execute(f"SET threads = {int(eff_threads)}")

        # 1. Inspect / Create Streaming Input Views (single-pass shard union + structural CSV repair)
        emit("INGESTING", 8.0, note="Preparing streaming input relations")
        print("Preparing streaming input relations...", flush=True)
        t0 = time.perf_counter()
        src_ingest = create_input_view(con, cfg.path_a, "src_input_view", "source", cfg, spill_dir)
        tgt_ingest = create_input_view(con, cfg.path_b, "tgt_input_view", "target", cfg, spill_dir)
        timings["ingest_seconds"] = round(time.perf_counter() - t0, 4)
        _track_rss()

        count_a = src_ingest.loaded_row_count
        count_b = tgt_ingest.loaded_row_count
        print(
            f"   ↳ Source ({src_ingest.format}, {src_ingest.encoding}): {count_a:,} loaded rows × {len(src_ingest.canonical_headers)} cols",
            flush=True,
        )
        print(
            f"   ↳ Target ({tgt_ingest.format}, {tgt_ingest.encoding}): {count_b:,} loaded rows × {len(tgt_ingest.canonical_headers)} cols",
            flush=True,
        )
        if src_ingest.repaired_wide_rows or src_ingest.padded_short_rows or src_ingest.quarantined_rows:
            print(
                f"   ⚠️ Source ingestion issues: wide_repaired={src_ingest.repaired_wide_rows:,}, "
                f"short_padded={src_ingest.padded_short_rows:,}, quarantined={src_ingest.quarantined_rows:,}",
                flush=True,
            )
        if tgt_ingest.repaired_wide_rows or tgt_ingest.padded_short_rows or tgt_ingest.quarantined_rows:
            print(
                f"   ⚠️ Target ingestion issues: wide_repaired={tgt_ingest.repaired_wide_rows:,}, "
                f"short_padded={tgt_ingest.padded_short_rows:,}, quarantined={tgt_ingest.quarantined_rows:,}",
                flush=True,
            )

        # Persist ingestion_issues.json whenever repairs, quarantines, or encoding fallbacks occurred
        ingestion_issues_path = ""
        all_issues = [i.to_dict() for i in src_ingest.issues] + [i.to_dict() for i in tgt_ingest.issues]
        if all_issues:
            ingestion_issues_path = os.path.join(version_dir, f"{src_file_base}_ingestion_issues.json")
            write_json_file(
                ingestion_issues_path,
                {
                    "schema_version": SUMMARY_SCHEMA_VERSION,
                    "feed_name": feed_name,
                    "source_summary": {
                        "repaired_wide_rows": src_ingest.repaired_wide_rows,
                        "padded_short_rows": src_ingest.padded_short_rows,
                        "quarantined_rows": src_ingest.quarantined_rows,
                        "encoding": src_ingest.encoding,
                        "encoding_method": src_ingest.encoding_method,
                    },
                    "target_summary": {
                        "repaired_wide_rows": tgt_ingest.repaired_wide_rows,
                        "padded_short_rows": tgt_ingest.padded_short_rows,
                        "quarantined_rows": tgt_ingest.quarantined_rows,
                        "encoding": tgt_ingest.encoding,
                        "encoding_method": tgt_ingest.encoding_method,
                    },
                    "issues": all_issues,
                },
            )

        if cancel_check and cancel_check():
            raise ReconEngineError("Reconciliation cancelled by user request.")

        # Validate column mapping BEFORE any table materialization or mutation
        mapped_src_headers, effective_renames = validate_and_plan_column_mapping(
            src_ingest.canonical_headers, tgt_ingest.canonical_headers, cfg.col_map
        )
        # Build mapped display header map for Source so original header casing is preserved in Excel
        src_display_map: Dict[str, str] = {}
        for orig_c in src_ingest.canonical_headers:
            dest_c = effective_renames.get(orig_c, orig_c)
            if dest_c != orig_c:
                src_display_map[dest_c] = src_ingest.header_map.get(orig_c, orig_c)
            else:
                src_display_map[dest_c] = src_ingest.header_map.get(orig_c, orig_c)
        tgt_display_map = dict(tgt_ingest.header_map)

        # 2. Single-pass CTAS Vectorized Normalization directly from streaming views
        emit("NORMALIZING", 25.0, rows_done=count_a + count_b, note="Vectorized canonical normalization")
        t0 = time.perf_counter()
        con.execute("SET preserve_insertion_order = false")
        headers_a = materialize_normalized_from_view(
            con, "src_input_view", "src_norm", src_ingest.canonical_headers, effective_renames, cfg
        )
        headers_b = materialize_normalized_from_view(
            con, "tgt_input_view", "tgt_norm", tgt_ingest.canonical_headers, {}, cfg
        )
        timings["normalize_seconds"] = round(time.perf_counter() - t0, 4)
        _track_rss()

        # 3. Primary Keys (User-verified or Auto-PK with sampled fast-path + exact verification)
        emit("DISCOVERING_KEYS", 42.0, rows_done=count_a + count_b, note="Evaluating primary keys")
        t0 = time.perf_counter()
        set_a, set_b = set(headers_a), set(headers_b)
        if cfg.key_columns:
            keys = list(cfg.key_columns)
            print(f"\n🔑 Validating User-Defined Primary Key(s): {keys}", flush=True)
            verify_user_keys(con, "src_norm", "tgt_norm", headers_a, headers_b, keys, count_a, count_b)
        else:
            ignore_set = set(cfg.ignore_columns)
            include_set = set(cfg.include_columns)
            common_pk_candidates = [
                c for c in headers_a
                if c in set_b and not is_column_ignored(c, ignore_set, cfg.ignore_patterns, include_set, set())
            ]
            keys, _, _ = discover_primary_keys(
                con, "src_norm", "tgt_norm", common_pk_candidates, count_a, count_b, cfg
            )
        timings["pk_discovery_seconds"] = round(time.perf_counter() - t0, 4)
        _track_rss()

        val_cols, only_src_cols, only_tgt_cols = resolve_compared_columns(headers_a, headers_b, keys, cfg)
        if only_src_cols or only_tgt_cols:
            print("\n⚠️ Schema drift - columns present in only one file are NOT compared:", flush=True)
            if only_src_cols:
                print(f"   ↳ Only in Source: {only_src_cols}", flush=True)
            if only_tgt_cols:
                print(f"   ↳ Only in Target: {only_tgt_cols}", flush=True)

        # 4. Out-of-Core Key Alignment & Vectorized Value Comparison
        emit("COMPARING", 58.0, rows_done=count_a + count_b, note=f"Comparing {len(val_cols)} columns")
        print("\nAligning composite keys & executing vectorized column comparisons...", flush=True)
        t0 = time.perf_counter()
        rc = reconcile_duckdb(
            con, "src_norm", "tgt_norm", keys, val_cols, count_a, count_b, cfg, cancel_check=cancel_check
        )
        timings["reconcile_seconds"] = round(time.perf_counter() - t0, 4)
        _track_rss()

        # 5. Materialize raw values ONCE for discrepancy + matched-sample rows, then run Diagnostics & Control Totals
        emit("DIAGNOSING", 74.0, rows_done=count_a + count_b, note="Classifying drift patterns and control totals")
        t0 = time.perf_counter()
        raw_src_cache, raw_tgt_cache = materialize_needed_raw_rows(
            con, "src_norm", "src_norm_raw_view", "tgt_norm_raw_view", keys, cfg.matched_sample_rows
        )
        diagnostics = run_drift_diagnostics(
            con=con,
            mismatch_table="mismatch_pairs",
            src_norm="src_norm",
            tgt_norm="tgt_norm",
            src_raw_view=raw_src_cache,
            tgt_raw_view=raw_tgt_cache,
            col_counts=rc.col_counts,
            cfg=cfg,
        )
        masked_pii_columns = (
            resolve_pii_masked_columns(val_cols, cfg, keys)
            if cfg.pii_mask_enabled
            else set()
        )
        if masked_pii_columns:
            diagnostics = [
                replace(
                    diagnostic,
                    evidence_summary="PII example values are masked; aggregate pattern evidence is retained.",
                    example_source=mask_pii_value_py(diagnostic.example_source) or "",
                    example_target=mask_pii_value_py(diagnostic.example_target) or "",
                    example_transform="PII example values are masked.",
                    explanation="PII example values are masked; review aggregate pattern evidence only.",
                )
                if diagnostic.column.strip().upper() in masked_pii_columns
                else diagnostic
                for diagnostic in diagnostics
            ]
        aggregates = compute_column_aggregates(con, "src_norm", "tgt_norm", val_cols, count_a, count_b, cfg)
        timings["diagnostics_and_aggregates_seconds"] = round(time.perf_counter() - t0, 4)
        _track_rss()

        # 6. Exact Metrics & Discrepancy Accounting (no silent loss of invalid keys or quarantined rows!)
        unique_keys_evaluated = rc.count_matched + rc.count_value_mismatch + rc.count_only_src + rc.count_only_tgt
        invalid_keys_total = rc.invalid_key_src_count + rc.invalid_key_tgt_count
        quarantined_total = src_ingest.quarantined_rows + tgt_ingest.quarantined_rows
        total_discrepancies = (
            rc.count_value_mismatch
            + rc.count_only_src
            + rc.count_only_tgt
            + rc.dup_a_count
            + rc.dup_b_count
            + invalid_keys_total
            + quarantined_total
        )

        if unique_keys_evaluated > 0:
            overall_match_rate_pct = rc.count_matched / unique_keys_evaluated * 100.0
        else:
            overall_match_rate_pct = 100.0 if total_discrepancies == 0 else 0.0

        mismatch_rate_pct = 100.0 - overall_match_rate_pct

        print(
            f"📊 Overall Unique-Key Match Rate: {overall_match_rate_pct:.2f}% "
            f"({rc.count_matched:,} / {unique_keys_evaluated:,} matched; total discrepancies={total_discrepancies:,})",
            flush=True,
        )

        # 7. Persist Queryable Diff Store (`pair_diffs.duckdb`) & Exports
        emit("EXPORTING", 88.0, rows_done=count_a + count_b, note="Persisting diff store and audit reports")
        t0 = time.perf_counter()
        con.execute("SET preserve_insertion_order = true")

        status_counts = {
            "VALUE_MISMATCH": rc.count_value_mismatch,
            "ONLY_IN_SRC": rc.count_only_src,
            "ONLY_IN_TGT": rc.count_only_tgt,
            "DUPLICATE_IN_SOURCE_A": rc.dup_a_count,
            "DUPLICATE_IN_TARGET_B": rc.dup_b_count,
            "INVALID_KEY_IN_SOURCE_A": rc.invalid_key_src_count,
            "INVALID_KEY_IN_TARGET_B": rc.invalid_key_tgt_count,
        }
        stored_discrepancy_rows = sum(status_counts.values())

        diff_db_path = ""
        if cfg.persist_diff_db:
            diff_db_target = os.path.join(version_dir, "pair_diffs.duckdb")
            diff_meta = {
                "run_id": run_id,
                "pair_index": pair_index,
                "feed_name": feed_name,
                "keys": list(keys),
                "compared_columns": list(val_cols),
                "src_header_map": src_display_map,
                "tgt_header_map": tgt_display_map,
                "status_counts": status_counts,
                "column_mismatches": rc.col_counts,
                "total_discrepancies_stored": stored_discrepancy_rows,
                "pii_mask_enabled": cfg.pii_mask_enabled,
            }
            diff_db_path = persist_pair_diff_database(
                con=con,
                diff_db_path=diff_db_target,
                src_norm="src_norm",
                tgt_norm="tgt_norm",
                src_raw_view=raw_src_cache,
                tgt_raw_view=raw_tgt_cache,
                keys=keys,
                val_cols=val_cols,
                metadata=diff_meta,
                cfg=cfg,
            )

        export_target = cfg.export_diffs
        full_diffs_written = ""
        if export_target:
            if os.path.isdir(export_target):
                export_target = os.path.join(export_target, f"{src_file_base}_full_diffs.parquet")
            if stored_discrepancy_rows > 0:
                full_diffs_written = export_all_diffs(
                    con=con,
                    export_path=export_target,
                    src_norm="src_norm",
                    tgt_norm="tgt_norm",
                    src_raw_view=raw_src_cache,
                    tgt_raw_view=raw_tgt_cache,
                    keys=keys,
                    val_cols=val_cols,
                    cfg=cfg,
                )

        take = plan_sample(status_counts, rc.count_matched, cfg, version_dir)
        sample_rows, sample_norm_rows = collect_excel_sample(
            con=con,
            src_norm="src_norm",
            tgt_norm="tgt_norm",
            src_raw_view=raw_src_cache,
            tgt_raw_view=raw_tgt_cache,
            keys=keys,
            val_cols=val_cols,
            take=take,
            cfg=cfg,
        )

        end_dt = dt.datetime.now()
        end_timestamp = end_dt.strftime("%Y-%m-%d %H:%M:%S")
        start_timestamp = start_time.strftime("%Y-%m-%d %H:%M:%S")
        tol_desc = (
            f"abs_tol={cfg.abs_tol}, rel_tol={cfg.rel_tol}"
            + (f" (+{len(cfg.col_tolerances)} col overrides)" if cfg.col_tolerances else "")
            if (cfg.abs_tol or cfg.rel_tol or cfg.col_tolerances)
            else "Exact (0 tolerance)"
        )
        is_sampled_excel = stored_discrepancy_rows > len(sample_rows)
        sample_note = (
            f"Sampled ({len(sample_rows):,} of {stored_discrepancy_rows:,} discrepancies shown; cap={cfg.max_sample_rows:,}; "
            f"full details in pair_diffs.duckdb / full diff export)"
            if is_sampled_excel
            else f"Complete ({len(sample_rows):,} rows shown; cap={cfg.max_sample_rows:,})"
        )

        summary_rows = [
            ["Reconciliation Summary", ""],
            ["Feed Name", feed_name],
            ["Run ID", run_id],
            ["Validation Start Timestamp", start_timestamp],
            ["Validation End Timestamp", end_timestamp],
            ["Execution Engine", f"ReconForge v{ENGINE_VERSION} (DuckDB v{duckdb.__version__})"],
            ["Excel Report Sample Policy", sample_note],
            ["", ""],
            ["Source Input", src_file_name],
            ["Source SHA-256", src_ingest.sha256],
            ["Target Input", tgt_file_name],
            ["Target SHA-256", tgt_ingest.sha256],
            ["Primary Key / UID Column(s)", ", ".join(src_display_map.get(k, k) for k in keys)],
            ["Duplicate Handling Mode", cfg.dup_mode],
            ["Numeric Tolerance", tol_desc],
            ["Date Policy", f"normalize_dates={cfg.normalize_dates} ({cfg.date_order})"],
            ["PII Presentation Masking", "Enabled" if cfg.pii_mask_enabled else "Disabled"],
            ["", ""],
            ["Total Rows - Source File A", count_a],
            ["Total Rows - Target File B", count_b],
            ["Key Match Rate (Aligned / Max Rows)", f"{rc.key_match_rate_pct:.2f}%"],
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
            ["Invalid / Null-Key Rows Isolated", invalid_keys_total],
            ["   ↳ Invalid Keys in Source File A", rc.invalid_key_src_count],
            ["   ↳ Invalid Keys in Target File B", rc.invalid_key_tgt_count],
            ["Quarantined Malformed Rows", quarantined_total],
            ["Total Discrepancies", total_discrepancies],
        ]

        top_diag_by_col: Dict[str, Tuple[str, str]] = {}
        for d in diagnostics:
            if d.column not in top_diag_by_col:
                top_diag_by_col[d.column] = (d.classifier_id, f"{d.confidence_pct:.1f}%")

        n_pairs = max(rc.aligned_count, 1)
        sorted_mismatches = sorted(rc.col_counts.items(), key=lambda kv: kv[1], reverse=True)
        profile_rows: List[Tuple[Any, ...]] = []
        for c, cnt in sorted_mismatches:
            ex_keys, ex_src, ex_tgt = rc.col_examples[c]
            display_keys = [
                mask_pii_value_py(key) or ""
                if index < len(keys) and keys[index].strip().upper() in masked_pii_columns
                else key
                for index, key in enumerate(ex_keys)
            ]
            pat_id, pat_conf = top_diag_by_col.get(c, ("-", "-"))
            disp_c = src_display_map.get(c, tgt_display_map.get(c, c))
            profile_rows.append((
                disp_c, cnt, f"{cnt / n_pairs * 100:.2f}%", pat_id, pat_conf, ", ".join(display_keys), ex_src, ex_tgt
            ))

        top_cols_str = ", ".join(f"{c} ({cnt:,})" for c, cnt in sorted_mismatches[:5])

        excel_filename = f"{src_file_base}_Reconciliation_Report.xlsx"
        excel_path = os.path.join(version_dir, excel_filename)
        write_excel_report(
            excel_path,
            summary=summary_rows,
            keys=keys,
            val_cols=val_cols,
            rows=sample_rows,
            norm_rows=sample_norm_rows,
            profile=profile_rows,
            aggregates=aggregates,
            only_src_cols=only_src_cols,
            only_tgt_cols=only_tgt_cols,
            src_header_map=src_display_map,
            tgt_header_map=tgt_display_map,
            cfg=cfg,
        )
        timings["export_seconds"] = round(time.perf_counter() - t0, 4)
        _track_rss()

        elapsed = time.perf_counter() - t_total
        timings["total_seconds"] = round(elapsed, 4)

        # Invalid keys or quarantined rows never silently pass under mismatch_rate_pct unless 0
        passed = (
            (invalid_keys_total == 0)
            and (quarantined_total == 0)
            and ((total_discrepancies == 0) or (mismatch_rate_pct <= cfg.max_mismatch_pct))
        )
        status_str = "PASS" if passed else "FAIL"
        summary_json_path = os.path.join(version_dir, f"{src_file_base}_summary.json")
        audit_html_path = os.path.join(version_dir, "audit_certificate.html") if cfg.generate_html_certificate else ""

        pair_result = PairRunResult(
            index=pair_index,
            feed_name=feed_name,
            status=status_str,
            exit_code=0 if passed else 2,
            source_file=cfg.path_a,
            target_file=cfg.path_b,
            keys=list(keys),
            source_rows=count_a,
            target_rows=count_b,
            unique_keys_evaluated=unique_keys_evaluated,
            matched=rc.count_matched,
            value_mismatch=rc.count_value_mismatch,
            only_in_src=rc.count_only_src,
            only_in_tgt=rc.count_only_tgt,
            duplicates_src=rc.dup_a_count,
            duplicates_tgt=rc.dup_b_count,
            total_discrepancies=total_discrepancies,
            key_match_rate_pct=round(rc.key_match_rate_pct, 4),
            overall_match_rate_pct=round(overall_match_rate_pct, 4),
            schema_drift_count=len(only_src_cols) + len(only_tgt_cols),
            top_mismatched_cols=top_cols_str,
            elapsed_seconds=round(elapsed, 4),
            excel_report=excel_path,
            summary_json=summary_json_path,
            log_path=log_path,
            valid_key_rows_src=rc.valid_key_rows_src,
            valid_key_rows_tgt=rc.valid_key_rows_tgt,
            distinct_keys_src=rc.distinct_keys_src,
            distinct_keys_tgt=rc.distinct_keys_tgt,
            aligned_records=rc.aligned_count,
            invalid_keys_src=rc.invalid_key_src_count,
            invalid_keys_tgt=rc.invalid_key_tgt_count,
            quarantined_src=src_ingest.quarantined_rows,
            quarantined_tgt=tgt_ingest.quarantined_rows,
            repaired_rows_src=src_ingest.repaired_wide_rows + src_ingest.padded_short_rows,
            repaired_rows_tgt=tgt_ingest.repaired_wide_rows + tgt_ingest.padded_short_rows,
            diff_db_path=diff_db_path,
            audit_html_path=audit_html_path,
            full_diffs_path=full_diffs_written,
            ingestion_issues_path=ingestion_issues_path,
            source_sha256=src_ingest.sha256,
            target_sha256=tgt_ingest.sha256,
            config_fingerprint=cfg.fingerprint(),
            source_schema_fingerprint=src_ingest.schema_fingerprint,
            target_schema_fingerprint=tgt_ingest.schema_fingerprint,
            compared_columns=list(val_cols),
            schema_drift={"only_in_source": only_src_cols, "only_in_target": only_tgt_cols},
            column_mismatches=dict(rc.col_counts),
            diagnostics=[d.to_dict() for d in diagnostics],
            aggregates=[a.to_dict() for a in aggregates],
            peak_rss_mb=peak_rss,
            timings=timings,
        )

        if cfg.generate_html_certificate:
            write_audit_certificate_html(
                audit_html_path,
                run_id=run_id,
                result=pair_result,
                src_ingest=src_ingest,
                tgt_ingest=tgt_ingest,
                aggregates=aggregates,
                diagnostics=diagnostics,
                sample_rows=sample_rows[:15],
                cfg=cfg,
                duckdb_version=duckdb.__version__,
            )

        write_json_file(
            summary_json_path,
            {
                "schema_version": SUMMARY_SCHEMA_VERSION,
                "engine_version": ENGINE_VERSION,
                "duckdb_version": duckdb.__version__,
                "run_id": run_id,
                "feed_name": feed_name,
                "status": status_str,
                "exit_code": pair_result.exit_code,
                "start_timestamp": start_timestamp,
                "end_timestamp": end_timestamp,
                "elapsed_seconds": round(elapsed, 3),
                "peak_rss_mb": peak_rss,
                "timings": timings,
                "source_file": cfg.path_a,
                "target_file": cfg.path_b,
                "fingerprints": {
                    "source_sha256": src_ingest.sha256,
                    "target_sha256": tgt_ingest.sha256,
                    "source_schema_fingerprint": src_ingest.schema_fingerprint,
                    "target_schema_fingerprint": tgt_ingest.schema_fingerprint,
                    "config_fingerprint": cfg.fingerprint(),
                },
                "keys": list(keys),
                "compared_columns": list(val_cols),
                "schema_drift": {"only_in_source": only_src_cols, "only_in_target": only_tgt_cols},
                "kpi_definitions": KPI_DEFINITIONS,
                "metrics": {
                    "source_rows": count_a,
                    "target_rows": count_b,
                    "valid_key_rows_src": rc.valid_key_rows_src,
                    "valid_key_rows_tgt": rc.valid_key_rows_tgt,
                    "distinct_keys_src": rc.distinct_keys_src,
                    "distinct_keys_tgt": rc.distinct_keys_tgt,
                    "aligned_records": rc.aligned_count,
                    "unique_keys_evaluated": unique_keys_evaluated,
                    "matched": rc.count_matched,
                    "value_mismatch": rc.count_value_mismatch,
                    "only_in_src": rc.count_only_src,
                    "only_in_tgt": rc.count_only_tgt,
                    "duplicates_src": rc.dup_a_count,
                    "duplicates_tgt": rc.dup_b_count,
                    "invalid_keys_src": rc.invalid_key_src_count,
                    "invalid_keys_tgt": rc.invalid_key_tgt_count,
                    "repaired_rows_src": pair_result.repaired_rows_src,
                    "repaired_rows_tgt": pair_result.repaired_rows_tgt,
                    "quarantined_src": src_ingest.quarantined_rows,
                    "quarantined_tgt": tgt_ingest.quarantined_rows,
                    "total_discrepancies": total_discrepancies,
                    "key_match_rate_pct": round(rc.key_match_rate_pct, 4),
                    "overall_match_rate_pct": round(overall_match_rate_pct, 4),
                },
                "approx_tolerance_fallback_cols": rc.approx_tolerance_fallback_cols,
                "column_mismatches": rc.col_counts,
                "diagnostics": pair_result.diagnostics,
                "aggregates": pair_result.aggregates,
                "ingestion": {
                    "source": {
                        "format": src_ingest.format,
                        "encoding": src_ingest.encoding,
                        "encoding_method": src_ingest.encoding_method,
                        "delimiter": src_ingest.delimiter,
                        "shards": [s.to_dict() for s in src_ingest.shards],
                    },
                    "target": {
                        "format": tgt_ingest.format,
                        "encoding": tgt_ingest.encoding,
                        "encoding_method": tgt_ingest.encoding_method,
                        "delimiter": tgt_ingest.delimiter,
                        "shards": [s.to_dict() for s in tgt_ingest.shards],
                    },
                },
                "artifacts": {
                    "excel_report": excel_path,
                    "summary_json": summary_json_path,
                    "execution_log": log_path,
                    "audit_certificate_html": audit_html_path or None,
                    "diff_db": diff_db_path or None,
                    "full_diffs_export": full_diffs_written or None,
                    "ingestion_issues_json": ingestion_issues_path or None,
                },
            },
        )

        emit("COMPLETED", 100.0, rows_done=count_a + count_b, note=f"Completed [{status_str}]")
        print(f" Saved Excel: {excel_path}", flush=True)
        print(f" Saved JSON Summary: {summary_json_path}", flush=True)
        if audit_html_path:
            print(f" Saved HTML Audit Record: {audit_html_path}", flush=True)
        print(f"\n✅ Completed [{status_str}] in {elapsed:.2f}s -> {version_dir}", flush=True)

        succeeded = True
        return pair_result
    finally:
        try:
            con.close()
        except Exception:
            pass
        if succeeded:
            shutil.rmtree(spill_dir, ignore_errors=True)
        else:
            # Remove bulky temporary DuckDB work database while retaining staged diagnostics if small
            for fn in ("recon_work.duckdb", "recon_work.duckdb.wal", "recon_work.duckdb.tmp"):
                fp = os.path.join(spill_dir, fn)
                if os.path.exists(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass
            shutil.rmtree(spill_dir, ignore_errors=True)


# ==========================================================================
# PARALLEL WORKER BUDGETING & BATCH ORCHESTRATION
# ==========================================================================
def plan_worker_resource_budget(base_cfg: Config, num_jobs: int) -> Tuple[int, str, int]:
    """
    Enforce total memory and CPU budget across concurrent workers:
    `worker_count * worker_memory_limit <= total_memory_budget_bytes`.
    Returns (worker_count, per_worker_memory_limit, per_worker_threads).
    """
    requested_workers = max(1, min(int(base_cfg.parallel_jobs), max(num_jobs, 1)))
    per_worker_bytes = parse_memory_limit_bytes(base_cfg.memory_limit)
    budget_bytes = base_cfg.total_memory_budget_bytes or get_system_memory_budget_bytes()

    if requested_workers == 1:
        capped_bytes = min(per_worker_bytes, budget_bytes)
        mem_str = base_cfg.memory_limit if capped_bytes == per_worker_bytes else format_memory_limit_bytes(capped_bytes)
        threads = base_cfg.threads if base_cfg.threads > 0 else min(8, max(1, os.cpu_count() or 4))
        return 1, mem_str, threads

    # When multiple workers requested, fit within total budget without dropping below 128MB/worker
    min_worker_bytes = 128 * 1024 * 1024
    max_affordable_workers = max(1, budget_bytes // min_worker_bytes)
    worker_count = min(requested_workers, max_affordable_workers)

    if worker_count * per_worker_bytes > budget_bytes:
        adjusted_bytes = max(min_worker_bytes, budget_bytes // worker_count)
        mem_str = format_memory_limit_bytes(adjusted_bytes)
    else:
        mem_str = base_cfg.memory_limit

    cpu_total = max(1, os.cpu_count() or 4)
    threads = base_cfg.threads if base_cfg.threads > 0 else max(1, cpu_total // worker_count)
    return worker_count, mem_str, threads


def _parallel_pair_worker(args: Tuple[Config, int, int, str, str]) -> PairRunResult:
    """Top-level picklable worker entry point for Windows ProcessPoolExecutor."""
    job_cfg, idx, total_pairs, run_id, pair_dir = args
    return execute_single_pair(
        job_cfg,
        pair_index=idx,
        total_pairs=total_pairs,
        run_id=run_id,
        explicit_out_dir=pair_dir,
        quiet_console=True,
    )


def run_bulk_batch_detailed(
    base_cfg: Config,
    jobs: Sequence[Config],
    *,
    unpaired_src: Sequence[str] = (),
    unpaired_tgt: Sequence[str] = (),
    ambiguous_candidates: Sequence[Dict[str, Any]] = (),
    source_desc: str = "",
    target_desc: str = "",
    run_id: str = "cli_batch",
    explicit_batch_dir: Optional[str] = None,
    quiet_console: bool = False,
    progress_cb: Optional[ProgressCallback] = None,
    cancel_check: Optional[CancelChecker] = None,
) -> BatchRunResult:
    """Execute N reconciliation pairs with bounded worker resources and isolated fault handling."""
    validate_one_to_one_pairs(jobs)

    batch_start = dt.datetime.now()
    t0 = time.perf_counter()

    if explicit_batch_dir:
        batch_dir = os.path.abspath(explicit_batch_dir)
    else:
        _, batch_dir = get_next_version_dir(os.path.abspath(base_cfg.output_dir), "Batch_Reconciliation")
    os.makedirs(batch_dir, exist_ok=True)
    batch_log = os.path.join(batch_dir, "Batch_Execution.log")

    worker_count, worker_mem_limit, worker_threads = plan_worker_resource_budget(base_cfg, len(jobs))

    with tee_stdout(batch_log, quiet_console=quiet_console):
        bar = "#" * 78
        print(bar, flush=True)
        print(f" BULK RECONCILIATION STARTED: {batch_start.strftime('%Y-%m-%d %H:%M:%S')} (Run ID: {run_id})", flush=True)
        print(
            f" Total Paired Feeds: {len(jobs)} | Workers: {worker_count} "
            f"(mem/worker={worker_mem_limit}, threads/worker={worker_threads})",
            flush=True,
        )
        if unpaired_src or unpaired_tgt or ambiguous_candidates:
            print(
                f" ⚠️ Unpaired/Ambiguous Files: Source={len(unpaired_src)}, "
                f"Target={len(unpaired_tgt)}, NeedsReview={len(ambiguous_candidates)}",
                flush=True,
            )
        print(f" Batch Output Folder: {batch_dir}", flush=True)
        print(f"{bar}\n", flush=True)

        prepared: List[Tuple[Config, int, int, str, str]] = []
        for idx, j in enumerate(jobs, 1):
            safe_feed = re.sub(r"[^\w.-]+", "_", j.feed_name or f"Feed_{idx}").strip("_")
            pair_dir = os.path.join(batch_dir, f"{idx:02d}_{safe_feed}")
            # Resolve batch-directory export_diffs per pair so pairs don't overwrite a single file
            pair_export = j.export_diffs
            if pair_export and (os.path.isdir(pair_export) or len(jobs) > 1 and not os.path.splitext(pair_export)[1]):
                pair_export = os.path.join(pair_export, f"{idx:02d}_{safe_feed}_full_diffs.parquet")
            elif not pair_export and base_cfg.persist_diff_db:
                # Always make full Parquet diffs downloadable per pair inside pair_dir when discrepancies exist
                pair_export = os.path.join(pair_dir, f"{safe_feed}_full_diffs.parquet")
            adj_cfg = replace(j, memory_limit=worker_mem_limit, threads=worker_threads, export_diffs=pair_export)
            prepared.append((adj_cfg, idx, len(jobs), run_id, pair_dir))

        results: List[PairRunResult] = []
        if worker_count == 1 or len(prepared) <= 1:
            for job_cfg, idx, tot_p, rid, pair_dir in prepared:
                if cancel_check and cancel_check():
                    raise ReconEngineError("Batch reconciliation cancelled by user request.")
                print(f"\n>>> Running Pair [{idx}/{len(jobs)}]: {job_cfg.feed_name} <<<", flush=True)
                res = execute_single_pair(
                    job_cfg,
                    pair_index=idx,
                    total_pairs=tot_p,
                    run_id=rid,
                    explicit_out_dir=pair_dir,
                    quiet_console=quiet_console,
                    progress_cb=progress_cb,
                    cancel_check=cancel_check,
                )
                results.append(res)
        else:
            print(f"Executing {len(prepared)} pairs across {worker_count} isolated worker processes...\n", flush=True)
            if progress_cb:
                progress_cb({
                    "phase": "BATCH_PARALLEL_START",
                    "pair_index": 0,
                    "total_pairs": len(prepared),
                    "feed_name": "Batch",
                    "percent": 5.0,
                    "rows_processed": 0,
                    "rows_per_sec": 0.0,
                    "elapsed_seconds": round(time.perf_counter() - t0, 3),
                    "note": f"Launched {worker_count} parallel workers",
                })
            pool = concurrent.futures.ProcessPoolExecutor(
                max_workers=worker_count,
                mp_context=multiprocessing.get_context("spawn"),
            )
            try:
                future_map = {pool.submit(_parallel_pair_worker, item): item for item in prepared}
                completed_count = 0
                for fut in concurrent.futures.as_completed(future_map):
                    if cancel_check and cancel_check():
                        for pending in future_map:
                            pending.cancel()
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise ReconEngineError("Batch reconciliation cancelled by user request.")
                    item = future_map[fut]
                    try:
                        res = fut.result()
                    except Exception as worker_exc:
                        job_cfg, idx, _, _, pair_dir = item
                        res = PairRunResult(
                            index=idx,
                            feed_name=job_cfg.feed_name or f"Pair_{idx}",
                            status="ERROR",
                            exit_code=1,
                            source_file=job_cfg.path_a,
                            target_file=job_cfg.path_b,
                            error_message=f"WorkerProcessError: {worker_exc}",
                            error_class=type(worker_exc).__name__,
                        )
                    results.append(res)
                    completed_count += 1
                    badge = "✅ PASS" if res.status == "PASS" else ("⚠️ FAIL" if res.status == "FAIL" else "❌ ERROR")
                    print(
                        f"  [{res.index:02d}/{len(jobs):02d}] {badge} | {res.feed_name} | "
                        f"Match: {res.overall_match_rate_pct:.2f}% | Discrepancies: {res.total_discrepancies:,} | "
                        f"{res.elapsed_seconds:.2f}s",
                        flush=True,
                    )
                    if progress_cb:
                        progress_cb({
                            "phase": "PAIR_FINISHED",
                            "pair_index": res.index,
                            "total_pairs": len(prepared),
                            "feed_name": res.feed_name,
                            "percent": round(completed_count / len(prepared) * 95.0, 1),
                            "rows_processed": res.source_rows + res.target_rows,
                            "rows_per_sec": 0.0,
                            "elapsed_seconds": round(time.perf_counter() - t0, 3),
                            "pair_status": res.status,
                            "note": f"Finished {res.feed_name} [{res.status}]",
                        })
            finally:
                pool.shutdown(wait=True)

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
        tot_eval = sum(r.unique_keys_evaluated for r in results)
        tot_discrep = sum(r.total_discrepancies for r in results)

        # Exit code precedence: 1 (runtime/empty error) > 2 (discrepancies/unpaired) > 0 (clean pass)
        if n_err > 0 or len(results) == 0:
            exit_code = 1
            batch_status = "ERROR" if n_err > 0 else "FAIL"
        elif n_fail > 0 or n_unpaired > 0:
            exit_code = 2
            batch_status = "FAIL"
        else:
            exit_code = 0
            batch_status = "PASS"

        overview_rows = [
            ["Bulk Reconciliation Executive Summary", ""],
            ["Batch Overall Status", batch_status],
            ["Run ID", run_id],
            ["Batch Start Timestamp", start_ts],
            ["Batch End Timestamp", end_ts],
            ["Total Elapsed Seconds", f"{elapsed_batch:.2f}s"],
            ["Execution Engine", f"ReconForge v{ENGINE_VERSION} / DuckDB v{duckdb.__version__}"],
            ["Worker Configuration", f"{worker_count} worker(s) × {worker_mem_limit} limit × {worker_threads} thread(s)"],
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
            ["   ↳ Ambiguous Pairing Candidates", len(ambiguous_candidates)],
            ["", ""],
            ["Aggregate Source Rows (All Pairs)", tot_src_rows],
            ["Aggregate Target Rows (All Pairs)", tot_tgt_rows],
            ["Aggregate Evaluated Unique Keys", tot_eval],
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
            ambiguous_candidates=ambiguous_candidates,
        )

        batch_json = os.path.join(batch_dir, "batch_summary.json")
        write_json_file(
            batch_json,
            {
                "schema_version": SUMMARY_SCHEMA_VERSION,
                "engine_version": ENGINE_VERSION,
                "duckdb_version": duckdb.__version__,
                "run_id": run_id,
                "batch_status": batch_status,
                "exit_code": exit_code,
                "start_timestamp": start_ts,
                "end_timestamp": end_ts,
                "elapsed_seconds": round(elapsed_batch, 3),
                "worker_config": {
                    "worker_count": worker_count,
                    "memory_limit_per_worker": worker_mem_limit,
                    "threads_per_worker": worker_threads,
                },
                "kpi_definitions": KPI_DEFINITIONS,
                "counts": {
                    "total_pairs": len(results),
                    "passed": n_pass,
                    "failed": n_fail,
                    "errors": n_err,
                    "unpaired_source": len(unpaired_src),
                    "unpaired_target": len(unpaired_tgt),
                    "ambiguous_candidates": len(ambiguous_candidates),
                    "aggregate_source_rows": tot_src_rows,
                    "aggregate_target_rows": tot_tgt_rows,
                    "aggregate_unique_keys_evaluated": tot_eval,
                    "aggregate_matched_keys": tot_matched,
                    "aggregate_discrepancies": tot_discrep,
                },
                "unpaired_files": {"source": list(unpaired_src), "target": list(unpaired_tgt)},
                "ambiguous_candidates": list(ambiguous_candidates),
                "pairs": [r.to_dict() for r in results],
                "artifacts": {
                    "master_excel": master_excel,
                    "batch_json": batch_json,
                    "batch_log": batch_log,
                },
            },
        )

        if progress_cb:
            progress_cb({
                "phase": "COMPLETED",
                "pair_index": len(results),
                "total_pairs": len(results),
                "feed_name": "Batch",
                "percent": 100.0,
                "rows_processed": tot_src_rows + tot_tgt_rows,
                "rows_per_sec": round((tot_src_rows + tot_tgt_rows) / max(elapsed_batch, 0.001), 1),
                "elapsed_seconds": round(elapsed_batch, 3),
                "note": f"Batch finished [{batch_status}]",
            })

        print(f"\n{bar}", flush=True)
        print(f" BULK SUMMARY: {n_pass} Passed | {n_fail} Failed | {n_err} Errors | {n_unpaired} Unpaired", flush=True)
        print(f" 📊 Master Excel Scorecard: {master_excel}", flush=True)
        print(f" 📄 Batch JSON Summary:     {batch_json}", flush=True)
        print(f" ⏱  Total Batch Elapsed:   {elapsed_batch:.2f}s", flush=True)
        print(bar, flush=True)

        return BatchRunResult(
            exit_code=exit_code,
            batch_status=batch_status,
            batch_dir=batch_dir,
            start_timestamp=start_ts,
            end_timestamp=end_ts,
            elapsed_seconds=round(elapsed_batch, 4),
            pairs=results,
            unpaired_src=list(unpaired_src),
            unpaired_tgt=list(unpaired_tgt),
            ambiguous_candidates=list(ambiguous_candidates),
            master_excel=master_excel,
            batch_json=batch_json,
            batch_log=batch_log,
        )


def run_bulk_batch(
    base_cfg: Config,
    jobs: Sequence[Config],
    unpaired_src: Sequence[str] = (),
    unpaired_tgt: Sequence[str] = (),
    source_desc: str = "",
    target_desc: str = "",
) -> int:
    """Legacy-compatible batch runner returning integer exit code (0, 2, or 1)."""
    res = run_bulk_batch_detailed(
        base_cfg,
        jobs,
        unpaired_src=unpaired_src,
        unpaired_tgt=unpaired_tgt,
        source_desc=source_desc,
        target_desc=target_desc,
    )
    return res.exit_code


def run(cfg: Config) -> int:
    """Top-level CLI/engine router preserving all 4 legacy workflow branches and exit codes."""
    try:
        # 1. Manifest CSV / YAML / JSON
        if cfg.manifest_path:
            jobs = load_manifest_jobs(cfg.manifest_path, cfg)
            return run_bulk_batch(
                cfg, jobs, source_desc=f"Manifest: {cfg.manifest_path}", target_desc="Per manifest row"
            )

        # 2. Explicit batch_jobs list
        if cfg.batch_jobs:
            jobs = build_configs_from_dict_list(cfg.batch_jobs, cfg, source_label="Configured batch_jobs")
            return run_bulk_batch(
                cfg, jobs, source_desc="Configured batch_jobs list", target_desc="Configured batch_jobs list"
            )

        if not cfg.path_a or not cfg.path_b:
            print(
                "❌ Configuration Error: No input paths configured. "
                "Provide --src and --tgt, --manifest <file>, or --config <file>.",
                file=sys.stderr,
            )
            return 1

        # 3. Folder-to-Folder Bulk Pairing (when both are directories and NOT --merge-shards)
        if os.path.isdir(cfg.path_a) and os.path.isdir(cfg.path_b) and not cfg.merge_shards:
            proposals, orphan_s, orphan_t = propose_directory_pairs(
                cfg.path_a, cfg.path_b, cfg.pair_prefixes, cfg.environment_aliases
            )
            auto_jobs = [
                replace(cfg, path_a=p.source_path, path_b=p.target_path, feed_name=p.feed_name)
                for p in proposals
                if p.status == "AUTO_PAIRED" and p.included
            ]
            amb_list = [p.to_dict() for p in proposals if p.status == "NEEDS_REVIEW"]
            res = run_bulk_batch_detailed(
                cfg,
                auto_jobs,
                unpaired_src=orphan_s,
                unpaired_tgt=orphan_t,
                ambiguous_candidates=amb_list,
                source_desc=os.path.abspath(cfg.path_a),
                target_desc=os.path.abspath(cfg.path_b),
            )
            return res.exit_code

        # 4. Single-Pair (or Multi-Shard Merged Single Dataset when --merge-shards is set)
        res_pair = execute_single_pair(cfg)
        return res_pair.exit_code
    except (ConfigurationError, ManifestValidationError, FileNotFoundError) as exc:
        print(f"❌ {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"❌ Runtime Error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
