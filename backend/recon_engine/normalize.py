"""Canonical SQL normalization, column mapping validation, and decimal-safe tolerances."""
from __future__ import annotations

import fnmatch
import math
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Sequence, Set, Tuple

import duckdb

from .config import Config
from .models import ConfigurationError


def qident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def qlit(val: str) -> str:
    return "'" + str(val).replace("'", "''") + "'"


def validate_and_plan_column_mapping(
    src_headers: Sequence[str],
    tgt_headers: Sequence[str],
    col_map: Dict[str, str],
) -> Tuple[List[str], Dict[str, str]]:
    """
    Validate column mappings for missing source/target columns, collisions, and cycles
    BEFORE mutating any relation.

    Returns:
      - mapped_src_headers: List of canonical uppercase column names after applying col_map
      - effective_rename_map: Dict[old_upper_name, new_upper_name]
    """
    src_upper = [h.strip().upper() for h in src_headers]
    tgt_upper_set = {h.strip().upper() for h in tgt_headers}
    src_set = set(src_upper)

    if not col_map:
        return src_upper, {}

    missing_src = [s for s in col_map if s not in src_set]
    if missing_src:
        raise ConfigurationError(
            f"Column mapping references missing Source column(s): {missing_src}. "
            f"Available Source columns: {src_upper}"
        )

    missing_tgt = [t for t in col_map.values() if t not in tgt_upper_set]
    if missing_tgt:
        raise ConfigurationError(
            f"Column mapping targets column(s) absent from Target dataset: {missing_tgt}. "
            f"Available Target columns: {sorted(tgt_upper_set)}"
        )

    # Check resulting mapped names for duplicate collisions (including cycles / overwriting unmapped cols)
    mapped_headers: List[str] = []
    origin_by_final: Dict[str, str] = {}
    effective_renames: Dict[str, str] = {}
    for orig in src_upper:
        dest = col_map.get(orig, orig)
        if dest in origin_by_final:
            prev_orig = origin_by_final[dest]
            raise ConfigurationError(
                f"Column mapping collision: Source columns {prev_orig!r} and {orig!r} both resolve to {dest!r}."
            )
        origin_by_final[dest] = orig
        mapped_headers.append(dest)
        if dest != orig:
            effective_renames[orig] = dest

    return mapped_headers, effective_renames


def apply_column_mapping_safe(
    con: duckdb.DuckDBPyConnection,
    table_name: str,
    headers: Sequence[str],
    tgt_headers: Sequence[str],
    col_map: Dict[str, str],
) -> List[str]:
    """Validate column map, then rename safely (handling swap cycles via temporary names)."""
    mapped_headers, effective_renames = validate_and_plan_column_mapping(headers, tgt_headers, col_map)
    if not effective_renames:
        return mapped_headers

    # Two-phase rename prevents collisions on swap cycles like A->B, B->A
    temp_names: Dict[str, str] = {}
    for idx, (old_name, _) in enumerate(effective_renames.items()):
        tmp = f"__recon_map_tmp_{idx}__"
        con.execute(f"ALTER TABLE {qident(table_name)} RENAME COLUMN {qident(old_name)} TO {qident(tmp)}")
        temp_names[old_name] = tmp

    for old_name, new_name in effective_renames.items():
        tmp = temp_names[old_name]
        con.execute(f"ALTER TABLE {qident(table_name)} RENAME COLUMN {qident(tmp)} TO {qident(new_name)}")

    return mapped_headers


def is_column_ignored(
    col: str,
    ignore_set: Set[str],
    ignore_patterns: Sequence[str],
    include_set: Set[str],
    key_set: Set[str],
    allow_key_ignore_override: bool = False,
) -> bool:
    up = col.strip().upper()
    if up in key_set and not allow_key_ignore_override:
        return False
    if up in ignore_set:
        return True
    if any(fnmatch.fnmatch(up, pat) for pat in ignore_patterns):
        return True
    if include_set and up not in include_set:
        return True
    return False


