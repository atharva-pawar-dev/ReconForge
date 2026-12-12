"""Out-of-core alignment, duplicate/null-key handling, comparison, aggregates, and persistent diff store."""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import duckdb

from .config import COL_COMPARE_BATCH, Config
from .models import (
    EXTENDED_STATUS_ORDER,
    STATUS_ORDER,
    CancelChecker,
    ColumnAggregate,
    ConfigurationError,
    DuplicateKeyError,
    ReconEngineError,
    ReconStats,
)
from .normalize import build_col_diff_predicate, build_norm_expr, qident, qlit

_PII_NAME_HINTS = ("SSN", "TAX_ID", "EMAIL", "PHONE", "MOBILE", "CARD", "IBAN", "PASSPORT", "DOB", "NAME", "ADDR", "STREET")


def resolve_pii_masked_columns(
    val_cols: Sequence[str],
    cfg: Config,
    key_cols: Sequence[str] = (),
) -> Set[str]:
    """Determine which value or key columns should be masked for presentation."""
    if not cfg.pii_mask_enabled:
        return set()
    value_set = {c.strip().upper() for c in val_cols if c.strip()}
    candidates = value_set | {c.strip().upper() for c in key_cols if c.strip()}
    if cfg.pii_mask_columns:
        return {
            c.strip().upper()
            for c in cfg.pii_mask_columns
            if c.strip().upper() in candidates
        }
    heuristic = {
        c for c in candidates
        if any(h in c.upper() for h in _PII_NAME_HINTS)
    }
    return heuristic if heuristic else value_set


def mask_pii_value_sql(expr: str) -> str:
    """SQL expression masking a non-null string while preserving length hint and first/last char for >=6 chars."""
    return (
        f"CASE "
        f"WHEN {expr} IS NULL THEN NULL "
        f"WHEN length({expr}) <= 2 THEN '***' "
        f"WHEN length({expr}) <= 5 THEN left({expr}, 1) || '***' "
        f"ELSE left({expr}, 1) || '***' || right({expr}, 1) || ' (len=' || CAST(length({expr}) AS VARCHAR) || ')' "
        f"END"
    )


def pii_presentation_value_sql(alias: str, col: str, masked_set: Set[str]) -> str:
    raw_expr = f"CAST({alias}.{qident(col)} AS VARCHAR)"
    if col.strip().upper() in masked_set:
        return f"COALESCE({mask_pii_value_sql(raw_expr)}, 'NULL')"
    return f"COALESCE({raw_expr}, 'NULL')"


def mask_pii_value_py(val: Optional[str]) -> Optional[str]:
    if val is None or val == "NULL":
        return val
    s = str(val)
    if len(s) <= 2:
        return "***"
    if len(s) <= 5:
        return s[0] + "***"
    return f"{s[0]}***{s[-1]} (len={len(s)})"


def materialize_normalized_from_view(
    con: duckdb.DuckDBPyConnection,
    view_name: str,
    norm_table: str,
    src_headers: Sequence[str],
    rename_map: Dict[str, str],
    cfg: Config,
) -> List[str]:
    """
    Single-pass CTAS from streaming input view directly into normalized table (with mapped column names).
    Also creates `<norm_table>_raw_view` exposing mapped column names over the streaming view with zero extra disk copy.
    """
    norm_exprs = ["__row_id"]
    raw_view_exprs = ["__row_id"]
    final_headers: List[str] = []

    for orig_col in src_headers:
        dest_col = rename_map.get(orig_col, orig_col)
        final_headers.append(dest_col)
        norm_exprs.append(f"{build_norm_expr(orig_col, is_key=False, cfg=cfg)} AS {qident(dest_col)}")
        raw_view_exprs.append(f"CAST({qident(orig_col)} AS VARCHAR) AS {qident(dest_col)}")

    raw_mapped_view = f"{norm_table}_raw_view"
    con.execute(f"DROP VIEW IF EXISTS {qident(raw_mapped_view)}")
    con.execute(f"CREATE VIEW {qident(raw_mapped_view)} AS SELECT {', '.join(raw_view_exprs)} FROM {qident(view_name)}")

    con.execute(f"DROP TABLE IF EXISTS {qident(norm_table)}")
    con.execute(f"CREATE TABLE {qident(norm_table)} AS SELECT {', '.join(norm_exprs)} FROM {qident(view_name)}")
    return final_headers


