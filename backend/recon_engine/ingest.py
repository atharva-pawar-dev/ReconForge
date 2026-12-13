"""Multi-format streaming ingestion, inspection, RFC-4180 CSV repair, and shard unioning."""
from __future__ import annotations

import csv
import glob
import gzip
import hashlib
import io
import json
import os
import posixpath
import re
import zipfile
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import duckdb
import openpyxl

from .config import COMPRESSION_EXTS, SUPPORTED_DATA_EXTS, Config
from .models import (
    ConfigurationError,
    FileInspection,
    IngestionIssue,
    IngestionSummary,
    ReconEngineError,
    ShardInfo,
)
from .normalize import qident, qlit

_DATE_RES = (
    re.compile(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}"),
    re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.]\d{4}"),
)
_TEXT_HINT_KW = ("desc", "name", "note", "comment", "addr", "text", "ds", "na", "tx", "str", "msg", "city")
_IDENT_HINT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_ ./-]{0,63}$")


def get_max_input_file_bytes() -> int:
    raw_bytes = os.environ.get("RECONFORGE_MAX_INPUT_BYTES")
    if raw_bytes:
        return max(1024, int(raw_bytes))
    mb = max(1, int(os.environ.get("RECONFORGE_MAX_INPUT_FILE_MB", "2048")))
    return mb * 1024 * 1024


def get_max_xlsx_file_bytes() -> int:
    raw_bytes = os.environ.get("RECONFORGE_MAX_XLSX_BYTES")
    if raw_bytes:
        return max(1024, int(raw_bytes))
    mb = max(1, int(os.environ.get("RECONFORGE_MAX_XLSX_MB", "256")))
    return mb * 1024 * 1024


def get_max_decompressed_bytes() -> int:
    raw_bytes = os.environ.get("RECONFORGE_MAX_DECOMPRESSED_BYTES")
    if raw_bytes:
        return max(1024, int(raw_bytes))
    mb = max(1, int(os.environ.get("RECONFORGE_MAX_DECOMPRESSED_MB", "4096")))
    return mb * 1024 * 1024


def get_max_columns() -> int:
    return max(1, int(os.environ.get("RECONFORGE_MAX_COLUMNS", "500")))