def resolve_compared_columns(
    src_headers: Sequence[str],
    tgt_headers: Sequence[str],
    keys: Sequence[str],
    cfg: Config,
) -> Tuple[List[str], List[str], List[str]]:
    """
    Return (val_cols, only_src_cols, only_tgt_cols) with explicit key protection.
    """
    set_a = set(src_headers)
    set_b = set(tgt_headers)
    key_set = {k.strip().upper() for k in keys}
    ignore_set = set(cfg.ignore_columns)
    include_set = set(cfg.include_columns)

    val_cols = [
        c for c in src_headers
        if c in set_b and c not in key_set
        and not is_column_ignored(
            c, ignore_set, cfg.ignore_patterns, include_set, key_set, cfg.allow_key_ignore_override
        )
    ]
    only_src_cols = [
        c for c in src_headers
        if c not in set_b and c not in key_set
        and not is_column_ignored(
            c, ignore_set, cfg.ignore_patterns, include_set, key_set, cfg.allow_key_ignore_override
        )
    ]
    only_tgt_cols = [
        c for c in tgt_headers
        if c not in set_a and c not in key_set
        and not is_column_ignored(
            c, ignore_set, cfg.ignore_patterns, include_set, key_set, cfg.allow_key_ignore_override
        )
    ]
    return val_cols, only_src_cols, only_tgt_cols