def reconcile_duckdb(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    na: int,
    nb: int,
    cfg: Config,
    cancel_check: Optional[CancelChecker] = None,
) -> ReconStats:
    """
    Align Source and Target on composite keys without NULL=NULL collisions or large-table PRIMARY KEY indexes.
    """
    key_grp = ", ".join(qident(k) for k in keys)
    key_join = " AND ".join(f"s.{qident(k)} = t.{qident(k)}" for k in keys)
    null_key_pred = " OR ".join(f"{qident(k)} IS NULL" for k in keys)
    valid_key_pred = " AND ".join(f"{qident(k)} IS NOT NULL" for k in keys)

    # 1. Isolate NULL / invalid primary key rows first so NULL never matches NULL
    con.execute(f"CREATE TABLE invalid_keys_src AS SELECT __row_id FROM {qident(src_norm)} WHERE {null_key_pred}")
    con.execute(f"CREATE TABLE invalid_keys_tgt AS SELECT __row_id FROM {qident(tgt_norm)} WHERE {null_key_pred}")

    invalid_src_cnt = int(con.execute("SELECT COUNT(*) FROM invalid_keys_src").fetchone()[0])
    invalid_tgt_cnt = int(con.execute("SELECT COUNT(*) FROM invalid_keys_tgt").fetchone()[0])
    valid_rows_src = max(0, na - invalid_src_cnt)
    valid_rows_tgt = max(0, nb - invalid_tgt_cnt)

    # 2. Rank valid-key rows deterministically per duplicate policy
    if cfg.dup_mode == "multiset" and val_cols:
        order_cols = ", ".join([f"{qident(c)} NULLS LAST" for c in val_cols] + ["__row_id"])
    else:
        order_cols = "__row_id"

    con.execute(
        f"CREATE TABLE src_ranked AS "
        f"SELECT __row_id, {key_grp}, row_number() OVER (PARTITION BY {key_grp} ORDER BY {order_cols}) AS __occ "
        f"FROM {qident(src_norm)} WHERE {valid_key_pred}"
    )
    con.execute(
        f"CREATE TABLE tgt_ranked AS "
        f"SELECT __row_id, {key_grp}, row_number() OVER (PARTITION BY {key_grp} ORDER BY {order_cols}) AS __occ "
        f"FROM {qident(tgt_norm)} WHERE {valid_key_pred}"
    )

    distinct_keys_src = int(con.execute("SELECT COUNT(*) FROM src_ranked WHERE __occ = 1").fetchone()[0])
    distinct_keys_tgt = int(con.execute("SELECT COUNT(*) FROM tgt_ranked WHERE __occ = 1").fetchone()[0])
    raw_dups_a = int(con.execute("SELECT COUNT(*) FROM src_ranked WHERE __occ > 1").fetchone()[0])
    raw_dups_b = int(con.execute("SELECT COUNT(*) FROM tgt_ranked WHERE __occ > 1").fetchone()[0])

    if cfg.dup_mode == "error" and (raw_dups_a > 0 or raw_dups_b > 0):
        raise DuplicateKeyError(
            f"Duplicate primary keys detected (--dup-mode error): "
            f"Source duplicates={raw_dups_a:,}, Target duplicates={raw_dups_b:,}.",
            duplicates_src=raw_dups_a,
            duplicates_tgt=raw_dups_b,
        )

    if cancel_check and cancel_check():
        raise ReconEngineError("Reconciliation cancelled by user request.")

    if cfg.dup_mode == "multiset":
        con.execute("CREATE TABLE src_dups AS SELECT __row_id FROM src_ranked WHERE FALSE")
        con.execute("CREATE TABLE tgt_dups AS SELECT __row_id FROM tgt_ranked WHERE FALSE")
        con.execute("CREATE TEMP VIEW src_active AS SELECT * FROM src_ranked")
        con.execute("CREATE TEMP VIEW tgt_active AS SELECT * FROM tgt_ranked")
        align_join = f"{key_join} AND s.__occ = t.__occ"
        dup_a_count = 0
        dup_b_count = 0
    else:
        con.execute("CREATE TABLE src_dups AS SELECT __row_id FROM src_ranked WHERE __occ > 1")
        con.execute("CREATE TABLE tgt_dups AS SELECT __row_id FROM tgt_ranked WHERE __occ > 1")
        con.execute("CREATE TEMP VIEW src_active AS SELECT * FROM src_ranked WHERE __occ = 1")
        con.execute("CREATE TEMP VIEW tgt_active AS SELECT * FROM tgt_ranked WHERE __occ = 1")
        align_join = key_join
        dup_a_count = raw_dups_a
        dup_b_count = raw_dups_b

    # 3. One-to-one key alignment into unindexed heap tables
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

    con.execute("DROP VIEW IF EXISTS src_active")
    con.execute("DROP VIEW IF EXISTS tgt_active")
    con.execute("DROP TABLE IF EXISTS src_ranked")
    con.execute("DROP TABLE IF EXISTS tgt_ranked")

    n_aligned = int(con.execute("SELECT COUNT(*) FROM aligned_pairs").fetchone()[0])
    count_only_src = int(con.execute("SELECT COUNT(*) FROM only_src").fetchone()[0])
    count_only_tgt = int(con.execute("SELECT COUNT(*) FROM only_tgt").fetchone()[0])

    max_rows = max(na, nb)
    key_match_rate_pct = (n_aligned / max_rows * 100.0) if max_rows > 0 else (100.0 if na == 0 and nb == 0 else 0.0)

    # 4. Spill-friendly unindexed heap table for mismatch pairs (NO PRIMARY KEY ART index!)
    con.execute("CREATE TABLE mismatch_stage (src_row_id BIGINT, tgt_row_id BIGINT)")
    col_counts: Dict[str, int] = {}
    col_examples: Dict[str, Tuple[List[str], str, str]] = {}
    approx_fallback_cols: List[str] = []

    num_batches = 0
    for start in range(0, len(val_cols), COL_COMPARE_BATCH):
        if cancel_check and cancel_check():
            raise ReconEngineError("Reconciliation cancelled by user request.")
        num_batches += 1
        batch = val_cols[start: start + COL_COMPARE_BATCH]
        preds_and_approx = [build_col_diff_predicate(c, cfg, s_alias="s", t_alias="t") for c in batch]
        diff_exprs = [pa[0] for pa in preds_and_approx]
        approx_exprs = [pa[1] for pa in preds_and_approx]
        any_diff = " OR ".join(diff_exprs)

        agg_parts: List[str] = []
        for idx in range(len(batch)):
            d = diff_exprs[idx]
            apx = approx_exprs[idx]
            agg_parts.append(f"COALESCE(SUM(CASE WHEN {d} THEN 1 ELSE 0 END), 0)")
            agg_parts.append(f"MIN(CASE WHEN {d} THEN p.src_row_id END)")
            agg_parts.append(f"COALESCE(SUM(CASE WHEN {apx} THEN 1 ELSE 0 END), 0)")

        row = con.execute(
            f"SELECT {', '.join(agg_parts)} "
            f"FROM aligned_pairs p "
            f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
            f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id"
        ).fetchone()

        for idx, c in enumerate(batch):
            cnt = int(row[3 * idx])
            apx_cnt = int(row[3 * idx + 2])
            if apx_cnt > 0:
                approx_fallback_cols.append(c)
            if cnt > 0:
                col_counts[c] = cnt
                ex_src_id = int(row[3 * idx + 1])
                k_select = ", ".join(f"s.{qident(k)}" for k in keys)
                ex_row = con.execute(
                    f"SELECT {k_select}, s.{qident(c)}, t.{qident(c)} "
                    f"FROM aligned_pairs p "
                    f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
                    f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id "
                    f"WHERE p.src_row_id = {ex_src_id}"
                ).fetchone()
                ex_keys = ["NULL" if v is None else str(v) for v in ex_row[: len(keys)]]
                ex_s = "NULL" if ex_row[len(keys)] is None else str(ex_row[len(keys)])
                ex_t = "NULL" if ex_row[len(keys) + 1] is None else str(ex_row[len(keys) + 1])
                col_examples[c] = (ex_keys, ex_s, ex_t)

        con.execute(
            f"INSERT INTO mismatch_stage "
            f"SELECT p.src_row_id, p.tgt_row_id "
            f"FROM aligned_pairs p "
            f"JOIN {qident(src_norm)} s ON p.src_row_id = s.__row_id "
            f"JOIN {qident(tgt_norm)} t ON p.tgt_row_id = t.__row_id "
            f"WHERE {any_diff}"
        )

    if num_batches <= 1:
        con.execute("ALTER TABLE mismatch_stage RENAME TO mismatch_pairs")
    else:
        # Spillable hash-aggregate deduplication across batches (zero index memory overhead!)
        con.execute(
            "CREATE TABLE mismatch_pairs AS "
            "SELECT src_row_id, MIN(tgt_row_id) AS tgt_row_id "
            "FROM mismatch_stage GROUP BY src_row_id"
        )
        con.execute("DROP TABLE mismatch_stage")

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
        valid_key_rows_src=valid_rows_src,
        valid_key_rows_tgt=valid_rows_tgt,
        distinct_keys_src=distinct_keys_src,
        distinct_keys_tgt=distinct_keys_tgt,
        aligned_count=n_aligned,
        invalid_key_src_count=invalid_src_cnt,
        invalid_key_tgt_count=invalid_tgt_cnt,
        approx_tolerance_fallback_cols=approx_fallback_cols,
    )


