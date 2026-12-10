"""Vectorized SQL root-cause drift diagnostics across six evidence-based data pattern classes."""
from __future__ import annotations

from typing import Dict, List, Sequence

import duckdb

from .config import Config
from .models import DriftDiagnostic
from .normalize import build_col_diff_predicate, qident

MIN_DIAGNOSTIC_SAMPLE = 5
MIN_PATTERN_RATIO = 0.65


def classify_column_drift(
    con: duckdb.DuckDBPyConnection,
    mismatch_table: str,
    src_norm: str,
    tgt_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    col: str,
    mismatch_count: int,
    cfg: Config,
) -> List[DriftDiagnostic]:
    """
    Analyze value-mismatched aligned pairs for `col` using DuckDB SQL aggregations (zero external LLM/network).

    Supported pattern classes:
      1. CONSTANT_MULTIPLIER
      2. CONSTANT_OFFSET (numeric delta or date/timestamp shift)
      3. PRECISION_ROUNDING
      4. STRING_TRUNCATION
      5. NULL_DEFAULT_COERCION
      6. WHITESPACE_OR_CASE_DRIFT

    Returns ranked DriftDiagnostic objects (multiple allowed when patterns overlap).
    Small samples (< MIN_DIAGNOSTIC_SAMPLE) return INSUFFICIENT_EVIDENCE rather than overconfident claims.
    """
    if mismatch_count <= 0:
        return []

    qc = qident(col)
    diff_pred, _ = build_col_diff_predicate(col, cfg, s_alias="sn", t_alias="tn")

    # Build isolated temp projection of mismatching values for this column (norm + raw)
    con.execute("DROP TABLE IF EXISTS __col_drift_sample")
    con.execute(
        f"CREATE TEMP TABLE __col_drift_sample AS "
        f"SELECT "
        f"  sn.{qc} AS s_norm, "
        f"  tn.{qc} AS t_norm, "
        f"  CAST(sr.{qc} AS VARCHAR) AS s_raw, "
        f"  CAST(tr.{qc} AS VARCHAR) AS t_raw "
        f"FROM {qident(mismatch_table)} p "
        f"JOIN {qident(src_norm)} sn ON p.src_row_id = sn.__row_id "
        f"JOIN {qident(tgt_norm)} tn ON p.tgt_row_id = tn.__row_id "
        f"LEFT JOIN {qident(src_raw_view)} sr ON p.src_row_id = sr.__row_id "
        f"LEFT JOIN {qident(tgt_raw_view)} tr ON p.tgt_row_id = tr.__row_id "
        f"WHERE {diff_pred} "
        f"LIMIT 250000"
    )

    try:
        sample_n = int(con.execute("SELECT COUNT(*) FROM __col_drift_sample").fetchone()[0])
        if sample_n == 0:
            return []

        ex_pair = con.execute(
            "SELECT COALESCE(s_raw, s_norm, 'NULL'), COALESCE(t_raw, t_norm, 'NULL') FROM __col_drift_sample LIMIT 1"
        ).fetchone()
        ex_s_default = str(ex_pair[0]) if ex_pair else ""
        ex_t_default = str(ex_pair[1]) if ex_pair else ""

        if sample_n < MIN_DIAGNOSTIC_SAMPLE:
            return [
                DriftDiagnostic(
                    column=col,
                    classifier_id="INSUFFICIENT_EVIDENCE",
                    confidence_pct=round(20.0 + 5.0 * sample_n, 1),
                    sample_count=sample_n,
                    matched_pattern_count=sample_n,
                    denominator=sample_n,
                    evidence_summary=(
                        f"Only {sample_n} mismatching row(s) observed (minimum {MIN_DIAGNOSTIC_SAMPLE} required "
                        f"for statistical pattern classification)."
                    ),
                    example_source=ex_s_default,
                    example_target=ex_t_default,
                    example_transform=f"{ex_s_default} -> {ex_t_default}",
                    explanation=(
                        "Advisory note: sample size is below the minimum evidence threshold to assert a systematic "
                        "transformation pattern without risking a false positive."
                    ),
                )
            ]

        candidates: List[DriftDiagnostic] = []

        # ------------------------------------------------------------------
        # 5. NULL_DEFAULT_COERCION
        # ------------------------------------------------------------------
        null_to_val = con.execute(
            "SELECT COALESCE(t_norm, ''), COUNT(*) AS cnt, "
            "ANY_VALUE(COALESCE(s_raw, 'NULL')), ANY_VALUE(COALESCE(t_raw, t_norm, '')) "
            "FROM __col_drift_sample "
            "WHERE (s_norm IS NULL OR trim(COALESCE(s_raw, '')) = '') AND t_norm IS NOT NULL "
            "GROUP BY 1 ORDER BY cnt DESC LIMIT 1"
        ).fetchone()
        val_to_null = con.execute(
            "SELECT COALESCE(s_norm, ''), COUNT(*) AS cnt, "
            "ANY_VALUE(COALESCE(s_raw, s_norm, '')), ANY_VALUE(COALESCE(t_raw, 'NULL')) "
            "FROM __col_drift_sample "
            "WHERE s_norm IS NOT NULL AND (t_norm IS NULL OR trim(COALESCE(t_raw, '')) = '') "
            "GROUP BY 1 ORDER BY cnt DESC LIMIT 1"
        ).fetchone()
        # Also check raw empty/null token becoming non-empty default even when empty string wasn't NULL
        if null_to_val and int(null_to_val[1]) / sample_n >= MIN_PATTERN_RATIO:
            default_lit, hit_cnt, ex_s, ex_t = str(null_to_val[0]), int(null_to_val[1]), str(null_to_val[2]), str(null_to_val[3])
            ratio = hit_cnt / sample_n
            conf = round(min(99.0, ratio * 100.0 * (0.92 if sample_n < 15 else 0.99)), 1)
            candidates.append(DriftDiagnostic(
                column=col,
                classifier_id="NULL_DEFAULT_COERCION",
                confidence_pct=conf,
                sample_count=sample_n,
                matched_pattern_count=hit_cnt,
                denominator=sample_n,
                evidence_summary=f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches map NULL/empty Source values to default {default_lit!r}.",
                example_source=ex_s,
                example_target=ex_t,
                example_transform=f"NULL -> {default_lit!r}",
                explanation=(
                    f"Data pattern consistent with NULL-to-default coercion: missing Source values consistently "
                    f"appear as {default_lit!r} in Target (identifies data pattern, not the upstream ETL cause)."
                ),
            ))
        elif val_to_null and int(val_to_null[1]) / sample_n >= MIN_PATTERN_RATIO:
            src_lit, hit_cnt, ex_s, ex_t = str(val_to_null[0]), int(val_to_null[1]), str(val_to_null[2]), str(val_to_null[3])
            ratio = hit_cnt / sample_n
            conf = round(min(99.0, ratio * 100.0 * (0.92 if sample_n < 15 else 0.99)), 1)
            candidates.append(DriftDiagnostic(
                column=col,
                classifier_id="NULL_DEFAULT_COERCION",
                confidence_pct=conf,
                sample_count=sample_n,
                matched_pattern_count=hit_cnt,
                denominator=sample_n,
                evidence_summary=f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches map Source default {src_lit!r} to NULL/empty in Target.",
                example_source=ex_s,
                example_target=ex_t,
                example_transform=f"{src_lit!r} -> NULL",
                explanation=(
                    f"Data pattern consistent with default-to-NULL coercion: Source value {src_lit!r} consistently "
                    f"becomes NULL/empty in Target (identifies data pattern, not the upstream ETL cause)."
                ),
            ))

        # ------------------------------------------------------------------
        # 6. WHITESPACE_OR_CASE_DRIFT
        # ------------------------------------------------------------------
        ws_case_row = con.execute(
            "SELECT "
            "  COUNT(*) FILTER (WHERE "
            "    s_raw IS NOT NULL AND t_raw IS NOT NULL AND "
            "    lower(regexp_replace(trim(s_raw), '\\s+', ' ', 'g')) = "
            "    lower(regexp_replace(trim(t_raw), '\\s+', ' ', 'g'))"
            "  ) AS hit_cnt, "
            "  ANY_VALUE(s_raw) FILTER (WHERE "
            "    s_raw IS NOT NULL AND t_raw IS NOT NULL AND "
            "    lower(regexp_replace(trim(s_raw), '\\s+', ' ', 'g')) = "
            "    lower(regexp_replace(trim(t_raw), '\\s+', ' ', 'g'))"
            "  ), "
            "  ANY_VALUE(t_raw) FILTER (WHERE "
            "    s_raw IS NOT NULL AND t_raw IS NOT NULL AND "
            "    lower(regexp_replace(trim(s_raw), '\\s+', ' ', 'g')) = "
            "    lower(regexp_replace(trim(t_raw), '\\s+', ' ', 'g'))"
            "  ) "
            "FROM __col_drift_sample"
        ).fetchone()
        if ws_case_row and int(ws_case_row[0]) / sample_n >= MIN_PATTERN_RATIO:
            hit_cnt = int(ws_case_row[0])
            ex_s, ex_t = str(ws_case_row[1]), str(ws_case_row[2])
            ratio = hit_cnt / sample_n
            conf = round(min(99.0, ratio * 100.0), 1)
            candidates.append(DriftDiagnostic(
                column=col,
                classifier_id="WHITESPACE_OR_CASE_DRIFT",
                confidence_pct=conf,
                sample_count=sample_n,
                matched_pattern_count=hit_cnt,
                denominator=sample_n,
                evidence_summary=(
                    f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches become identical after "
                    f"trimming/collapsing whitespace and case-folding."
                ),
                example_source=ex_s,
                example_target=ex_t,
                example_transform=f"{ex_s!r} -> {ex_t!r}",
                explanation=(
                    "Data pattern consistent with casing or whitespace formatting drift (leading/trailing spaces, "
                    "repeated internal spaces, or letter case differences)."
                ),
            ))

        # ------------------------------------------------------------------
        # 4. STRING_TRUNCATION
        # ------------------------------------------------------------------
        trunc_expr_s = "s_norm" if cfg.case_sensitive else "lower(COALESCE(s_raw, s_norm))"
        trunc_expr_t = "t_norm" if cfg.case_sensitive else "lower(COALESCE(t_raw, t_norm))"
        if not cfg.no_trim:
            trunc_expr_s = f"trim({trunc_expr_s})"
            trunc_expr_t = f"trim({trunc_expr_t})"

        trunc_row = con.execute(
            f"SELECT length({trunc_expr_t}) AS tgt_len, COUNT(*) AS cnt, "
            f"ANY_VALUE(COALESCE(s_raw, s_norm)), ANY_VALUE(COALESCE(t_raw, t_norm)) "
            f"FROM __col_drift_sample "
            f"WHERE {trunc_expr_s} IS NOT NULL AND {trunc_expr_t} IS NOT NULL "
            f"  AND TRY_CAST(s_norm AS DOUBLE) IS NULL "
            f"  AND length({trunc_expr_t}) > 0 "
            f"  AND length({trunc_expr_t}) < length({trunc_expr_s}) "
            f"  AND left({trunc_expr_s}, length({trunc_expr_t})) = {trunc_expr_t} "
            f"GROUP BY 1 ORDER BY cnt DESC LIMIT 1"
        ).fetchone()
        if trunc_row and int(trunc_row[1]) / sample_n >= MIN_PATTERN_RATIO:
            tgt_width, hit_cnt = int(trunc_row[0]), int(trunc_row[1])
            ex_s, ex_t = str(trunc_row[2]), str(trunc_row[3])
            ratio = hit_cnt / sample_n
            conf = round(min(99.0, ratio * 100.0), 1)
            candidates.append(DriftDiagnostic(
                column=col,
                classifier_id="STRING_TRUNCATION",
                confidence_pct=conf,
                sample_count=sample_n,
                matched_pattern_count=hit_cnt,
                denominator=sample_n,
                evidence_summary=(
                    f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches are exact prefixes truncated "
                    f"at Target character width {tgt_width}."
                ),
                example_source=ex_s,
                example_target=ex_t,
                example_transform=f"LEFT(source, {tgt_width}) -> {ex_t!r}",
                explanation=(
                    f"Data pattern consistent with fixed-width string truncation at {tgt_width} characters in Target "
                    f"(e.g., narrow VARCHAR({tgt_width}) target column definition)."
                ),
            ))

        # ------------------------------------------------------------------
        # Numeric patterns: CONSTANT_MULTIPLIER, CONSTANT_OFFSET, PRECISION_ROUNDING
        # ------------------------------------------------------------------
        num_cnt = int(con.execute(
            "SELECT COUNT(*) FROM __col_drift_sample "
            "WHERE TRY_CAST(s_norm AS DECIMAL(38,18)) IS NOT NULL "
            "  AND TRY_CAST(t_norm AS DECIMAL(38,18)) IS NOT NULL"
        ).fetchone()[0])

        if num_cnt >= MIN_DIAGNOSTIC_SAMPLE and (num_cnt / sample_n) >= 0.60:
            # 3. PRECISION_ROUNDING (check scales 0..6)
            best_scale_row = None
            for scale in range(0, 7):
                r_row = con.execute(
                    f"SELECT COUNT(*), ANY_VALUE(s_norm), ANY_VALUE(t_norm) "
                    f"FROM __col_drift_sample "
                    f"WHERE TRY_CAST(s_norm AS DECIMAL(38,18)) IS NOT NULL "
                    f"  AND TRY_CAST(t_norm AS DECIMAL(38,18)) IS NOT NULL "
                    f"  AND ROUND(TRY_CAST(s_norm AS DECIMAL(38,18)), {scale}) = TRY_CAST(t_norm AS DECIMAL(38,18)) "
                    f"  AND TRY_CAST(s_norm AS DECIMAL(38,18)) <> TRY_CAST(t_norm AS DECIMAL(38,18))"
                ).fetchone()
                if r_row and int(r_row[0]) / sample_n >= MIN_PATTERN_RATIO:
                    # Ensure target values actually stop at <= `scale` decimal digits (avoid scale=6 matching scale=2)
                    max_tgt_scale = con.execute(
                        "SELECT MAX(CASE WHEN strpos(t_norm, '.') > 0 "
                        "THEN length(split_part(t_norm, '.', 2)) ELSE 0 END) "
                        "FROM __col_drift_sample WHERE TRY_CAST(t_norm AS DECIMAL(38,18)) IS NOT NULL"
                    ).fetchone()[0]
                    if max_tgt_scale is not None and int(max_tgt_scale) == scale:
                        best_scale_row = (scale, int(r_row[0]), str(r_row[1]), str(r_row[2]))
                        break

            if best_scale_row:
                scale, hit_cnt, ex_s, ex_t = best_scale_row
                ratio = hit_cnt / sample_n
                conf = round(min(98.5, ratio * 100.0), 1)
                candidates.append(DriftDiagnostic(
                    column=col,
                    classifier_id="PRECISION_ROUNDING",
                    confidence_pct=conf,
                    sample_count=sample_n,
                    matched_pattern_count=hit_cnt,
                    denominator=sample_n,
                    evidence_summary=(
                        f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches equal ROUND(Source, {scale})."
                    ),
                    example_source=ex_s,
                    example_target=ex_t,
                    example_transform=f"ROUND({ex_s}, {scale}) = {ex_t}",
                    explanation=(
                        f"Data pattern consistent with decimal scale rounding to {scale} decimal place(s) in Target."
                    ),
                ))

            # 2a. Numeric CONSTANT_OFFSET
            off_row = con.execute(
                "WITH diffs AS ("
                "  SELECT "
                "    s_norm, t_norm, "
                "    ROUND(TRY_CAST(t_norm AS DOUBLE) - TRY_CAST(s_norm AS DOUBLE), 6) AS delta_bucket, "
                "    TRY_CAST(t_norm AS DOUBLE) - TRY_CAST(s_norm AS DOUBLE) AS exact_delta "
                "  FROM __col_drift_sample "
                "  WHERE TRY_CAST(s_norm AS DECIMAL(38,18)) IS NOT NULL "
                "    AND TRY_CAST(t_norm AS DECIMAL(38,18)) IS NOT NULL"
                "), modal AS ("
                "  SELECT delta_bucket, COUNT(*) AS bucket_cnt "
                "  FROM diffs WHERE delta_bucket <> 0 GROUP BY 1 ORDER BY bucket_cnt DESC LIMIT 1"
                ") "
                "SELECT m.delta_bucket, "
                "       COUNT(*) FILTER (WHERE ABS(d.exact_delta - m.delta_bucket) <= GREATEST(1e-5, ABS(m.delta_bucket) * 1e-5)), "
                "       ANY_VALUE(d.s_norm), ANY_VALUE(d.t_norm) "
                "FROM diffs d CROSS JOIN modal m "
                "GROUP BY m.delta_bucket"
            ).fetchone()
            if off_row and int(off_row[1]) / sample_n >= MIN_PATTERN_RATIO:
                delta_val = float(off_row[0])
                hit_cnt = int(off_row[1])
                ex_s, ex_t = str(off_row[2]), str(off_row[3])
                ratio = hit_cnt / sample_n
                # Verify source values vary (so 5 identical values changing from 10->12 isn't mislabeled multiplier AND offset with equal confidence unless truly constant)
                distinct_s = int(con.execute("SELECT COUNT(DISTINCT s_norm) FROM __col_drift_sample").fetchone()[0])
                conf_adj = 0.98 if distinct_s >= 3 else 0.82
                conf = round(min(99.0, ratio * 100.0 * conf_adj), 1)
                sign_str = f"+{delta_val:g}" if delta_val >= 0 else f"{delta_val:g}"
                candidates.append(DriftDiagnostic(
                    column=col,
                    classifier_id="CONSTANT_OFFSET",
                    confidence_pct=conf,
                    sample_count=sample_n,
                    matched_pattern_count=hit_cnt,
                    denominator=sample_n,
                    evidence_summary=(
                        f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches exhibit a constant numeric offset "
                        f"Target - Source = {sign_str}."
                    ),
                    example_source=ex_s,
                    example_target=ex_t,
                    example_transform=f"{ex_s} {sign_str} = {ex_t}",
                    explanation=(
                        f"Data pattern consistent with a fixed additive numeric offset of {sign_str} across mismatched records."
                    ),
                ))

            # 1. CONSTANT_MULTIPLIER
            mult_row = con.execute(
                "WITH ratios AS ("
                "  SELECT "
                "    s_norm, t_norm, "
                "    ROUND(TRY_CAST(t_norm AS DOUBLE) / TRY_CAST(s_norm AS DOUBLE), 6) AS ratio_bucket, "
                "    TRY_CAST(t_norm AS DOUBLE) / TRY_CAST(s_norm AS DOUBLE) AS exact_ratio "
                "  FROM __col_drift_sample "
                "  WHERE TRY_CAST(s_norm AS DOUBLE) IS NOT NULL "
                "    AND TRY_CAST(t_norm AS DOUBLE) IS NOT NULL "
                "    AND TRY_CAST(s_norm AS DOUBLE) <> 0"
                "), modal AS ("
                "  SELECT ratio_bucket, COUNT(*) AS bucket_cnt "
                "  FROM ratios WHERE ABS(ratio_bucket - 1.0) > 1e-7 GROUP BY 1 ORDER BY bucket_cnt DESC LIMIT 1"
                ") "
                "SELECT m.ratio_bucket, "
                "       COUNT(*) FILTER (WHERE ABS(r.exact_ratio - m.ratio_bucket) <= GREATEST(1e-4, ABS(m.ratio_bucket) * 1e-4)), "
                "       ANY_VALUE(r.s_norm), ANY_VALUE(r.t_norm) "
                "FROM ratios r CROSS JOIN modal m "
                "GROUP BY m.ratio_bucket"
            ).fetchone()
            if mult_row and int(mult_row[1]) / sample_n >= MIN_PATTERN_RATIO:
                factor = float(mult_row[0])
                hit_cnt = int(mult_row[1])
                ex_s, ex_t = str(mult_row[2]), str(mult_row[3])
                ratio = hit_cnt / sample_n
                distinct_s = int(con.execute("SELECT COUNT(DISTINCT s_norm) FROM __col_drift_sample").fetchone()[0])
                conf_adj = 0.99 if distinct_s >= 3 else 0.80
                conf = round(min(99.0, ratio * 100.0 * conf_adj), 1)
                candidates.append(DriftDiagnostic(
                    column=col,
                    classifier_id="CONSTANT_MULTIPLIER",
                    confidence_pct=conf,
                    sample_count=sample_n,
                    matched_pattern_count=hit_cnt,
                    denominator=sample_n,
                    evidence_summary=(
                        f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches satisfy Target / Source ≈ {factor:.6g} (±0.01%)."
                    ),
                    example_source=ex_s,
                    example_target=ex_t,
                    example_transform=f"{ex_s} × {factor:.6g} ≈ {ex_t}",
                    explanation=(
                        f"Data pattern consistent with a constant scaling multiplier of ×{factor:.6g} "
                        f"(e.g., tax/FX/unit conversion factor applied to one side)."
                    ),
                ))

        # ------------------------------------------------------------------
        # 2b. Date / Timestamp CONSTANT_OFFSET (e.g. +1 day or fixed second/hour shift)
        # ------------------------------------------------------------------
        date_off_row = con.execute(
            "WITH d AS ("
            "  SELECT s_norm, t_norm, "
            "         datediff('day', TRY_CAST(s_norm AS DATE), TRY_CAST(t_norm AS DATE)) AS day_delta "
            "  FROM __col_drift_sample "
            "  WHERE TRY_CAST(s_norm AS DATE) IS NOT NULL AND TRY_CAST(t_norm AS DATE) IS NOT NULL "
            "    AND regexp_matches(s_norm, '^[0-9]{4}-[0-9]{2}-[0-9]{2}$') "
            "    AND regexp_matches(t_norm, '^[0-9]{4}-[0-9]{2}-[0-9]{2}$')"
            ") "
            "SELECT day_delta, COUNT(*) AS cnt, ANY_VALUE(s_norm), ANY_VALUE(t_norm) "
            "FROM d WHERE day_delta <> 0 GROUP BY 1 ORDER BY cnt DESC LIMIT 1"
        ).fetchone()
        if date_off_row and int(date_off_row[1]) / sample_n >= MIN_PATTERN_RATIO:
            day_delta, hit_cnt = int(date_off_row[0]), int(date_off_row[1])
            ex_s, ex_t = str(date_off_row[2]), str(date_off_row[3])
            ratio = hit_cnt / sample_n
            conf = round(min(99.0, ratio * 100.0), 1)
            sign_d = f"+{day_delta}" if day_delta >= 0 else f"{day_delta}"
            candidates.append(DriftDiagnostic(
                column=col,
                classifier_id="CONSTANT_OFFSET",
                confidence_pct=conf,
                sample_count=sample_n,
                matched_pattern_count=hit_cnt,
                denominator=sample_n,
                evidence_summary=(
                    f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches show a constant date shift of "
                    f"{sign_d} day(s) (Target - Source)."
                ),
                example_source=ex_s,
                example_target=ex_t,
                example_transform=f"{ex_s} ({sign_d}d) -> {ex_t}",
                explanation=(
                    f"Data pattern consistent with a uniform {sign_d}-day date shift (such as UTC/local date-boundary "
                    f"rollover or off-by-one extract window)."
                ),
            ))
        else:
            # Check timestamp epoch offset (e.g. +5.5h / -4h timezone offset)
            ts_off_row = con.execute(
                "WITH ts AS ("
                "  SELECT COALESCE(s_raw, s_norm) AS sr, COALESCE(t_raw, t_norm) AS tr, "
                "         epoch(TRY_CAST(COALESCE(t_raw, t_norm) AS TIMESTAMP)) - "
                "         epoch(TRY_CAST(COALESCE(s_raw, s_norm) AS TIMESTAMP)) AS sec_delta "
                "  FROM __col_drift_sample "
                "  WHERE (strpos(COALESCE(s_raw, s_norm), ':') > 0 OR strpos(COALESCE(t_raw, t_norm), ':') > 0) "
                "    AND TRY_CAST(COALESCE(s_raw, s_norm) AS TIMESTAMP) IS NOT NULL "
                "    AND TRY_CAST(COALESCE(t_raw, t_norm) AS TIMESTAMP) IS NOT NULL"
                ") "
                "SELECT CAST(ROUND(sec_delta) AS BIGINT) AS sec_d, COUNT(*) AS cnt, ANY_VALUE(sr), ANY_VALUE(tr) "
                "FROM ts WHERE ROUND(sec_delta) <> 0 GROUP BY 1 ORDER BY cnt DESC LIMIT 1"
            ).fetchone()
            if ts_off_row and int(ts_off_row[1]) / sample_n >= MIN_PATTERN_RATIO:
                sec_d, hit_cnt = int(ts_off_row[0]), int(ts_off_row[1])
                ex_s, ex_t = str(ts_off_row[2]), str(ts_off_row[3])
                ratio = hit_cnt / sample_n
                conf = round(min(99.0, ratio * 100.0), 1)
                hrs = sec_d / 3600.0
                sign_s = f"+{hrs:g}h ({sec_d:+d}s)" if sec_d >= 0 else f"{hrs:g}h ({sec_d:+d}s)"
                candidates.append(DriftDiagnostic(
                    column=col,
                    classifier_id="CONSTANT_OFFSET",
                    confidence_pct=conf,
                    sample_count=sample_n,
                    matched_pattern_count=hit_cnt,
                    denominator=sample_n,
                    evidence_summary=(
                        f"{hit_cnt:,}/{sample_n:,} ({ratio * 100:.1f}%) mismatches show a constant timestamp offset of {sign_s}."
                    ),
                    example_source=ex_s,
                    example_target=ex_t,
                    example_transform=f"{ex_s} ({sign_s}) -> {ex_t}",
                    explanation=(
                        f"Data pattern consistent with a constant timestamp shift of {sign_s} (e.g., timezone conversion "
                        f"without offset normalization)."
                    ),
                ))

        candidates.sort(key=lambda d: (d.confidence_pct, d.matched_pattern_count), reverse=True)
        return candidates
    finally:
        con.execute("DROP TABLE IF EXISTS __col_drift_sample")


def run_drift_diagnostics(
    con: duckdb.DuckDBPyConnection,
    mismatch_table: str,
    src_norm: str,
    tgt_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    col_counts: Dict[str, int],
    cfg: Config,
) -> List[DriftDiagnostic]:
    """Run drift classification across all mismatched value columns in descending mismatch-count order."""
    all_diags: List[DriftDiagnostic] = []
    for col, cnt in sorted(col_counts.items(), key=lambda kv: kv[1], reverse=True):
        if cnt <= 0:
            continue
        diags = classify_column_drift(
            con=con,
            mismatch_table=mismatch_table,
            src_norm=src_norm,
            tgt_norm=tgt_norm,
            src_raw_view=src_raw_view,
            tgt_raw_view=tgt_raw_view,
            col=col,
            mismatch_count=cnt,
            cfg=cfg,
        )
        all_diags.extend(diags)
    return all_diags