def build_norm_expr(col_name: str, is_key: bool, cfg: Config, table_alias: Optional[str] = None) -> str:
    """
    Build vectorized DuckDB SQL expression returning canonical VARCHAR (or SQL NULL for canonical NULL).

    Semantics:
    - Canonical NULL -> SQL NULL (`CAST(NULL AS VARCHAR)`), preventing NULL=NULL primary-key collisions.
    - Unsigned leading-zero identifiers matching `^0[0-9]+$` (e.g. `00123`) remain strings (`'00123'`).
      Explicitly signed strings like `+00123` or `-00123` follow numeric canonicalization (`'123'`, `'-123'`).
    - Exact decimal canonicalization via `DECIMAL(38, 18)` (with underflow/precision guards) and `HUGEINT`
      for pure integers up to 38 digits. Never uses `DOUBLE` silently when exact representation exists.
    - Pure dates (without time/timezone suffixes) normalize to `YYYY-MM-DD` according to `cfg.date_order`
      (`MDY`, `DMY`, or `ISO_ONLY`), keeping timezone-aware timestamps distinct from date-only strings.
    """
    prefix = f"{table_alias}." if table_alias else ""
    col_ref = f"CAST({prefix}{qident(col_name)} AS VARCHAR)"

    if cfg.no_trim:
        cleaned = col_ref
    else:
        cleaned = f"trim({col_ref})"

    case_fn = (lambda expr: expr) if cfg.case_sensitive else (lambda expr: f"lower({expr})")

    null_lits = ", ".join(qlit(tok.lower()) for tok in cfg.null_tokens)
    # Null check uses trimmed lower token unless no_trim preserves non-empty whitespace
    if cfg.no_trim:
        null_cond = f"({cleaned} IS NULL OR lower({cleaned}) IN ({null_lits}))"
    else:
        null_cond = f"({cleaned} IS NULL OR lower({cleaned}) IN ({null_lits}))"

    # Guard against NaN/Inf strings falling into DOUBLE cast
    not_nan_inf = f"lower(trim({cleaned})) NOT IN ('nan', '+nan', '-nan', 'inf', '+inf', '-inf', 'infinity', '+infinity', '-infinity')"

    # Pure integer literal (not unsigned leading-zero code, which is caught earlier)
    is_pure_int = f"regexp_matches({cleaned}, '^[+-]?[0-9]+$')"
    huge_cast = f"TRY_CAST({cleaned} AS HUGEINT)"

    # Exact decimal check: avoid DECIMAL(38,18) if non-exponent decimal has >18 non-zero fractional digits
    has_excess_frac = f"regexp_matches({cleaned}, '^[+-]?[0-9]*\\.[0-9]{{18,}}[1-9]')"
    dec_cast = f"TRY_CAST({cleaned} AS DECIMAL(38, 18))"
    dbl_cast = f"TRY_CAST({cleaned} AS DOUBLE)"
    dec_str = (
        f"CASE WHEN {dec_cast} = 0 THEN '0' ELSE "
        f"regexp_replace(regexp_replace(CAST({dec_cast} AS VARCHAR), "
        f"'(\\.[0-9]*?[1-9])0+$', '\\1'), '\\.0+$', '') END"
    )
    # Arbitrary-precision decimal string normalizer when >18 fractional digits exist without exponent
    exact_long_dec_str = (
        f"CASE WHEN regexp_matches({cleaned}, '^[+-]?0*(\\.0*)?$') THEN '0' "
        f"ELSE regexp_replace("
        f"  regexp_replace("
        f"    regexp_replace({cleaned}, '^\\+', ''), "
        f"    '^(-?)0+([1-9])', '\\1\\2'"
        f"  ), "
        f"  '(\\.[0-9]*?[1-9])0+$', '\\1'"
        f") END"
    )
    dbl_str = (
        f"CASE WHEN {dbl_cast} = 0 THEN '0' ELSE "
        f"regexp_replace(regexp_replace(printf('%.15g', {dbl_cast}), "
        f"'(\\.[0-9]*?[1-9])0+(e|$)', '\\1\\2'), '\\.0+(e|$)', '\\1') END"
    )

    branches: List[str] = [
        f"WHEN {null_cond} THEN CAST(NULL AS VARCHAR)",
        f"WHEN regexp_matches({cleaned}, '^0[0-9]+$') THEN {case_fn(cleaned)}",
    ]

    if cfg.normalize_booleans:
        true_tokens = ["'true'", "'yes'", "'y'"]
        false_tokens = ["'false'", "'no'", "'n'"]
        if cfg.bool_allow_tf:
            true_tokens.append("'t'")
            false_tokens.append("'f'")
        if cfg.bool_allow_numeric:
            true_tokens.append("'1'")
            false_tokens.append("'0'")
        branches.append(f"WHEN lower({cleaned}) IN ({', '.join(true_tokens)}) THEN 'true'")
        branches.append(f"WHEN lower({cleaned}) IN ({', '.join(false_tokens)}) THEN 'false'")

    if cfg.normalize_dates:
        # Only normalize pure date strings (no time 'T', ':', or timezone suffixes) to YYYY-MM-DD
        is_pure_date_shape = f"regexp_matches({cleaned}, '^[0-9]{{1,4}}[-/][0-9]{{1,2}}[-/][0-9]{{1,4}}$')"
        iso_exprs = [
            f"TRY_CAST(TRY_STRPTIME({cleaned}, '%Y-%m-%d') AS DATE)",
            f"TRY_CAST(TRY_STRPTIME({cleaned}, '%Y/%m/%d') AS DATE)",
        ]
        if cfg.date_order == "MDY":
            order_exprs = iso_exprs + [
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%m/%d/%Y') AS DATE)",
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%m-%d-%Y') AS DATE)",
                # Unambiguous day-first only when first component > 12 falls through strptime('%m...') -> NULL
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%d-%m-%Y') AS DATE)",
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%d/%m/%Y') AS DATE)",
            ]
        elif cfg.date_order == "DMY":
            order_exprs = iso_exprs + [
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%d-%m-%Y') AS DATE)",
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%d/%m/%Y') AS DATE)",
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%m/%d/%Y') AS DATE)",
                f"TRY_CAST(TRY_STRPTIME({cleaned}, '%m-%d-%Y') AS DATE)",
            ]
        else:  # ISO_ONLY
            order_exprs = iso_exprs

        date_expr = f"COALESCE({', '.join(order_exprs)})"
        branches.append(f"WHEN {is_pure_date_shape} AND {date_expr} IS NOT NULL THEN CAST({date_expr} AS VARCHAR)")

    branches.extend([
        # Pure integers up to 38 digits via HUGEINT
        f"WHEN {is_pure_int} AND {huge_cast} IS NOT NULL THEN CAST({huge_cast} AS VARCHAR)",
        # Ultra-high fractional scale decimal literals (>18 non-zero decimal digits, no exponent)
        f"WHEN {has_excess_frac} THEN {exact_long_dec_str}",
        # Standard exact DECIMAL(38,18), guarded against underflowing tiny non-zero scientific values (e.g. -1e-30) to 0
        f"WHEN {not_nan_inf} AND {dec_cast} IS NOT NULL "
        f"AND NOT ({dec_cast} = 0 AND {dbl_cast} IS NOT NULL AND {dbl_cast} <> 0) THEN {dec_str}",
        # Extreme scientific notation outside DECIMAL(38,18) range
        f"WHEN {not_nan_inf} AND {dbl_cast} IS NOT NULL AND isfinite({dbl_cast}) THEN {dbl_str}",
        f"ELSE {case_fn(cleaned)}",
    ])

    return f"CASE {' '.join(branches)} END"