def compute_column_aggregates(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    val_cols: Sequence[str],
    na: int,
    nb: int,
    cfg: Config,
) -> List[ColumnAggregate]:
    """Compute decimal-safe numeric control totals, null counts, and exact/advisory-approx distinct counts."""
    use_approx_distinct = max(na, nb) > cfg.approx_distinct_threshold
    distinct_fn = "approx_count_distinct" if use_approx_distinct else "COUNT(DISTINCT"
    distinct_method = (
        "HyperLogLog (approx_count_distinct, ~1-2% std error; advisory only)"
        if use_approx_distinct
        else "Exact COUNT(DISTINCT)"
    )

    results: List[ColumnAggregate] = []
    for c in val_cols:
        qc = qident(c)
        dist_expr = f"approx_count_distinct({qc})" if use_approx_distinct else f"COUNT(DISTINCT {qc})"
        not_lead_zero = f"NOT regexp_matches({qc}, '^0[0-9]+$')"
        dec_expr = f"CASE WHEN {qc} IS NOT NULL AND {not_lead_zero} THEN TRY_CAST({qc} AS DECIMAL(38, 8)) END"

        s_stats = con.execute(
            f"SELECT COUNT(*) FILTER (WHERE {qc} IS NULL), {dist_expr}, "
            f"COUNT({dec_expr}), SUM({dec_expr}), AVG(CAST({dec_expr} AS DOUBLE)), "
            f"MIN({dec_expr}), MAX({dec_expr}) "
            f"FROM {qident(src_norm)}"
        ).fetchone()
        t_stats = con.execute(
            f"SELECT COUNT(*) FILTER (WHERE {qc} IS NULL), {dist_expr}, "
            f"COUNT({dec_expr}), SUM({dec_expr}), AVG(CAST({dec_expr} AS DOUBLE)), "
            f"MIN({dec_expr}), MAX({dec_expr}) "
            f"FROM {qident(tgt_norm)}"
        ).fetchone()

        is_num = (int(s_stats[2]) > 0 or int(t_stats[2]) > 0)
        s_sum_dec, t_sum_dec = s_stats[3], t_stats[3]

        def _fmt_dec(d: Any) -> Optional[str]:
            if d is None:
                return None
            s = format(d, "f")
            if "." in s:
                s = s.rstrip("0").rstrip(".")
            return s or "0"

        def _fmt_flt(f: Any) -> Optional[str]:
            if f is None:
                return None
            return f"{round(float(f), 6)}"

        sum_diff_str: Optional[str] = None
        if s_sum_dec is not None and t_sum_dec is not None:
            sum_diff_str = _fmt_dec(t_sum_dec - s_sum_dec)

        results.append(ColumnAggregate(
            column=c,
            is_numeric=is_num,
            distinct_is_approximate=use_approx_distinct,
            distinct_method=distinct_method,
            src_nulls=int(s_stats[0]),
            tgt_nulls=int(t_stats[0]),
            src_distinct=int(s_stats[1]),
            tgt_distinct=int(t_stats[1]),
            src_sum=_fmt_dec(s_sum_dec) if is_num else None,
            tgt_sum=_fmt_dec(t_sum_dec) if is_num else None,
            sum_diff=sum_diff_str if is_num else None,
            src_avg=_fmt_flt(s_stats[4]) if is_num else None,
            tgt_avg=_fmt_flt(t_stats[4]) if is_num else None,
            src_min=_fmt_dec(s_stats[5]) if is_num else None,
            tgt_min=_fmt_dec(t_stats[5]) if is_num else None,
            src_max=_fmt_dec(s_stats[6]) if is_num else None,
            tgt_max=_fmt_dec(t_stats[6]) if is_num else None,
        ))
    return results