def _validate_file_safety_limits(path: str, ext: str, compression: Optional[str]) -> None:
    """Validate file size, magic headers, and XLSX ZIP-bomb bounds before invoking parsers."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Input file not found: {path}")
    size_bytes = os.path.getsize(path)
    max_raw = get_max_input_file_bytes()
    if size_bytes > max_raw:
        raise ConfigurationError(
            f"Input file {os.path.basename(path)!r} ({size_bytes} bytes) exceeds maximum allowed limit ({max_raw} bytes)."
        )

    if compression == ".gz":
        with open(path, "rb") as fh:
            if fh.read(2) != b"\x1f\x8b":
                raise ConfigurationError(f"Invalid gzip header in compressed file {os.path.basename(path)!r}.")

    if ext in (".parquet", ".pq"):
        with open(path, "rb") as fh:
            if fh.read(4) != b"PAR1":
                raise ConfigurationError(f"Invalid Parquet magic header in {os.path.basename(path)!r}.")

    if ext == ".xlsx":
        max_xlsx = get_max_xlsx_file_bytes()
        if size_bytes > max_xlsx:
            raise ConfigurationError(
                f"Excel workbook {os.path.basename(path)!r} ({size_bytes} bytes) exceeds maximum limit ({max_xlsx} bytes)."
            )
        max_decomp = get_max_decompressed_bytes()
        max_ratio = float(os.environ.get("RECONFORGE_MAX_XLSX_ZIP_RATIO", "150"))
        try:
            with zipfile.ZipFile(path, "r") as zf:
                total_uncomp = 0
                total_comp = 0
                for zi in zf.infolist():
                    norm_name = posixpath.normpath(zi.filename)
                    if zi.filename.startswith(("/", "\\")) or ".." in norm_name.split("/"):
                        raise ConfigurationError(
                            f"Unsafe archive path inside workbook {os.path.basename(path)!r}: {zi.filename!r}"
                        )
                    total_uncomp += max(0, int(zi.file_size))
                    total_comp += max(0, int(zi.compress_size))
                    if total_uncomp > max_decomp:
                        raise ConfigurationError(
                            f"Workbook {os.path.basename(path)!r} decompressed XML size exceeds limit ({max_decomp} bytes)."
                        )
                if total_uncomp > 1_000_000 and (total_uncomp / max(1, total_comp)) > max_ratio:
                    raise ConfigurationError(
                        f"Workbook {os.path.basename(path)!r} rejected: excessive ZIP compression ratio (potential XML/ZIP bomb)."
                    )
        except zipfile.BadZipFile as exc:
            raise ConfigurationError(f"Invalid or corrupted .xlsx workbook {os.path.basename(path)!r}: {exc}") from exc


class _BoundedBinaryReader:
    """Wrap a compressed stream to fail fast if decompressed byte count exceeds configured ceiling."""

    def __init__(self, inner: Any, max_bytes: int, filename: str):
        self._inner = inner
        self._max_bytes = max_bytes
        self._filename = filename
        self._read_total = 0

    def _track(self, data: bytes) -> bytes:
        self._read_total += len(data)
        if self._read_total > self._max_bytes:
            raise ConfigurationError(
                f"Decompressed stream for {self._filename!r} exceeds maximum limit ({self._max_bytes} bytes)."
            )
        return data

    def read(self, size: int = -1) -> bytes:
        return self._track(self._inner.read(size))

    def read1(self, size: int = -1) -> bytes:
        if hasattr(self._inner, "read1"):
            return self._track(self._inner.read1(size))
        return self.read(size)

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def isatty(self) -> bool:
        return False

    @property
    def closed(self) -> bool:
        return bool(getattr(self._inner, "closed", False))

    def close(self) -> None:
        self._inner.close()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def compute_file_sha256(path: str, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hash by streaming chunks (bounded RAM)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_schema_fingerprint(columns: Sequence[str]) -> str:
    payload = json.dumps([str(c).strip().upper() for c in columns], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def strip_compression_ext(path: str) -> Tuple[str, Optional[str]]:
    low = path.lower()
    for ext in COMPRESSION_EXTS:
        if low.endswith(ext):
            return path[: -len(ext)], ext
    return path, None


def is_candidate_data_file(path: str) -> bool:
    if not os.path.isfile(path):
        return False
    name = os.path.basename(path)
    if name.startswith(("~$", ".")):
        return False
    low = name.lower()
    if low.endswith((".log", ".tmp", ".bak", ".ds_store", "thumbs.db", ".duckdb", ".sqlite", ".db")):
        return False
    inner, _ = strip_compression_ext(name)
    ext = os.path.splitext(inner)[1].lower()
    if ext in SUPPORTED_DATA_EXTS:
        return True
    if ext == "":
        return True
    return ext not in (".py", ".pyc", ".yaml", ".yml", ".md", ".bat", ".ps1", ".html", ".css", ".ts", ".tsx")


def resolve_input_path(file_path: str, base_dir: Optional[str] = None) -> str:
    if not file_path or not str(file_path).strip():
        raise ConfigurationError("Input file path is empty or not configured. Specify --src and --tgt (or --manifest / --config).")

    candidates = [file_path]
    if base_dir and not os.path.isabs(file_path):
        candidates.insert(0, os.path.join(base_dir, file_path))

    for cand in candidates:
        if os.path.exists(cand):
            return os.path.abspath(cand)
        if cand.endswith(".file") and os.path.exists(cand[:-5] + ".csv"):
            return os.path.abspath(cand[:-5] + ".csv")

    raise FileNotFoundError(f"Input file or directory not found: {file_path}")


def expand_shard_inputs(spec: str, base_dir: Optional[str] = None) -> List[str]:
    """Expand a directory, wildcard glob, or comma/semicolon file list into sorted file paths."""
    if not spec or not str(spec).strip():
        raise ConfigurationError("Shard input specification is empty.")

    # Check semicolon/comma list of explicit files when multiple tokens exist and whole string is not a single path
    if (";" in spec or "," in spec) and not os.path.exists(spec):
        parts = [p.strip() for p in re.split(r"[;,]", spec) if p.strip()]
        if len(parts) > 1:
            resolved: List[str] = []
            for part in parts:
                resolved.extend(expand_shard_inputs(part, base_dir=base_dir))
            return sorted(dict.fromkeys(resolved))

    eff_spec = os.path.join(base_dir, spec) if (base_dir and not os.path.isabs(spec) and not os.path.exists(spec)) else spec
    if os.path.isdir(eff_spec):
        files = sorted(
            os.path.abspath(os.path.join(eff_spec, f))
            for f in os.listdir(eff_spec)
            if is_candidate_data_file(os.path.join(eff_spec, f))
        )
        if not files:
            raise FileNotFoundError(f"No supported data files found inside shard directory: {eff_spec}")
        return files
    if any(ch in eff_spec for ch in ("*", "?")):
        hits = sorted(os.path.abspath(p) for p in glob.glob(eff_spec) if is_candidate_data_file(p))
        if not hits:
            raise FileNotFoundError(f"No files matched shard pattern: {spec}")
        return hits
    return [resolve_input_path(spec, base_dir=base_dir)]


def _open_raw_bytes_stream(path: str, compression: Optional[str]):
    """Return a binary readable stream with streaming decompression and expansion ceiling."""
    max_decomp = get_max_decompressed_bytes()
    fname = os.path.basename(path)
    if compression == ".gz":
        return _BoundedBinaryReader(gzip.open(path, "rb"), max_decomp, fname)
    if compression in (".zst", ".zstd"):
        try:
            import zstandard as zstd
        except ImportError as exc:
            raise ReconEngineError(
                "Reading .zst/.zstd compressed files requires 'zstandard'. Install with: pip install zstandard"
            ) from exc
        fh = open(path, "rb")
        dctx = zstd.ZstdDecompressor()
        reader = dctx.stream_reader(fh, closefd=True)
        return _BoundedBinaryReader(reader, max_decomp, fname)
    return open(path, "rb")


def detect_encoding_and_method(path: str, compression: Optional[str]) -> Tuple[str, str, List[str]]:
    """
    Detect text encoding via BOM -> strict UTF-8 stream sample -> CP1252 fallback.
    Never silently uses errors='replace' without reporting warnings.
    """
    warnings: List[str] = []
    with _open_raw_bytes_stream(path, compression) as bf:
        raw = bf.read(524_288)

    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", "BOM (UTF-8-SIG)", warnings
    if raw.startswith(b"\xff\xfe"):
        return "utf-16", "BOM (UTF-16-LE)", warnings
    if raw.startswith(b"\xfe\xff"):
        return "utf-16", "BOM (UTF-16-BE)", warnings

    # Strict UTF-8 validation; trim trailing incomplete multibyte sequence if buffer truncated mid-codepoint
    test_buf = raw
    for trim_bytes in (0, 1, 2, 3):
        try:
            chunk = test_buf[: len(test_buf) - trim_bytes] if trim_bytes else test_buf
            chunk.decode("utf-8", errors="strict")
            return "utf-8", "Strict UTF-8 validation", warnings
        except UnicodeDecodeError as err:
            if trim_bytes < 3 and err.start >= len(test_buf) - 4:
                continue
            break

    warnings.append(
        "File is not valid UTF-8; falling back to CP1252 (Windows-1252) single-byte decoding."
    )
    return "cp1252", "CP1252 fallback (non-UTF8 bytes detected)", warnings


def _open_text_stream(path: str, compression: Optional[str], encoding: str) -> io.TextIOBase:
    raw_stream = _open_raw_bytes_stream(path, compression)
    return io.TextIOWrapper(raw_stream, encoding=encoding, errors="strict", newline="")


def detect_delimiter_multiline(sample_text: str, override: Optional[str] = None) -> str:
    """Detect '|', '\\t', ',', or ';' across multiple representative records using csv.reader."""
    if override:
        return override

    candidates = ("|", "\t", ",", ";")
    best_delim = ","
    best_score = -1.0

    for cand in candidates:
        try:
            rows = []
            for row in csv.reader(io.StringIO(sample_text), delimiter=cand, quotechar='"'):
                if any(cell.strip() for cell in row):
                    rows.append(len(row))
                if len(rows) >= 40:
                    break
            if not rows:
                continue
            # Prefer delimiters yielding >= 2 columns with consistent column count across rows
            col_counts: Dict[int, int] = {}
            for c in rows:
                col_counts[c] = col_counts.get(c, 0) + 1
            mode_cols, mode_freq = max(col_counts.items(), key=lambda kv: (kv[1], kv[0]))
            if mode_cols <= 1:
                continue
            consistency = mode_freq / len(rows)
            score = (consistency * 100.0) + min(mode_cols, 50)
            if score > best_score:
                best_score = score
                best_delim = cand
        except csv.Error:
            continue

    return best_delim


def infer_col_type(vals: Sequence[str]) -> str:
    non_nulls = [v.strip() for v in vals if v and v.strip().lower() not in ("null", "none", "nan", "")]
    if not non_nulls:
        return "STR"
    if all(len(v) > 1 and v[0] == "0" and v.isdigit() for v in non_nulls):
        return "CODE_STR"
    try:
        if all(re.match(r"^[+-]?\d+$", v) is not None for v in non_nulls):
            return "INT"
    except ValueError:
        pass
    try:
        for v in non_nulls:
            float(v)
        return "DECIMAL"
    except ValueError:
        pass
    if all(_DATE_RES[0].match(v) or _DATE_RES[1].match(v) for v in non_nulls):
        return "DATE"
    return "STR"


def detect_header_and_confidence(
    parsed_rows: Sequence[Sequence[str]],
    override: Optional[bool] = None,
) -> Tuple[bool, float]:
    if override is not None:
        return bool(override), 1.0
    if not parsed_rows:
        return False, 0.0

    first = [c.strip() for c in parsed_rows[0]]
    non_empty = [c for c in first if c]
    if not non_empty:
        return False, 0.95

    # Check if any cell in row 0 looks like a bare number or date
    for cell in non_empty:
        try:
            float(cell)
            return False, 0.92
        except ValueError:
            pass
        if _DATE_RES[0].match(cell) or _DATE_RES[1].match(cell):
            return False, 0.92

    ident_like = sum(1 for c in non_empty if _IDENT_HINT_RE.match(c))
    unique_ratio = len({c.upper() for c in non_empty}) / len(non_empty)

    # Compare type signature of row 0 vs subsequent data rows
    data_rows = parsed_rows[1:25]
    type_contrast = 0
    if data_rows:
        for ci in range(len(first)):
            col_sample = [r[ci] for r in data_rows if ci < len(r)]
            inferred = infer_col_type(col_sample)
            if inferred in ("INT", "DECIMAL", "DATE"):
                type_contrast += 1

    conf = 0.55 + (0.20 * (ident_like / len(non_empty))) + (0.10 * unique_ratio)
    if type_contrast > 0:
        conf += 0.13
    conf = round(min(0.99, max(0.50, conf)), 2)
    return True, conf


def dedup_headers(raw_headers: Sequence[str]) -> Tuple[List[str], List[str], Dict[str, str]]:
    """
    Return (original_display_headers, canonical_upper_headers, canonical_to_original_map).
    """
    max_cols = get_max_columns()
    if len(raw_headers) > max_cols:
        raise ConfigurationError(
            f"Input dataset column count ({len(raw_headers)}) exceeds maximum supported cap ({max_cols})."
        )
    seen_upper: Dict[str, int] = {}
    originals: List[str] = []
    canonicals: List[str] = []
    header_map: Dict[str, str] = {}

    for idx, h in enumerate(raw_headers):
        orig = str(h).lstrip("\ufeff").strip() or f"COL_{idx + 1}"
        up_base = orig.upper()
        k = seen_upper.get(up_base, 0)
        canon = f"{up_base}_{k}" if k else up_base
        orig_dedup = f"{orig}_{k}" if k else orig
        seen_upper[up_base] = k + 1
        originals.append(orig_dedup)
        canonicals.append(canon)
        header_map[canon] = orig_dedup

    return originals, canonicals, header_map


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
        sample = vals[:500]
        sample_n = len(sample)
        num_hits = 0
        date_hits = 0
        bool_hits = 0
        prefixes: Dict[str, int] = {}
        distinct_lower = set()
        for v in sample:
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

    def score_row(row: Sequence[str]) -> Tuple[int, int]:
        """Return (score, constraint_violations)."""
        s = 0
        violations = 0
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
                    s += 12
                except ValueError:
                    s -= 30
                    violations += 1
            elif kind == "DATE":
                if _DATE_RES[0].match(v) or _DATE_RES[1].match(v):
                    s += 16
                else:
                    s -= 25
                    violations += 1
            elif kind == "BOOL":
                if vl in ("0", "1", "true", "false", "y", "n", "yes", "no"):
                    s += 15
                else:
                    s -= 20
                    violations += 1
            elif kind == "ENUM":
                if vl in prof["values"]:
                    s += 18
                else:
                    s -= 18
                    violations += 1
            elif kind == "PREFIX":
                if v.upper().startswith(prof["prefixes"]):
                    s += 22
                else:
                    s -= 25
                    violations += 1
        return s, violations

    return score_row, col_profiles


def _reconstruct_wide_row_safe(
    parts: List[str],
    expected: int,
    cand_idx: Sequence[int],
    delim: str,
    score_fn,
) -> Tuple[Optional[List[str]], float, str]:
    """
    Attempt unambiguous high-confidence wide-row merge.
    Returns (repaired_row_or_None, confidence, detail).
    Quarantines (returns None) when two distinct placements tie or violate learned typed columns.
    """
    p_len = len(parts)
    evaluated: List[Tuple[int, int, int, List[str]]] = []  # (score, -violations, col_idx, row)

    for ci in cand_idx:
        back_len = expected - 1 - ci
        if back_len >= 0 and ci <= p_len - back_len:
            front = parts[:ci]
            back = parts[p_len - back_len:] if back_len > 0 else []
            merged = delim.join(parts[ci: p_len - back_len])
            row = front + [merged] + back
            sc, violations = score_fn(row)
            evaluated.append((sc, -violations, ci, row))

    if not evaluated:
        return None, 0.0, "No candidate text column available for delimiter merge"

    evaluated.sort(key=lambda x: (x[0], x[1]), reverse=True)
    best_sc, best_neg_v, best_ci, best_row = evaluated[0]
    best_violations = -best_neg_v

    if best_violations > 0 and best_sc <= 0:
        return None, 0.25, f"Best placement at column #{best_ci + 1} violated {best_violations} typed column constraint(s)"

    if len(evaluated) > 1:
        second_sc, second_neg_v, second_ci, second_row = evaluated[1]
        if best_sc == second_sc and best_row != second_row:
            return (
                None,
                0.40,
                f"Ambiguous wide-row repair: columns #{best_ci + 1} and #{second_ci + 1} tied with score {best_sc}",
            )

    conf = min(0.98, max(0.70, 0.85 + 0.01 * min(best_sc, 13) - 0.10 * best_violations))
    return best_row, round(conf, 2), f"Merged extra unquoted delimiter(s) into column #{best_ci + 1}"


def _is_structural_csv_error(exc: Exception) -> bool:
    """Distinguish malformed CSV structure from permission, missing-file, or I/O errors."""
    if isinstance(exc, (FileNotFoundError, PermissionError, IsADirectoryError)):
        return False
    msg = str(exc).lower()
    if any(k in msg for k in ("permission denied", "no such file", "cannot open file", "system cannot find")):
        return False
    structural_markers = (
        "csv error",
        "expected number of columns",
        "unterminated quote",
        "invalid unicode",
        "sniffing",
        "line ",
        "column",
        "delimiter",
        "quote",
        "conversion error",
    )
    return any(m in msg for m in structural_markers)


def _repair_or_transcode_delimited_to_csv(
    path: str,
    side: str,
    compression: Optional[str],
    encoding: str,
    delim: str,
    has_header: bool,
    canonical_headers: List[str],
    user_keys: Sequence[str],
    short_row_policy: str,
    temp_dir: str,
    tag: str,
) -> Tuple[str, int, int, int, int, List[IngestionIssue]]:
    """
    RFC-4180-aware streaming CSV reader/transcoder/repairer.
    Preserves valid quoted delimiters and quoted multiline fields via Python's `csv.reader` state machine!
    Only repairs rows whose parsed token count != expected, or quarantines irrecoverable records.
    """
    expected = len(canonical_headers)
    clean_sample: List[List[str]] = []

    with _open_text_stream(path, compression, encoding) as f_probe:
        reader = csv.reader(f_probe, delimiter=delim, quotechar='"')
        skipped_hdr = False
        try:
            for row in reader:
                if not any(c.strip() for c in row):
                    continue
                if has_header and not skipped_hdr:
                    skipped_hdr = True
                    continue
                if len(row) == expected:
                    clean_sample.append(row)
                    if len(clean_sample) >= 500:
                        break
        except csv.Error:
            pass

    score_fn, col_profiles = _build_learned_row_scorer(clean_sample, expected)
    key_set = {k.strip().upper() for k in user_keys}
    text_cand = [
        i for i, h in enumerate(canonical_headers)
        if h not in key_set and (
            col_profiles[i]["kind"] == "TEXT" or any(k in h.lower() for k in _TEXT_HINT_KW)
        )
    ]
    if not text_cand:
        text_cand = [i for i, h in enumerate(canonical_headers) if h not in key_set]

    repaired_path = os.path.join(temp_dir, f"{tag}_staged.csv")
    issues: List[IngestionIssue] = []
    wide_repaired = 0
    short_padded = 0
    quarantined = 0
    loaded_rows = 0
    raw_record_num = 0

    with _open_text_stream(path, compression, encoding) as fin, \
         open(repaired_path, "w", encoding="utf-8", newline="") as fout:
        writer = csv.writer(fout, quoting=csv.QUOTE_MINIMAL)
        writer.writerow(canonical_headers)

        reader = csv.reader(fin, delimiter=delim, quotechar='"')
        skipped_hdr = False
        while True:
            try:
                row = next(reader)
            except StopIteration:
                break
            except (csv.Error, UnicodeDecodeError) as parse_err:
                raw_record_num += 1
                quarantined += 1
                if len(issues) < 1000:
                    issues.append(IngestionIssue(
                        file_path=os.path.basename(path),
                        side=side,
                        row_number=raw_record_num,
                        issue_type="MALFORMED_RECORD_QUARANTINED",
                        action="QUARANTINED",
                        confidence=1.0,
                        expected_cols=expected,
                        actual_cols=0,
                        detail=f"Irrecoverable CSV/encoding record error: {type(parse_err).__name__}",
                    ))
                continue

            if not any(c.strip() for c in row):
                continue
            if has_header and not skipped_hdr:
                skipped_hdr = True
                continue

            raw_record_num += 1
            actual_len = len(row)
            if actual_len == expected:
                writer.writerow(row)
                loaded_rows += 1
            elif actual_len > expected:
                repaired_row, conf, detail = _reconstruct_wide_row_safe(
                    row, expected, text_cand, delim, score_fn
                )
                if repaired_row is not None:
                    writer.writerow(repaired_row)
                    loaded_rows += 1
                    wide_repaired += 1
                    if len(issues) < 1000:
                        issues.append(IngestionIssue(
                            file_path=os.path.basename(path),
                            side=side,
                            row_number=raw_record_num,
                            issue_type="WIDE_ROW_REPAIRED",
                            action="REPAIRED",
                            confidence=conf,
                            expected_cols=expected,
                            actual_cols=actual_len,
                            detail=detail,
                        ))
                else:
                    quarantined += 1
                    if len(issues) < 1000:
                        issues.append(IngestionIssue(
                            file_path=os.path.basename(path),
                            side=side,
                            row_number=raw_record_num,
                            issue_type="AMBIGUOUS_WIDE_ROW_QUARANTINED",
                            action="QUARANTINED",
                            confidence=conf,
                            expected_cols=expected,
                            actual_cols=actual_len,
                            detail=detail,
                        ))
            else:  # actual_len < expected
                if short_row_policy == "error":
                    raise ReconEngineError(
                        f"Short row at record #{raw_record_num} in {os.path.basename(path)}: "
                        f"expected {expected} columns, found {actual_len} (short_row_policy='error')."
                    )
                elif short_row_policy == "quarantine":
                    quarantined += 1
                    if len(issues) < 1000:
                        issues.append(IngestionIssue(
                            file_path=os.path.basename(path),
                            side=side,
                            row_number=raw_record_num,
                            issue_type="SHORT_ROW_QUARANTINED",
                            action="QUARANTINED",
                            confidence=1.0,
                            expected_cols=expected,
                            actual_cols=actual_len,
                            detail=f"Row had {actual_len}/{expected} columns; quarantined per policy",
                        ))
                else:  # pad
                    padded = list(row) + [""] * (expected - actual_len)
                    writer.writerow(padded)
                    loaded_rows += 1
                    short_padded += 1
                    if len(issues) < 1000:
                        issues.append(IngestionIssue(
                            file_path=os.path.basename(path),
                            side=side,
                            row_number=raw_record_num,
                            issue_type="SHORT_ROW_PADDED",
                            action="PADDED_WITH_NULL",
                            confidence=0.90,
                            expected_cols=expected,
                            actual_cols=actual_len,
                            detail=f"Padded {expected - actual_len} trailing column(s) with empty/null",
                        ))

    return repaired_path, raw_record_num, loaded_rows, wide_repaired, short_padded, quarantined, issues


def _stream_xlsx_to_staged_csv(
    path: str,
    has_header_override: Optional[bool],
    temp_dir: str,
    tag: str,
) -> Tuple[str, List[str], List[str], Dict[str, str], bool, float, int]:
    """Stream .xlsx rows in read_only mode to a temporary UTF-8 CSV without pandas or full-sheet RAM."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        row_iter: Iterator[Tuple[Any, ...]] = ws.iter_rows(values_only=True)
        head_buffer: List[List[str]] = []
        for raw_row in row_iter:
            str_row = ["" if v is None else str(v) for v in raw_row]
            if any(c.strip() for c in str_row):
                head_buffer.append(str_row)
            if len(head_buffer) >= 30:
                break

        if not head_buffer:
            raise ReconEngineError(f"Excel workbook active sheet is empty: {path}")

        has_hdr, hdr_conf = detect_header_and_confidence(head_buffer, override=has_header_override)
        if has_hdr:
            orig_hdrs, canon_hdrs, hdr_map = dedup_headers(head_buffer[0])
            data_head = head_buffer[1:]
        else:
            n_cols = max(len(r) for r in head_buffer)
            gen = [
                f"COL_{c + 1}_{infer_col_type([r[c] for r in head_buffer if c < len(r)])}"
                for c in range(n_cols)
            ]
            orig_hdrs, canon_hdrs, hdr_map = dedup_headers(gen)
            data_head = head_buffer

        expected = len(canon_hdrs)
        staged_csv = os.path.join(temp_dir, f"{tag}_xlsx.csv")
        row_count = 0
        with open(staged_csv, "w", encoding="utf-8", newline="") as fout:
            writer = csv.writer(fout, quoting=csv.QUOTE_MINIMAL)
            writer.writerow(canon_hdrs)
            for r in data_head:
                norm_r = (r + [""] * expected)[:expected]
                writer.writerow(norm_r)
                row_count += 1
            for raw_row in row_iter:
                str_row = ["" if v is None else str(v) for v in raw_row]
                if not any(c.strip() for c in str_row):
                    continue
                norm_r = (str_row + [""] * expected)[:expected]
                writer.writerow(norm_r)
                row_count += 1

        return staged_csv, orig_hdrs, canon_hdrs, hdr_map, has_hdr, hdr_conf, row_count
    finally:
        wb.close()