def get_col_tolerances(col: str, cfg: Config) -> Tuple[float, float]:
    tol_spec = cfg.col_tolerances.get(col.strip().upper(), {})
    return float(tol_spec.get("abs_tol", cfg.abs_tol)), float(tol_spec.get("rel_tol", cfg.rel_tol))


def _format_decimal_literal(val: float) -> str:
    d = Decimal(str(val))
    s = format(d, "f")
    return s


def build_col_diff_predicate(col: str, cfg: Config, s_alias: str = "s", t_alias: str = "t") -> Tuple[str, str]:
    """
    Build a DuckDB boolean SQL expression that evaluates to TRUE when s.col and t.col DIFFER.

    Returns (predicate_sql, approx_fallback_check_sql).
    - Zero tolerance: exact `(s.col IS DISTINCT FROM t.col)`.
    - Positive tolerance:
      * Never equates leading-zero string codes (`^0[0-9]+$`) or non-numeric strings.
      * Evaluates `ABS(sa_dec - ta_dec)` using exact `DECIMAL(38, 18)` subtraction first.
      * Uses finite `DOUBLE` fallback ONLY when values are numeric outside `DECIMAL(38, 18)` range.
    """
    qc = qident(col)
    sc = f"{s_alias}.{qc}"
    tc = f"{t_alias}.{qc}"
    abs_tol, rel_tol = get_col_tolerances(col, cfg)

    if abs_tol <= 0.0 and rel_tol <= 0.0:
        return f"({sc} IS DISTINCT FROM {tc})", "FALSE"

    not_lead_zero = f"(NOT regexp_matches({sc}, '^0[0-9]+$') AND NOT regexp_matches({tc}, '^0[0-9]+$'))"
    not_nan_inf = (
        f"(lower({sc}) NOT IN ('nan', '+nan', '-nan', 'inf', '+inf', '-inf', 'infinity') AND "
        f"lower({tc}) NOT IN ('nan', '+nan', '-nan', 'inf', '+inf', '-inf', 'infinity'))"
    )

    sa_dec = f"TRY_CAST({sc} AS DECIMAL(38, 18))"
    ta_dec = f"TRY_CAST({tc} AS DECIMAL(38, 18))"
    sa_dbl = f"TRY_CAST({sc} AS DOUBLE)"
    ta_dbl = f"TRY_CAST({tc} AS DOUBLE)"

    # Ensure tiny scientific notation that underflows DECIMAL(38,18) to 0 uses double fallback instead of false 0
    sa_dec_exact = f"({sa_dec} IS NOT NULL AND NOT ({sa_dec} = 0 AND {sa_dbl} IS NOT NULL AND {sa_dbl} <> 0))"
    ta_dec_exact = f"({ta_dec} IS NOT NULL AND NOT ({ta_dec} = 0 AND {ta_dbl} IS NOT NULL AND {ta_dbl} <> 0))"
    both_dec = f"({sc} IS NOT NULL AND {tc} IS NOT NULL AND {not_lead_zero} AND {not_nan_inf} AND {sa_dec_exact} AND {ta_dec_exact})"

    abs_dec_lit = f"TRY_CAST({qlit(_format_decimal_literal(abs_tol))} AS DECIMAL(38, 18))"
    diff_dec = f"ABS({sa_dec} - {ta_dec})"
    max_mag_dec = f"GREATEST(ABS({sa_dec}), ABS({ta_dec}))"

    within_parts: List[str] = []
    if abs_tol > 0.0:
        within_parts.append(f"({abs_dec_lit} IS NOT NULL AND {diff_dec} <= {abs_dec_lit})")
    if rel_tol > 0.0:
        # Exact decimal product with dynamic scale up to 12, falling back to exact diff_dec cast only on 38-digit product overflow
        rel_d = Decimal(str(rel_tol))
        sign, digits, exp = rel_d.as_tuple()
        scale = min(12, max(0, -int(exp)))
        rel_str = format(round(rel_d, scale), "f")
        prec = max(scale + 2, len(rel_str.replace(".", "").lstrip("0")) + scale + 1)
        prec = min(18, prec)
        rel_dec_expr = f"CAST({qlit(rel_str)} AS DECIMAL({prec}, {scale}))"
        # Notice: DECIMAL(38,18) * DECIMAL(prec, scale) can exceed 38 precision if scale+18 > 20;
        # casting max_mag_dec to DECIMAL(38, 12) when it fits keeps 14 integer digits + 24 fractional digits exact!
        prod_try = f"TRY_CAST({max_mag_dec} AS DECIMAL(30, 12)) * {rel_dec_expr}"
        within_rel = (
            f"CASE WHEN TRY_CAST({max_mag_dec} AS DECIMAL(30, 12)) IS NOT NULL "
            f"THEN (CAST({diff_dec} AS DECIMAL(38, 18)) <= {prod_try}) "
            f"ELSE (CAST({diff_dec} AS DOUBLE) <= {float(rel_tol)} * CAST({max_mag_dec} AS DOUBLE)) END"
        )
        within_parts.append(f"({within_rel})")

    within_dec_sql = " OR ".join(within_parts) if within_parts else "FALSE"

    both_dbl = (
        f"({sc} IS NOT NULL AND {tc} IS NOT NULL AND {not_lead_zero} AND {not_nan_inf} "
        f"AND {sa_dbl} IS NOT NULL AND {ta_dbl} IS NOT NULL AND isfinite({sa_dbl}) AND isfinite({ta_dbl}))"
    )
    within_dbl_sql = f"(ABS({sa_dbl} - {ta_dbl}) <= GREATEST({float(abs_tol)}, {float(rel_tol)} * GREATEST(ABS({sa_dbl}), ABS({ta_dbl}))))"

    pred_sql = (
        f"(CASE "
        f"WHEN ({sc} IS NOT DISTINCT FROM {tc}) THEN FALSE "
        f"WHEN {both_dec} THEN NOT ({within_dec_sql}) "
        f"WHEN {both_dbl} THEN NOT {within_dbl_sql} "
        f"ELSE TRUE END)"
    )
    approx_used_sql = f"(({sc} IS DISTINCT FROM {tc}) AND (NOT {both_dec}) AND {both_dbl})"
    return pred_sql, approx_used_sql