def materialize_needed_raw_rows(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    keys: Sequence[str],
    matched_sample_rows: int,
) -> Tuple[str, str]:
    """
    Scan raw input views ONCE to extract original raw strings ONLY for discrepancy rows and
    the bounded matched sample, avoiding repeated multi-pass CSV scans during diagnostics & exports.
    """
    sample_limit = max(int(matched_sample_rows), 25)
    s_order = ", ".join(f"sn.{qident(k)} NULLS LAST" for k in keys) + ", sn.__row_id"

    con.execute("DROP TABLE IF EXISTS __matched_sample_ids")
    con.execute(
        f"CREATE TEMP TABLE __matched_sample_ids AS "
        f"SELECT p.src_row_id, p.tgt_row_id "
        f"FROM aligned_pairs p "
        f"LEFT JOIN mismatch_pairs m ON p.src_row_id = m.src_row_id "
        f"JOIN {qident(src_norm)} sn ON p.src_row_id = sn.__row_id "
        f"WHERE m.src_row_id IS NULL "
        f"ORDER BY {s_order} LIMIT {sample_limit}"
    )

    con.execute("DROP TABLE IF EXISTS __needed_src_ids")
    con.execute(
        "CREATE TEMP TABLE __needed_src_ids AS "
        "SELECT DISTINCT row_id FROM ("
        "  SELECT src_row_id AS row_id FROM mismatch_pairs "
        "  UNION ALL SELECT src_row_id AS row_id FROM only_src "
        "  UNION ALL SELECT __row_id AS row_id FROM src_dups "
        "  UNION ALL SELECT __row_id AS row_id FROM invalid_keys_src "
        "  UNION ALL SELECT src_row_id AS row_id FROM __matched_sample_ids"
        ") u WHERE row_id IS NOT NULL"
    )

    con.execute("DROP TABLE IF EXISTS __needed_tgt_ids")
    con.execute(
        "CREATE TEMP TABLE __needed_tgt_ids AS "
        "SELECT DISTINCT row_id FROM ("
        "  SELECT tgt_row_id AS row_id FROM mismatch_pairs "
        "  UNION ALL SELECT tgt_row_id AS row_id FROM only_tgt "
        "  UNION ALL SELECT __row_id AS row_id FROM tgt_dups "
        "  UNION ALL SELECT __row_id AS row_id FROM invalid_keys_tgt "
        "  UNION ALL SELECT tgt_row_id AS row_id FROM __matched_sample_ids"
        ") u WHERE row_id IS NOT NULL"
    )

    con.execute("DROP TABLE IF EXISTS __discrepancy_src_raw")
    con.execute(
        f"CREATE TEMP TABLE __discrepancy_src_raw AS "
        f"SELECT r.* FROM {qident(src_raw_view)} r "
        f"SEMI JOIN __needed_src_ids n ON r.__row_id = n.row_id"
    )
    con.execute("DROP TABLE IF EXISTS __discrepancy_tgt_raw")
    con.execute(
        f"CREATE TEMP TABLE __discrepancy_tgt_raw AS "
        f"SELECT r.* FROM {qident(tgt_raw_view)} r "
        f"SEMI JOIN __needed_tgt_ids n ON r.__row_id = n.row_id"
    )

    con.execute("DROP TABLE IF EXISTS __needed_src_ids")
    con.execute("DROP TABLE IF EXISTS __needed_tgt_ids")
    con.execute("DROP TABLE IF EXISTS __matched_sample_ids")
    return "__discrepancy_src_raw", "__discrepancy_tgt_raw"