def _prepare_single_file_relation_sql(
    con: duckdb.DuckDBPyConnection,
    path: str,
    side: str,
    cfg: Config,
    temp_dir: str,
    tag: str,
) -> Tuple[str, IngestionSummary]:
    """
    Prepare a streaming DuckDB SELECT relation SQL (yielding all columns as VARCHAR) for one file,
    minimizing intermediate copies while handling encoding, repair, and schema extraction.
    """
    inner_path, compression = strip_compression_ext(path)
    ext = os.path.splitext(inner_path)[1].lower()
    _validate_file_safety_limits(path, ext, compression)
    header_override = cfg.header_override_src if side == "source" else cfg.header_override_tgt
    delim_override = cfg.delimiter_override_src if side == "source" else cfg.delimiter_override_tgt

    if ext in (".parquet", ".pq"):
        if compression:
            raise ReconEngineError(f"External compression wrapper {compression} around Parquet is unsupported: {path}")
        desc = con.execute(f"DESCRIBE SELECT * FROM read_parquet({qlit(path)})").fetchall()
        raw_cols = [r[0] for r in desc]
        if not raw_cols:
            raise ReconEngineError(f"Parquet file has zero columns: {path}")
        orig_hdrs, canon_hdrs, hdr_map = dedup_headers(raw_cols)
        select_list = ", ".join(f"CAST({qident(o)} AS VARCHAR) AS {qident(c)}" for o, c in zip(raw_cols, canon_hdrs))
        cnt = int(con.execute(f"SELECT COUNT(*) FROM read_parquet({qlit(path)})").fetchone()[0])
        rel_sql = f"SELECT {select_list} FROM read_parquet({qlit(path)})"
        return rel_sql, IngestionSummary(
            side=side,
            files=[path],
            format="parquet",
            compression=None,
            encoding="binary",
            encoding_method="Parquet metadata",
            delimiter=None,
            has_header=True,
            header_confidence=1.0,
            original_headers=orig_hdrs,
            canonical_headers=canon_hdrs,
            header_map=hdr_map,
            raw_row_count=cnt,
            loaded_row_count=cnt,
            schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
        )

    if ext in (".jsonl", ".ndjson", ".json"):
        target_json_path = path
        enc_warnings: List[str] = []
        if compression in (".zst", ".zstd"):
            # Stream-decompress .zst JSON into temp_dir in chunks so DuckDB reads cleanly across versions
            staged_json = os.path.join(temp_dir, f"{tag}_json{ext}")
            with _open_raw_bytes_stream(path, compression) as src_b, open(staged_json, "wb") as dst_b:
                while True:
                    buf = src_b.read(1024 * 1024)
                    if not buf:
                        break
                    dst_b.write(buf)
            target_json_path = staged_json

        desc = con.execute(
            f"DESCRIBE SELECT * FROM read_json_auto({qlit(target_json_path)})"
        ).fetchall()
        raw_cols = [r[0] for r in desc]
        if not raw_cols:
            raise ReconEngineError(f"JSON file is empty or contains no object fields: {path}")
        orig_hdrs, canon_hdrs, hdr_map = dedup_headers(raw_cols)
        select_list = ", ".join(f"CAST({qident(o)} AS VARCHAR) AS {qident(c)}" for o, c in zip(raw_cols, canon_hdrs))
        cnt = int(con.execute(f"SELECT COUNT(*) FROM read_json_auto({qlit(target_json_path)})").fetchone()[0])
        rel_sql = f"SELECT {select_list} FROM read_json_auto({qlit(target_json_path)})"
        fmt_name = "jsonl" if ext in (".jsonl", ".ndjson") else "json"
        return rel_sql, IngestionSummary(
            side=side,
            files=[path],
            format=fmt_name,
            compression=compression,
            encoding="utf-8",
            encoding_method="RFC-8259 JSON UTF-8",
            delimiter=None,
            has_header=True,
            header_confidence=1.0,
            original_headers=orig_hdrs,
            canonical_headers=canon_hdrs,
            header_map=hdr_map,
            raw_row_count=cnt,
            loaded_row_count=cnt,
            encoding_warnings=enc_warnings,
            schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
        )

    if ext == ".xlsx":
        staged_csv, orig_hdrs, canon_hdrs, hdr_map, has_hdr, hdr_conf, cnt = _stream_xlsx_to_staged_csv(
            path, header_override, temp_dir, tag
        )
        cols_sql = "{" + ", ".join(f"{qlit(h)}: 'VARCHAR'" for h in canon_hdrs) + "}"
        rel_sql = (
            f"SELECT * FROM read_csv({qlit(staged_csv)}, delim=',', quote='\"', escape='\"', "
            f"header=true, columns={cols_sql}, auto_detect=false, null_padding=false)"
        )
        return rel_sql, IngestionSummary(
            side=side,
            files=[path],
            format="xlsx",
            compression=None,
            encoding="utf-8",
            encoding_method="OpenPyXL OOXML streaming reader",
            delimiter=None,
            has_header=has_hdr,
            header_confidence=hdr_conf,
            original_headers=orig_hdrs,
            canonical_headers=canon_hdrs,
            header_map=hdr_map,
            raw_row_count=cnt,
            loaded_row_count=cnt,
            schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
        )

    if ext == ".xls":
        try:
            import xlrd  # type: ignore
        except ImportError as exc:
            raise ReconEngineError(
                "Legacy .xls binary Excel format is optional and requires 'xlrd'. "
                "Convert the file to .xlsx/.csv or install xlrd: pip install xlrd"
            ) from exc
        book = xlrd.open_workbook(path)
        sheet = book.sheet_by_index(0)
        if sheet.nrows == 0:
            raise ReconEngineError(f"Excel .xls sheet is empty: {path}")
        head_rows = [[str(sheet.cell_value(r, c)) for c in range(sheet.ncols)] for r in range(min(30, sheet.nrows))]
        has_hdr, hdr_conf = detect_header_and_confidence(head_rows, override=header_override)
        if has_hdr:
            orig_hdrs, canon_hdrs, hdr_map = dedup_headers(head_rows[0])
            start_r = 1
        else:
            gen = [
                f"COL_{c + 1}_{infer_col_type([r[c] for r in head_rows if c < len(r)])}"
                for c in range(sheet.ncols)
            ]
            orig_hdrs, canon_hdrs, hdr_map = dedup_headers(gen)
            start_r = 0
        staged_csv = os.path.join(temp_dir, f"{tag}_xls.csv")
        cnt = 0
        with open(staged_csv, "w", encoding="utf-8", newline="") as fout:
            writer = csv.writer(fout, quoting=csv.QUOTE_MINIMAL)
            writer.writerow(canon_hdrs)
            for r in range(start_r, sheet.nrows):
                vals = [str(sheet.cell_value(r, c)) for c in range(sheet.ncols)]
                if any(v.strip() for v in vals):
                    writer.writerow(vals)
                    cnt += 1
        cols_sql = "{" + ", ".join(f"{qlit(h)}: 'VARCHAR'" for h in canon_hdrs) + "}"
        rel_sql = (
            f"SELECT * FROM read_csv({qlit(staged_csv)}, delim=',', quote='\"', escape='\"', "
            f"header=true, columns={cols_sql}, auto_detect=false)"
        )
        return rel_sql, IngestionSummary(
            side=side,
            files=[path],
            format="xls",
            compression=None,
            encoding="utf-8",
            encoding_method="xlrd legacy Excel reader",
            delimiter=None,
            has_header=has_hdr,
            header_confidence=hdr_conf,
            original_headers=orig_hdrs,
            canonical_headers=canon_hdrs,
            header_map=hdr_map,
            raw_row_count=cnt,
            loaded_row_count=cnt,
            schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
        )

    # Delimited text (with optional .gz / .zst / .zstd compression)
    encoding, enc_method, enc_warnings = detect_encoding_and_method(path, compression)
    with _open_text_stream(path, compression, encoding) as tf:
        sample_chars = tf.read(262_144)

    if not sample_chars or not sample_chars.strip():
        raise ReconEngineError(f"Input file is empty: {path}")

    delim = detect_delimiter_multiline(sample_chars, override=delim_override)
    parsed_sample: List[List[str]] = []
    try:
        for row in csv.reader(io.StringIO(sample_chars), delimiter=delim, quotechar='"'):
            if any(c.strip() for c in row):
                parsed_sample.append(row)
            if len(parsed_sample) >= 60:
                break
    except csv.Error:
        for ln in sample_chars.splitlines()[:60]:
            if ln.strip():
                parsed_sample.append(ln.split(delim))

    if not parsed_sample:
        raise ReconEngineError(f"Input file contains no parseable data records: {path}")

    has_hdr, hdr_conf = detect_header_and_confidence(parsed_sample, override=header_override)
    if has_hdr:
        orig_hdrs, canon_hdrs, hdr_map = dedup_headers(parsed_sample[0])
    else:
        n_cols = max(len(r) for r in parsed_sample)
        gen = [
            f"COL_{c + 1}_{infer_col_type([r[c] for r in parsed_sample if c < len(r)])}"
            for c in range(n_cols)
        ]
        orig_hdrs, canon_hdrs, hdr_map = dedup_headers(gen)
        enc_warnings.append(
            "No header row detected; generated inferred column names (type suffixes are inferences, not source facts)."
        )

    cols_sql = "{" + ", ".join(f"{qlit(h)}: 'VARCHAR'" for h in canon_hdrs) + "}"
    issues: List[IngestionIssue] = []
    if enc_warnings and encoding == "cp1252":
        issues.append(IngestionIssue(
            file_path=os.path.basename(path),
            side=side,
            row_number=0,
            issue_type="ENCODING_FALLBACK",
            action="DECODED_AS_CP1252",
            confidence=0.85,
            expected_cols=len(canon_hdrs),
            actual_cols=len(canon_hdrs),
            detail="Non-UTF8 bytes detected; decoded via CP1252 fallback",
        ))

    # Fast native DuckDB RFC-4180 zero-copy read path when UTF-8 / UTF-8-SIG and supported native compression
    can_try_native = encoding in ("utf-8", "utf-8-sig") and compression in (None, ".gz", ".zst", ".zstd")
    if can_try_native:
        native_sql = (
            f"SELECT * FROM read_csv({qlit(path)}, delim={qlit(delim)}, quote='\"', escape='\"', "
            f"header={str(has_hdr).lower()}, columns={cols_sql}, auto_detect=false, "
            f"skip_empty_lines=true, ignore_errors=false, null_padding=false, strict_mode=true)"
        )
        try:
            # Verify entire file parses cleanly in streaming DuckDB aggregation without materializing a raw table!
            cnt = int(con.execute(f"SELECT COUNT(*) FROM ({native_sql})").fetchone()[0])
            return native_sql, IngestionSummary(
                side=side,
                files=[path],
                format="delimited",
                compression=compression,
                encoding=encoding,
                encoding_method=enc_method,
                delimiter=delim,
                has_header=has_hdr,
                header_confidence=hdr_conf,
                original_headers=orig_hdrs,
                canonical_headers=canon_hdrs,
                header_map=hdr_map,
                raw_row_count=cnt,
                loaded_row_count=cnt,
                encoding_warnings=enc_warnings,
                issues=issues,
                schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
            )
        except Exception as native_exc:
            if not _is_structural_csv_error(native_exc) and compression not in (".zst", ".zstd"):
                raise

    # Structural CSV failure or non-UTF8 encoding (UTF-16 / CP1252) -> RFC-4180 streaming repair/transcode
    staged_csv, raw_cnt, loaded_cnt, wide_rep, short_pad, quar_cnt, rep_issues = _repair_or_transcode_delimited_to_csv(
        path=path,
        side=side,
        compression=compression,
        encoding=encoding,
        delim=delim,
        has_header=has_hdr,
        canonical_headers=canon_hdrs,
        user_keys=cfg.key_columns,
        short_row_policy=cfg.short_row_policy,
        temp_dir=temp_dir,
        tag=tag,
    )
    issues.extend(rep_issues)
    staged_sql = (
        f"SELECT * FROM read_csv({qlit(staged_csv)}, delim=',', quote='\"', escape='\"', "
        f"header=true, columns={cols_sql}, auto_detect=false, ignore_errors=false)"
    )
    return staged_sql, IngestionSummary(
        side=side,
        files=[path],
        format="delimited",
        compression=compression,
        encoding=encoding,
        encoding_method=enc_method,
        delimiter=delim,
        has_header=has_hdr,
        header_confidence=hdr_conf,
        original_headers=orig_hdrs,
        canonical_headers=canon_hdrs,
        header_map=hdr_map,
        raw_row_count=raw_cnt,
        loaded_row_count=loaded_cnt,
        repaired_wide_rows=wide_rep,
        padded_short_rows=short_pad,
        quarantined_rows=quar_cnt,
        encoding_warnings=enc_warnings,
        issues=issues,
        schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
    )