def cells_equal_python(va: Optional[str], vb: Optional[str], col_name: str, cfg: Config) -> bool:
    """Decimal-safe Python equality check for Excel/UI cell styling parity with DuckDB."""
    null_set = {t.lower() for t in cfg.null_tokens} | {"null"}

    def _is_null(v: Optional[str]) -> bool:
        if v is None:
            return True
        s = str(v)
        if not cfg.no_trim:
            s = s.strip()
        return s.lower() in null_set

    na, nb = _is_null(va), _is_null(vb)
    if na and nb:
        return True
    if na != nb:
        return False

    sa = str(va) if cfg.no_trim else str(va).strip()
    sb = str(vb) if cfg.no_trim else str(vb).strip()
    cmp_a = sa if cfg.case_sensitive else sa.lower()
    cmp_b = sb if cfg.case_sensitive else sb.lower()
    if cmp_a == cmp_b:
        return True

    # Leading-zero codes never match numbers via tolerance
    if (len(sa) > 1 and sa[0] == "0" and sa.isdigit()) or (len(sb) > 1 and sb[0] == "0" and sb.isdigit()):
        return False

    abs_tol, rel_tol = get_col_tolerances(col_name, cfg)
    if abs_tol > 0.0 or rel_tol > 0.0:
        try:
            da, db = Decimal(sa), Decimal(sb)
            if da.is_finite() and db.is_finite():
                diff = abs(da - db)
                thresh = max(Decimal(str(abs_tol)), Decimal(str(rel_tol)) * max(abs(da), abs(db)))
                return diff <= thresh
        except InvalidOperation:
            try:
                fa, fb = float(sa), float(sb)
                if math.isfinite(fa) and math.isfinite(fb):
                    return abs(fa - fb) <= max(abs_tol, rel_tol * max(abs(fa), abs(fb)))
            except ValueError:
                pass
    return False