def build_discrepancies_union_sql(
    src_norm: str,
    tgt_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    cfg: Config,
    *,
    include_row_meta: bool = True,
    use_raw_values: bool = False,
    apply_pii_mask: bool = False,
) -> str:
    """
    Build UNION ALL SQL across discrepancy tables (`VALUE_MISMATCH`, `ONLY_IN_SRC`, `ONLY_IN_TGT`,
    `DUPLICATE_IN_SOURCE_A`, `DUPLICATE_IN_TARGET_B`, `INVALID_KEY_IN_SOURCE_A`, `INVALID_KEY_IN_TARGET_B`).
    """
    masked_set = resolve_pii_masked_columns(val_cols, cfg, keys) if apply_pii_mask else set()

    def _val_expr(alias: str, col: str) -> str:
        return pii_presentation_value_sql(alias, col, masked_set)

    s_tbl_val = src_raw_view if use_raw_values else src_norm
    t_tbl_val = tgt_raw_view if use_raw_values else tgt_norm

    # Display keys come from the original (un-normalized) values so users see e.g. 'INV-50002', not 'inv-50002'
    s_keys = ", ".join(f"{_val_expr('sv', k)} AS {qident(k)}" for k in keys)
    t_keys = ", ".join(f"{_val_expr('tv', k)} AS {qident(k)}" for k in keys)
    s_pk_concat = " || '|' || ".join(_val_expr("sv", k) for k in keys)
    t_pk_concat = " || '|' || ".join(_val_expr("tv", k) for k in keys)

    s_vals = ", ".join(f"{_val_expr('sv', c)} AS {qident('source_' + c)}" for c in val_cols)
    t_vals = ", ".join(f"{_val_expr('tv', c)} AS {qident('target_' + c)}" for c in val_cols)
    null_s = ", ".join(f"CAST(NULL AS VARCHAR) AS {qident('source_' + c)}" for c in val_cols)
    null_t = ", ".join(f"CAST(NULL AS VARCHAR) AS {qident('target_' + c)}" for c in val_cols)

    # Compute diff_cols native VARCHAR[] for VALUE_MISMATCH rows
    if val_cols:
        diff_case_items = []
        for c in val_cols:
            pred, _ = build_col_diff_predicate(c, cfg, s_alias="sn", t_alias="tn")
            diff_case_items.append(f"CASE WHEN {pred} THEN {qlit(c)} ELSE NULL END")
        diff_cols_mismatch_expr = (
            f"list_filter([{', '.join(diff_case_items)}], lambda x: x IS NOT NULL)"
        )
        val_cols_list_all = "[" + ", ".join(qlit(c) for c in val_cols) + "]"
    else:
        diff_cols_mismatch_expr = "CAST([] AS VARCHAR[])"
        val_cols_list_all = "CAST([] AS VARCHAR[])"

    empty_list_sql = "CAST([] AS VARCHAR[])"

    def _proj(
        status_lit: str,
        src_rid: str,
        tgt_rid: str,
        pk_expr: str,
        keys_sql: str,
        diff_cols_sql: str,
        left_vals: str,
        right_vals: str,
    ) -> str:
        cols: List[str] = []
        if include_row_meta:
            cols.extend([
                f"{src_rid} AS __src_row_id",
                f"{tgt_rid} AS __tgt_row_id",
                f"{pk_expr} AS __pk_text",
            ])
        cols.append(keys_sql)
        cols.append(f"'{status_lit}' AS status")
        if include_row_meta:
            cols.append(f"{diff_cols_sql} AS __diff_cols")
        if val_cols:
            cols.append(left_vals)
            cols.append(right_vals)
        return ", ".join(cols)

    join_sv = f"JOIN {qident(s_tbl_val)} sv ON sn.__row_id = sv.__row_id" if use_raw_values else f"JOIN {qident(src_norm)} sv ON sn.__row_id = sv.__row_id"
    join_tv = f"JOIN {qident(t_tbl_val)} tv ON tn.__row_id = tv.__row_id" if use_raw_values else f"JOIN {qident(tgt_norm)} tv ON tn.__row_id = tv.__row_id"

    parts = [
        f"SELECT {_proj('VALUE_MISMATCH', 'p.src_row_id', 'p.tgt_row_id', s_pk_concat, s_keys, diff_cols_mismatch_expr, s_vals, t_vals)} "
        f"FROM mismatch_pairs p "
        f"JOIN {qident(src_norm)} sn ON p.src_row_id = sn.__row_id "
        f"JOIN {qident(tgt_norm)} tn ON p.tgt_row_id = tn.__row_id "
        f"{join_sv} {join_tv}",

        f"SELECT {_proj('ONLY_IN_SRC', 'o.src_row_id', 'CAST(NULL AS BIGINT)', s_pk_concat, s_keys, val_cols_list_all, s_vals, null_t)} "
        f"FROM only_src o JOIN {qident(src_norm)} sn ON o.src_row_id = sn.__row_id {join_sv}",

        f"SELECT {_proj('ONLY_IN_TGT', 'CAST(NULL AS BIGINT)', 'o.tgt_row_id', t_pk_concat, t_keys, val_cols_list_all, null_s, t_vals)} "
        f"FROM only_tgt o JOIN {qident(tgt_norm)} tn ON o.tgt_row_id = tn.__row_id {join_tv}",

        f"SELECT {_proj('DUPLICATE_IN_SOURCE_A', 'd.__row_id', 'CAST(NULL AS BIGINT)', s_pk_concat, s_keys, empty_list_sql, s_vals, null_t)} "
        f"FROM src_dups d JOIN {qident(src_norm)} sn ON d.__row_id = sn.__row_id {join_sv}",

        f"SELECT {_proj('DUPLICATE_IN_TARGET_B', 'CAST(NULL AS BIGINT)', 'd.__row_id', t_pk_concat, t_keys, empty_list_sql, null_s, t_vals)} "
        f"FROM tgt_dups d JOIN {qident(tgt_norm)} tn ON d.__row_id = tn.__row_id {join_tv}",

        f"SELECT {_proj('INVALID_KEY_IN_SOURCE_A', 'ik.__row_id', 'CAST(NULL AS BIGINT)', s_pk_concat, s_keys, empty_list_sql, s_vals, null_t)} "
        f"FROM invalid_keys_src ik JOIN {qident(src_norm)} sn ON ik.__row_id = sn.__row_id {join_sv}",

        f"SELECT {_proj('INVALID_KEY_IN_TARGET_B', 'CAST(NULL AS BIGINT)', 'ik.__row_id', t_pk_concat, t_keys, empty_list_sql, null_s, t_vals)} "
        f"FROM invalid_keys_tgt ik JOIN {qident(tgt_norm)} tn ON ik.__row_id = tn.__row_id {join_tv}",
    ]
    return " UNION ALL ".join(parts)