def create_input_view(
    con: duckdb.DuckDBPyConnection,
    spec: str,
    view_name: str,
    side: str,
    cfg: Config,
    temp_dir: str,
    compute_hashes: bool = True,
) -> IngestionSummary:
    """
    Build a deterministic streaming DuckDB VIEW `<view_name>` over single or multi-shard inputs
    with `__row_id`, `__shard_index`, and canonical uppercase columns, avoiding O(S^2) table rewrites
    and avoiding full raw-table materialization.
    """
    paths = expand_shard_inputs(spec) if cfg.merge_shards else [resolve_input_path(spec)]

    shard_sqls: List[str] = []
    shard_infos: List[ShardInfo] = []
    all_canon_headers: List[str] = []
    all_orig_headers: List[str] = []
    combined_header_map: Dict[str, str] = {}
    seen_canon = set()

    tot_raw = 0
    tot_loaded = 0
    tot_wide = 0
    tot_short = 0
    tot_quar = 0
    all_warnings: List[str] = []
    all_issues: List[IngestionIssue] = []
    first_summary: Optional[IngestionSummary] = None
    hasher = hashlib.sha256()

    for idx, p in enumerate(paths):
        rel_sql, sub_sum = _prepare_single_file_relation_sql(
            con=con,
            path=p,
            side=side,
            cfg=cfg,
            temp_dir=temp_dir,
            tag=f"{view_name}_s{idx}",
        )
        if first_summary is None:
            first_summary = sub_sum

        file_hash = compute_file_sha256(p) if compute_hashes else ""
        if file_hash:
            hasher.update(file_hash.encode("utf-8"))

        for orig_h, canon_h in zip(sub_sum.original_headers, sub_sum.canonical_headers):
            if canon_h not in seen_canon:
                seen_canon.add(canon_h)
                all_canon_headers.append(canon_h)
                all_orig_headers.append(orig_h)
                combined_header_map[canon_h] = orig_h

        shard_sqls.append(
            f"SELECT {idx} AS __shard_index, row_number() OVER () AS __shard_row_id, sub.* FROM ({rel_sql}) sub"
        )
        shard_infos.append(ShardInfo(
            shard_index=idx,
            file_path=p,
            file_name=os.path.basename(p),
            row_count=sub_sum.loaded_row_count,
            columns=list(sub_sum.canonical_headers),
            sha256=file_hash,
        ))
        tot_raw += sub_sum.raw_row_count
        tot_loaded += sub_sum.loaded_row_count
        tot_wide += sub_sum.repaired_wide_rows
        tot_short += sub_sum.padded_short_rows
        tot_quar += sub_sum.quarantined_rows
        all_warnings.extend(sub_sum.encoding_warnings)
        all_issues.extend(sub_sum.issues)

    # Single logical UNION ALL BY NAME across all shards (fills absent shard columns with NULL in O(S) pass!)
    if len(shard_sqls) == 1:
        union_sql = shard_sqls[0]
    else:
        union_sql = " UNION ALL BY NAME ".join(f"({s})" for s in shard_sqls)

    col_proj = ", ".join(qident(c) for c in all_canon_headers)
    con.execute(f"DROP VIEW IF EXISTS {qident(view_name)}")
    con.execute(
        f"CREATE VIEW {qident(view_name)} AS "
        f"SELECT row_number() OVER (ORDER BY __shard_index, __shard_row_id) AS __row_id, "
        f"__shard_index, {col_proj} "
        f"FROM ({union_sql}) u"
    )

    assert first_summary is not None
    combined_sha = shard_infos[0].sha256 if len(shard_infos) == 1 else hasher.hexdigest()
    return IngestionSummary(
        side=side,
        files=paths,
        format=first_summary.format if len(paths) == 1 else f"multi-shard ({first_summary.format})",
        compression=first_summary.compression,
        encoding=first_summary.encoding,
        encoding_method=first_summary.encoding_method,
        delimiter=first_summary.delimiter,
        has_header=first_summary.has_header,
        header_confidence=first_summary.header_confidence,
        original_headers=all_orig_headers,
        canonical_headers=all_canon_headers,
        header_map=combined_header_map,
        raw_row_count=tot_raw,
        loaded_row_count=tot_loaded,
        repaired_wide_rows=tot_wide,
        padded_short_rows=tot_short,
        quarantined_rows=tot_quar,
        encoding_warnings=list(dict.fromkeys(all_warnings)),
        shards=shard_infos,
        issues=all_issues,
        sha256=combined_sha,
        schema_fingerprint=compute_schema_fingerprint(all_canon_headers),
    )