def persist_pair_diff_database(
    con: duckdb.DuckDBPyConnection,
    diff_db_path: str,
    src_norm: str,
    tgt_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    metadata: Dict[str, Any],
    cfg: Config,
) -> str:
    """
    Persist discrepancy heap table + matched_sample + metadata into `pair_diffs.duckdb` atomically.
    Stores ONLY discrepancy rows (never full source/target datasets) and creates NO primary-key index
    on the discrepancy heap table so writes remain out-of-core spill-friendly.
    """
    abs_target = os.path.abspath(diff_db_path)
    os.makedirs(os.path.dirname(abs_target), exist_ok=True)
    tmp_db = abs_target + ".tmp"
    for p in (tmp_db, tmp_db + ".wal"):
        if os.path.exists(p):
            os.remove(p)

    union_sql = build_discrepancies_union_sql(
        src_norm=src_norm,
        tgt_norm=tgt_norm,
        src_raw_view=src_raw_view,
        tgt_raw_view=tgt_raw_view,
        keys=keys,
        val_cols=val_cols,
        cfg=cfg,
        include_row_meta=True,
        use_raw_values=True,
        apply_pii_mask=cfg.pii_mask_enabled,
    )

    # Matched sample SQL
    masked_set = resolve_pii_masked_columns(val_cols, cfg, keys) if cfg.pii_mask_enabled else set()

    def _m_expr(alias: str, col: str) -> str:
        return pii_presentation_value_sql(alias, col, masked_set)

    s_keys = ", ".join(f"{_m_expr('sv', k)} AS {qident(k)}" for k in keys)
    s_pk_concat = " || '|' || ".join(_m_expr("sv", k) for k in keys)
    s_vals = ", ".join(f"{_m_expr('sv', c)} AS {qident('source_' + c)}" for c in val_cols)
    t_vals = ", ".join(f"{_m_expr('tv', c)} AS {qident('target_' + c)}" for c in val_cols)
    val_proj = f", {s_vals}, {t_vals}" if val_cols else ""
    sample_limit = max(int(cfg.matched_sample_rows), 25)

    matched_sql = (
        f"SELECT row_number() OVER (ORDER BY p.src_row_id) AS sample_id, "
        f"p.src_row_id AS __src_row_id, p.tgt_row_id AS __tgt_row_id, "
        f"{s_pk_concat} AS __pk_text, {s_keys}, 'MATCH' AS status{val_proj} "
        f"FROM aligned_pairs p "
        f"LEFT JOIN mismatch_pairs m ON p.src_row_id = m.src_row_id "
        f"JOIN {qident(src_norm)} sn ON p.src_row_id = sn.__row_id "
        f"JOIN {qident(src_raw_view)} sv ON p.src_row_id = sv.__row_id "
        f"JOIN {qident(tgt_raw_view)} tv ON p.tgt_row_id = tv.__row_id "
        f"WHERE m.src_row_id IS NULL "
        f"ORDER BY p.src_row_id LIMIT {sample_limit}"
    )

    con.execute(f"ATTACH {qlit(tmp_db)} AS pair_diff_store")
    try:
        con.execute(
            f"CREATE TABLE pair_diff_store.discrepancies AS "
            f"SELECT row_number() OVER () AS diff_id, u.* FROM ({union_sql}) u"
        )
        con.execute(f"CREATE TABLE pair_diff_store.matched_sample AS {matched_sql}")
        con.execute("CREATE TABLE pair_diff_store.pair_metadata (meta_json VARCHAR)")
        con.execute(
            "INSERT INTO pair_diff_store.pair_metadata VALUES (?)",
            [json.dumps(metadata, default=str)],
        )
    finally:
        con.execute("DETACH pair_diff_store")

    if os.path.exists(abs_target):
        os.remove(abs_target)
    if os.path.exists(abs_target + ".wal"):
        os.remove(abs_target + ".wal")
    os.replace(tmp_db, abs_target)
    return abs_target


def query_pair_diffs(
    diff_db_path: str,
    *,
    cursor: int = 0,
    limit: int = 100,
    status: Optional[str] = None,
    column: Optional[str] = None,
    pk_search: Optional[str] = None,
    failing_columns_only: bool = False,
    include_matched_sample: bool = False,
) -> Dict[str, Any]:
    """
    Execute parameterized, cursor-paginated server-side query against `pair_diffs.duckdb`.
    Never interpolates raw user inputs into SQL; validates column filter against stored schema allowlist.
    """
    if not os.path.isfile(diff_db_path):
        raise FileNotFoundError(f"Pair diff database not found: {diff_db_path}")
    if limit < 1 or limit > 1000:
        raise ConfigurationError(f"Diff query limit must be between 1 and 1000; got {limit}")
    if cursor < 0:
        raise ConfigurationError(f"Diff query cursor must be >= 0; got {cursor}")

    con = duckdb.connect(diff_db_path, read_only=True)
    try:
        con.execute("SET memory_limit = '512MB'")
        con.execute("SET threads = 2")
        meta_row = con.execute("SELECT meta_json FROM pair_metadata LIMIT 1").fetchone()
        meta = json.loads(meta_row[0]) if meta_row else {}
        keys: List[str] = meta.get("keys", [])
        val_cols: List[str] = meta.get("compared_columns", [])
        allowed_val_set = set(val_cols)

        if include_matched_sample or status == "MATCH":
            total = int(con.execute("SELECT COUNT(*) FROM matched_sample").fetchone()[0])
            key_sel = [qident(k) for k in keys]
            val_sel = [f"{qident('source_' + c)}, {qident('target_' + c)}" for c in val_cols]
            sel_cols = ["sample_id", "__src_row_id", "__tgt_row_id", "__pk_text", "status"] + key_sel + val_sel
            rows_raw = con.execute(
                f"SELECT {', '.join(sel_cols)} FROM matched_sample "
                f"WHERE sample_id > ? ORDER BY sample_id ASC LIMIT ?",
                [cursor, limit],
            ).fetchall()
            items = []
            for r in rows_raw:
                sid, s_rid, t_rid, pk_txt, st = int(r[0]), r[1], r[2], r[3], r[4]
                k_dict = {keys[i]: r[5 + i] for i in range(len(keys))}
                offset = 5 + len(keys)
                cells = {}
                for i, c in enumerate(val_cols):
                    cells[c] = {"source": r[offset + 2 * i], "target": r[offset + 2 * i + 1]}
                items.append({
                    "diff_id": sid,
                    "status": st,
                    "src_row_id": s_rid,
                    "tgt_row_id": t_rid,
                    "pk_text": pk_txt,
                    "keys": k_dict,
                    "diff_cols": [],
                    "values": cells,
                })
            next_c = items[-1]["diff_id"] if len(items) == limit else None
            return {
                "total": total,
                "limit": limit,
                "cursor": cursor,
                "next_cursor": next_c,
                "keys": keys,
                "columns": val_cols,
                "status_counts": meta.get("status_counts", {}),
                "column_mismatches": meta.get("column_mismatches", {}),
                "rows": items,
            }

        where_clauses: List[str] = []
        count_params: List[Any] = []

        if status:
            st_up = status.strip().upper()
            if st_up not in EXTENDED_STATUS_ORDER:
                raise ConfigurationError(f"Invalid status filter {status!r}. Allowed: {EXTENDED_STATUS_ORDER}")
            where_clauses.append("status = ?")
            count_params.append(st_up)

        if column:
            col_up = column.strip().upper()
            if col_up not in allowed_val_set:
                raise ConfigurationError(
                    f"Unknown column filter {column!r}; not in pair's compared schema."
                )
            where_clauses.append("list_contains(__diff_cols, ?)")
            count_params.append(col_up)

        if pk_search and pk_search.strip():
            where_clauses.append("__pk_text ILIKE ?")
            # Escape LIKE wildcards in literal search input
            esc = re.sub(r"([%_\\])", r"\\\1", pk_search.strip())
            count_params.append(f"%{esc}%")

        # Use precomputed total from metadata when unfiltered for instant O(1) count
        if not where_clauses and "total_discrepancies_stored" in meta:
            total = int(meta["total_discrepancies_stored"])
        else:
            where_count_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
            if pk_search and pk_search.strip():
                where_count_sql = where_count_sql.replace("ILIKE ?", "ILIKE ? ESCAPE '\\'")
            total = int(con.execute(f"SELECT COUNT(*) FROM discrepancies{where_count_sql}", count_params).fetchone()[0])

        page_clauses = ["diff_id > ?"] + list(where_clauses)
        page_params: List[Any] = [cursor] + list(count_params)
        where_page_sql = " WHERE " + " AND ".join(page_clauses)
        if pk_search and pk_search.strip():
            where_page_sql = where_page_sql.replace("ILIKE ?", "ILIKE ? ESCAPE '\\'")

        active_val_cols = list(val_cols)
        if column and failing_columns_only:
            active_val_cols = [column.strip().upper()]

        key_sel = [qident(k) for k in keys]
        val_sel: List[str] = []
        for c in active_val_cols:
            val_sel.append(qident("source_" + c))
            val_sel.append(qident("target_" + c))

        sel_cols = ["diff_id", "__src_row_id", "__tgt_row_id", "__pk_text", "status", "__diff_cols"] + key_sel + val_sel
        sql = f"SELECT {', '.join(sel_cols)} FROM discrepancies{where_page_sql} ORDER BY diff_id ASC LIMIT ?"
        rows_raw = con.execute(sql, page_params + [limit]).fetchall()

        items = []
        for r in rows_raw:
            did = int(r[0])
            s_rid, t_rid, pk_txt, st, diff_cols_raw = r[1], r[2], r[3], r[4], r[5]
            diff_cols_list = list(diff_cols_raw) if isinstance(diff_cols_raw, (list, tuple)) else (json.loads(diff_cols_raw) if diff_cols_raw else [])
            diff_set = set(diff_cols_list)
            k_dict = {keys[i]: r[6 + i] for i in range(len(keys))}
            offset = 6 + len(keys)
            cells = {}
            for i, c in enumerate(active_val_cols):
                if failing_columns_only and st == "VALUE_MISMATCH" and c not in diff_set:
                    continue
                cells[c] = {
                    "source": r[offset + 2 * i],
                    "target": r[offset + 2 * i + 1],
                }
            items.append({
                "diff_id": did,
                "status": st,
                "src_row_id": s_rid,
                "tgt_row_id": t_rid,
                "pk_text": pk_txt,
                "keys": k_dict,
                "diff_cols": diff_cols_list,
                "values": cells,
            })

        next_c = items[-1]["diff_id"] if len(items) == limit else None
        return {
            "total": total,
            "limit": limit,
            "cursor": cursor,
            "next_cursor": next_c,
            "keys": keys,
            "columns": active_val_cols,
            "status_counts": meta.get("status_counts", {}),
            "column_mismatches": meta.get("column_mismatches", {}),
            "rows": items,
        }
    finally:
        con.close()