def inspect_file_or_shards(
    spec: str,
    *,
    merge_shards: bool = False,
    header_override: Optional[bool] = None,
    delimiter_override: Optional[str] = None,
    preview_limit: int = 12,
    compute_hash: bool = False,
) -> FileInspection:
    """
    Lightweight dataset inspection for UI & CLI `POST /api/inspect` without running reconciliation.
    """
    paths = expand_shard_inputs(spec) if merge_shards else [resolve_input_path(spec)]
    total_size = sum(os.path.getsize(p) for p in paths if os.path.isfile(p))
    first_path = paths[0]
    inner_path, compression = strip_compression_ext(first_path)
    ext = os.path.splitext(inner_path)[1].lower()
    for shard_p in paths:
        sp_inner, sp_comp = strip_compression_ext(shard_p)
        _validate_file_safety_limits(shard_p, os.path.splitext(sp_inner)[1].lower(), sp_comp)
    warnings: List[str] = []

    con = duckdb.connect(":memory:")
    try:
        con.execute("SET memory_limit = '512MB'")
        con.execute("SET threads = 2")

        if ext in (".parquet", ".pq"):
            desc = con.execute(f"DESCRIBE SELECT * FROM read_parquet({qlit(first_path)})").fetchall()
            raw_cols = [r[0] for r in desc]
            orig_hdrs, canon_hdrs, _ = dedup_headers(raw_cols)
            shard_list = []
            exact_total = 0
            for idx, p in enumerate(paths):
                c = int(con.execute(f"SELECT COUNT(*) FROM read_parquet({qlit(p)})").fetchone()[0])
                exact_total += c
                shard_list.append({"shard_index": idx, "file_name": os.path.basename(p), "file_path": p, "row_count": c})
            preview_tuples = con.execute(f"SELECT * FROM read_parquet({qlit(first_path)}) LIMIT {int(preview_limit)}").fetchall()
            cols_meta = [
                {"name": orig, "canonical_name": canon, "inferred_type": desc[i][1]}
                for i, (orig, canon) in enumerate(zip(orig_hdrs, canon_hdrs))
            ]
            preview_rows = [
                {canon_hdrs[i]: ("" if v is None else str(v)) for i, v in enumerate(r)}
                for r in preview_tuples
            ]
            return FileInspection(
                path=spec,
                exists=True,
                size_bytes=total_size,
                detected_format="parquet",
                compression=compression,
                encoding="binary",
                encoding_method="Parquet footer metadata",
                delimiter=None,
                has_header=True,
                header_confidence=1.0,
                row_count_exact=exact_total,
                row_count_estimate=exact_total,
                column_count=len(canon_hdrs),
                columns=cols_meta,
                preview_rows=preview_rows,
                schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
                warnings=warnings,
                shards=shard_list,
                sha256=compute_file_sha256(first_path) if (compute_hash and len(paths) == 1) else "",
            )

        if ext in (".jsonl", ".ndjson", ".json"):
            if compression in (".zst", ".zstd"):
                with _open_text_stream(first_path, compression, "utf-8") as tf:
                    lines = [ tf.readline() for _ in range(max(preview_limit, 20)) ]
                objs = [json.loads(ln) for ln in lines if ln.strip()]
                raw_cols = list(objs[0].keys()) if objs else []
                orig_hdrs, canon_hdrs, _ = dedup_headers(raw_cols)
                cols_meta = [{"name": o, "canonical_name": c, "inferred_type": "JSON"} for o, c in zip(orig_hdrs, canon_hdrs)]
                preview_rows = [
                    {canon_hdrs[i]: str(obj.get(raw_cols[i], "")) for i in range(len(canon_hdrs))}
                    for obj in objs[:preview_limit]
                ]
                return FileInspection(
                    path=spec,
                    exists=True,
                    size_bytes=total_size,
                    detected_format="jsonl",
                    compression=compression,
                    encoding="utf-8",
                    encoding_method="JSON UTF-8 stream",
                    delimiter=None,
                    has_header=True,
                    header_confidence=1.0,
                    row_count_exact=None,
                    row_count_estimate=None,
                    column_count=len(canon_hdrs),
                    columns=cols_meta,
                    preview_rows=preview_rows,
                    schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
                    warnings=warnings,
                    shards=[{"shard_index": i, "file_name": os.path.basename(p), "file_path": p} for i, p in enumerate(paths)],
                )
            desc = con.execute(f"DESCRIBE SELECT * FROM read_json_auto({qlit(first_path)})").fetchall()
            raw_cols = [r[0] for r in desc]
            orig_hdrs, canon_hdrs, _ = dedup_headers(raw_cols)
            exact_cnt = int(con.execute(f"SELECT COUNT(*) FROM read_json_auto({qlit(first_path)})").fetchone()[0]) if total_size < 50 * 1024 * 1024 else None
            preview_tuples = con.execute(f"SELECT * FROM read_json_auto({qlit(first_path)}) LIMIT {int(preview_limit)}").fetchall()
            cols_meta = [
                {"name": orig, "canonical_name": canon, "inferred_type": desc[i][1]}
                for i, (orig, canon) in enumerate(zip(orig_hdrs, canon_hdrs))
            ]
            preview_rows = [
                {canon_hdrs[i]: ("" if v is None else str(v)) for i, v in enumerate(r)}
                for r in preview_tuples
            ]
            return FileInspection(
                path=spec,
                exists=True,
                size_bytes=total_size,
                detected_format="jsonl" if ext in (".jsonl", ".ndjson") else "json",
                compression=compression,
                encoding="utf-8",
                encoding_method="JSON UTF-8",
                delimiter=None,
                has_header=True,
                header_confidence=1.0,
                row_count_exact=exact_cnt,
                row_count_estimate=exact_cnt,
                column_count=len(canon_hdrs),
                columns=cols_meta,
                preview_rows=preview_rows,
                schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
                warnings=warnings,
                shards=[{"shard_index": i, "file_name": os.path.basename(p), "file_path": p} for i, p in enumerate(paths)],
            )

        if ext == ".xlsx":
            wb = openpyxl.load_workbook(first_path, read_only=True, data_only=True)
            try:
                ws = wb.active
                sample_rows: List[List[str]] = []
                for raw_r in ws.iter_rows(values_only=True):
                    sr = ["" if v is None else str(v) for v in raw_r]
                    if any(c.strip() for c in sr):
                        sample_rows.append(sr)
                    if len(sample_rows) >= max(30, preview_limit + 5):
                        break
                has_hdr, hdr_conf = detect_header_and_confidence(sample_rows, override=header_override)
                if has_hdr and sample_rows:
                    orig_hdrs, canon_hdrs, _ = dedup_headers(sample_rows[0])
                    data_rows = sample_rows[1:]
                else:
                    n_cols = max((len(r) for r in sample_rows), default=0)
                    gen = [f"COL_{c + 1}_{infer_col_type([r[c] for r in sample_rows if c < len(r)])}" for c in range(n_cols)]
                    orig_hdrs, canon_hdrs, _ = dedup_headers(gen)
                    data_rows = sample_rows
                cols_meta = [
                    {
                        "name": orig,
                        "canonical_name": canon,
                        "inferred_type": infer_col_type([r[i] for r in data_rows if i < len(r)]),
                    }
                    for i, (orig, canon) in enumerate(zip(orig_hdrs, canon_hdrs))
                ]
                preview_rows = [
                    {canon_hdrs[i]: (r[i] if i < len(r) else "") for i in range(len(canon_hdrs))}
                    for r in data_rows[:preview_limit]
                ]
                est = (ws.max_row - (1 if has_hdr else 0)) if ws.max_row else len(data_rows)
                return FileInspection(
                    path=spec,
                    exists=True,
                    size_bytes=total_size,
                    detected_format="xlsx",
                    compression=None,
                    encoding="utf-8",
                    encoding_method="OpenPyXL OOXML streaming inspection",
                    delimiter=None,
                    has_header=has_hdr,
                    header_confidence=hdr_conf,
                    row_count_exact=None,
                    row_count_estimate=max(0, est),
                    column_count=len(canon_hdrs),
                    columns=cols_meta,
                    preview_rows=preview_rows,
                    schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
                    warnings=warnings,
                    shards=[{"shard_index": i, "file_name": os.path.basename(p), "file_path": p} for i, p in enumerate(paths)],
                )
            finally:
                wb.close()

        # Delimited text inspection
        encoding, enc_method, enc_warnings = detect_encoding_and_method(first_path, compression)
        warnings.extend(enc_warnings)
        with _open_text_stream(first_path, compression, encoding) as tf:
            sample_chars = tf.read(262_144)

        delim = detect_delimiter_multiline(sample_chars, override=delimiter_override)
        parsed_rows: List[List[str]] = []
        ragged_seen = 0
        try:
            for row in csv.reader(io.StringIO(sample_chars), delimiter=delim, quotechar='"'):
                if any(c.strip() for c in row):
                    parsed_rows.append(row)
                if len(parsed_rows) >= 80:
                    break
        except csv.Error as cerr:
            warnings.append(f"CSV structural irregularity observed in sample ({cerr}); repair parser will engage on run.")
            for ln in sample_chars.splitlines()[:80]:
                if ln.strip():
                    parsed_rows.append(ln.split(delim))

        has_hdr, hdr_conf = detect_header_and_confidence(parsed_rows, override=header_override)
        if has_hdr and parsed_rows:
            orig_hdrs, canon_hdrs, _ = dedup_headers(parsed_rows[0])
            data_rows = parsed_rows[1:]
        else:
            n_cols = max((len(r) for r in parsed_rows), default=0)
            gen = [
                f"COL_{c + 1}_{infer_col_type([r[c] for r in parsed_rows if c < len(r)])}"
                for c in range(n_cols)
            ]
            orig_hdrs, canon_hdrs, _ = dedup_headers(gen)
            data_rows = parsed_rows
            if parsed_rows:
                warnings.append("Headerless file inferred; generated column type suffixes are heuristic inferences.")

        expected_cols = len(canon_hdrs)
        for r in data_rows:
            if len(r) != expected_cols:
                ragged_seen += 1
        if ragged_seen > 0:
            warnings.append(
                f"Detected {ragged_seen} sample row(s) with column count != {expected_cols} (possible unquoted delimiter or short row)."
            )

        # Estimate or count rows rapidly if uncompressed and <= 32MB
        exact_cnt: Optional[int] = None
        est_cnt: Optional[int] = None
        if compression is None and total_size <= 32 * 1024 * 1024:
            line_total = 0
            for p in paths:
                with open(p, "rb") as bf:
                    while True:
                        b = bf.read(1024 * 1024)
                        if not b:
                            break
                        line_total += b.count(b"\n")
                # Check if last byte lacked newline
                if os.path.getsize(p) > 0:
                    with open(p, "rb") as bf:
                        bf.seek(-1, os.SEEK_END)
                        if bf.read(1) != b"\n":
                            line_total += 1
            est_cnt = max(0, line_total - (len(paths) if has_hdr else 0))
        elif sample_chars and len(sample_chars.encode("utf-8")) > 0 and compression is None:
            avg_bytes = max(16.0, len(sample_chars.encode(encoding, errors="ignore")) / max(len(parsed_rows), 1))
            est_cnt = max(0, int(total_size / avg_bytes) - (len(paths) if has_hdr else 0))

        cols_meta = [
            {
                "name": orig,
                "canonical_name": canon,
                "inferred_type": infer_col_type([r[i] for r in data_rows if i < len(r)]),
            }
            for i, (orig, canon) in enumerate(zip(orig_hdrs, canon_hdrs))
        ]
        preview_rows = [
            {canon_hdrs[i]: (r[i] if i < len(r) else "") for i in range(len(canon_hdrs))}
            for r in data_rows[:preview_limit]
        ]

        return FileInspection(
            path=spec,
            exists=True,
            size_bytes=total_size,
            detected_format="delimited",
            compression=compression,
            encoding=encoding,
            encoding_method=enc_method,
            delimiter=delim,
            has_header=has_hdr,
            header_confidence=hdr_conf,
            row_count_exact=exact_cnt,
            row_count_estimate=est_cnt,
            column_count=len(canon_hdrs),
            columns=cols_meta,
            preview_rows=preview_rows,
            schema_fingerprint=compute_schema_fingerprint(canon_hdrs),
            warnings=warnings,
            shards=[{"shard_index": i, "file_name": os.path.basename(p), "file_path": p} for i, p in enumerate(paths)],
            sha256=compute_file_sha256(first_path) if (compute_hash and len(paths) == 1) else "",
        )
    finally:
        con.close()
