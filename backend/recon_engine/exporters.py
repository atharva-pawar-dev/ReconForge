"""Excel (5-tab & Master 3-tab), JSON, Parquet/CSV.GZ full diff, and self-contained HTML audit certificate exporters."""
from __future__ import annotations

import html
import json
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

import duckdb
import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import Config
from .models import (
    ENGINE_VERSION,
    EXTENDED_STATUS_ORDER,
    STATUS_ORDER,
    SUMMARY_SCHEMA_VERSION,
    ColumnAggregate,
    DriftDiagnostic,
    IngestionSummary,
    PairRunResult,
)
from .normalize import cells_equal_python, qident, qlit
from .reconcile import (
    build_discrepancies_union_sql,
    mask_pii_value_py,
    pii_presentation_value_sql,
    resolve_pii_masked_columns,
)

_FONT_HEADER = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_FONT_BOLD = Font(name="Calibri", size=11, bold=True)
_FONT_ITALIC = Font(name="Calibri", size=11, italic=True)
_FONT_TITLE = Font(name="Calibri", size=14, bold=True, color="1E3A5F")
_FONT_LINK = Font(name="Calibri", size=11, underline="single", color="0563C1")
_FILL_HEADER = PatternFill(start_color="1E3A5F", end_color="1E3A5F", fill_type="solid")
_FILL_UID = PatternFill(start_color="D97706", end_color="D97706", fill_type="solid")
_FILL_GREEN = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
_FILL_RED = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
_FILL_YELLOW = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
_FILL_NEUTRAL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
_FILL_SLATE = PatternFill(start_color="CBD5E1", end_color="CBD5E1", fill_type="solid")
_SIDE = Side(style="thin", color="CBD5E1")
_BORDER = Border(left=_SIDE, right=_SIDE, top=_SIDE, bottom=_SIDE)
_CENTER = Alignment(horizontal="center", vertical="center")
_LEFT = Alignment(horizontal="left", vertical="center")

_FORMULA_DANGER_CHARS = ("=", "+", "@")


def sanitize_excel_string(val: str) -> str:
    """
    Strip illegal XML control characters and neutralize spreadsheet formula injection
    (`=`, `+`, `@`, leading tab/CR before operator, or `-` when not a valid finite numeric literal).
    """
    s = str(val)
    if ILLEGAL_CHARACTERS_RE.search(s):
        s = ILLEGAL_CHARACTERS_RE.sub("", s)
    s = s[:32767]
    if not s:
        return s

    stripped = s.lstrip(" \t\r\n")
    leading_ctrl = s[0] in ("\t", "\r", "\n")
    is_dangerous = False

    if stripped.startswith(_FORMULA_DANGER_CHARS):
        if stripped.startswith("+"):
            # Allow pure signed numeric string only if valid finite Decimal, else neutralize
            try:
                d = Decimal(stripped)
                if not d.is_finite():
                    is_dangerous = True
                else:
                    # Even '+123' can be treated as formula in some spreadsheet apps; neutralize '+' prefix
                    is_dangerous = True
            except InvalidOperation:
                is_dangerous = True
        else:
            is_dangerous = True
    elif stripped.startswith("-"):
        try:
            d = Decimal(stripped)
            if not d.is_finite():
                is_dangerous = True
        except InvalidOperation:
            is_dangerous = True

    if is_dangerous or (leading_ctrl and stripped[:1] in ("=", "+", "-", "@")):
        return "'" + s
    return s


def _put(ws, row: int, col: int, value: Any):
    if isinstance(value, str):
        safe_v = sanitize_excel_string(value)
        cell = ws.cell(row=row, column=col, value=safe_v)
        cell.data_type = "s"
    else:
        cell = ws.cell(row=row, column=col, value=value)
        if cell.data_type == "f":
            cell.data_type = "s"
    return cell


def _autofit_columns(ws, min_w: int = 12, max_w: int = 50, skip_cols: Optional[Set[int]] = None) -> None:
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


def plan_sample(counts: Dict[str, int], n_match: int, cfg: Config, out_dir: str) -> Dict[str, int]:
    all_statuses = [s for s in EXTENDED_STATUS_ORDER if counts.get(s, 0) > 0]
    total = sum(counts.get(s, 0) for s in EXTENDED_STATUS_ORDER)
    take: Dict[str, int] = {}

    if total == 0:
        print(f"\n✅ Files are identical! Generating report in: {out_dir}", flush=True)
        take["MATCH"] = min(cfg.matched_sample_rows, n_match)
    elif total < 10:
        print(f"\n⚠️ Discrepancies ({total}) < 10. Including up to 10 matched reference records...", flush=True)
        take = {s: counts.get(s, 0) for s in EXTENDED_STATUS_ORDER}
        take["MATCH"] = min(10, n_match)
    else:
        print(f"\n⚠️ Discrepancies found ({total:,})! Creating report in: {out_dir}", flush=True)
        if cfg.max_sample_rows == 0:
            return {}
        if total > cfg.max_sample_rows and all_statuses:
            per_status = max(1, min(10, cfg.max_sample_rows // len(all_statuses)))
            take = {s: min(counts[s], per_status) for s in all_statuses}
            slots = cfg.max_sample_rows - sum(take.values())
            for s in all_statuses:
                if slots <= 0:
                    break
                extra = min(counts[s] - take[s], slots)
                take[s] += extra
                slots -= extra
        else:
            take = {s: counts.get(s, 0) for s in EXTENDED_STATUS_ORDER}
    return take


def collect_excel_sample(
    con: duckdb.DuckDBPyConnection,
    src_norm: str,
    tgt_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    take: Dict[str, int],
    cfg: Config,
) -> Tuple[List[List[str]], List[List[Optional[str]]]]:
    """
    Collect deterministic sample rows for Excel & HTML audit certificate.
    Returns (display_rows, norm_comparison_rows) so display uses original raw strings (or PII-masked)
    while cell equality highlighting checks canonical normalized values accurately!
    """
    masked_set = resolve_pii_masked_columns(val_cols, cfg, keys) if cfg.pii_mask_enabled else set()

    def _disp_expr(alias: str, col: str) -> str:
        return pii_presentation_value_sql(alias, col, masked_set)

    def _norm_expr(alias: str, col: str) -> str:
        return f"COALESCE({alias}.{qident(col)}, 'NULL')"

    s_keys = ", ".join(_disp_expr("sv", k) for k in keys)
    t_keys = ", ".join(_disp_expr("tv", k) for k in keys)

    s_disp = ", ".join(_disp_expr("sv", c) for c in val_cols)
    t_disp = ", ".join(_disp_expr("tv", c) for c in val_cols)
    s_nrm = ", ".join(_norm_expr("sn", c) for c in val_cols)
    t_nrm = ", ".join(_norm_expr("tn", c) for c in val_cols)
    null_vals = ", ".join("'NULL'" for _ in val_cols)

    s_order = ", ".join(f"sn.{qident(k)} NULLS LAST" for k in keys) + ", sn.__row_id"
    t_order = ", ".join(f"tn.{qident(k)} NULLS LAST" for k in keys) + ", tn.__row_id"

    def _build_sel(k_part: str, status_lit: str, ld: str, rd: str, ln: str, rn: str) -> str:
        if val_cols:
            return f"SELECT {k_part}, '{status_lit}', {ld}, '', {rd}, {ln}, {rn} "
        return f"SELECT {k_part}, '{status_lit}', '' "

    queries: Dict[str, str] = {
        "VALUE_MISMATCH": (
            _build_sel(s_keys, "VALUE_MISMATCH", s_disp, t_disp, s_nrm, t_nrm)
            + f"FROM mismatch_pairs p "
              f"JOIN {qident(src_norm)} sn ON p.src_row_id = sn.__row_id "
              f"JOIN {qident(tgt_norm)} tn ON p.tgt_row_id = tn.__row_id "
              f"JOIN {qident(src_raw_view)} sv ON p.src_row_id = sv.__row_id "
              f"JOIN {qident(tgt_raw_view)} tv ON p.tgt_row_id = tv.__row_id "
              f"ORDER BY {s_order}"
        ),
        "ONLY_IN_SRC": (
            _build_sel(s_keys, "ONLY_IN_SRC", s_disp, null_vals, s_nrm, null_vals)
            + f"FROM only_src o "
              f"JOIN {qident(src_norm)} sn ON o.src_row_id = sn.__row_id "
              f"JOIN {qident(src_raw_view)} sv ON o.src_row_id = sv.__row_id "
              f"ORDER BY {s_order}"
        ),
        "ONLY_IN_TGT": (
            _build_sel(t_keys, "ONLY_IN_TGT", null_vals, t_disp, null_vals, t_nrm)
            + f"FROM only_tgt o "
              f"JOIN {qident(tgt_norm)} tn ON o.tgt_row_id = tn.__row_id "
              f"JOIN {qident(tgt_raw_view)} tv ON o.tgt_row_id = tv.__row_id "
              f"ORDER BY {t_order}"
        ),
        "DUPLICATE_IN_SOURCE_A": (
            _build_sel(s_keys, "DUPLICATE_IN_SOURCE_A", s_disp, null_vals, s_nrm, null_vals)
            + f"FROM src_dups d "
              f"JOIN {qident(src_norm)} sn ON d.__row_id = sn.__row_id "
              f"JOIN {qident(src_raw_view)} sv ON d.__row_id = sv.__row_id "
              f"ORDER BY sn.__row_id"
        ),
        "DUPLICATE_IN_TARGET_B": (
            _build_sel(t_keys, "DUPLICATE_IN_TARGET_B", null_vals, t_disp, null_vals, t_nrm)
            + f"FROM tgt_dups d "
              f"JOIN {qident(tgt_norm)} tn ON d.__row_id = tn.__row_id "
              f"JOIN {qident(tgt_raw_view)} tv ON d.__row_id = tv.__row_id "
              f"ORDER BY tn.__row_id"
        ),
        "INVALID_KEY_IN_SOURCE_A": (
            _build_sel(s_keys, "INVALID_KEY_IN_SOURCE_A", s_disp, null_vals, s_nrm, null_vals)
            + f"FROM invalid_keys_src ik "
              f"JOIN {qident(src_norm)} sn ON ik.__row_id = sn.__row_id "
              f"JOIN {qident(src_raw_view)} sv ON ik.__row_id = sv.__row_id "
              f"ORDER BY sn.__row_id"
        ),
        "INVALID_KEY_IN_TARGET_B": (
            _build_sel(t_keys, "INVALID_KEY_IN_TARGET_B", null_vals, t_disp, null_vals, t_nrm)
            + f"FROM invalid_keys_tgt ik "
              f"JOIN {qident(tgt_norm)} tn ON ik.__row_id = tn.__row_id "
              f"JOIN {qident(tgt_raw_view)} tv ON ik.__row_id = tv.__row_id "
              f"ORDER BY tn.__row_id"
        ),
        "MATCH": (
            _build_sel(s_keys, "MATCH", s_disp, t_disp, s_nrm, t_nrm)
            + f"FROM aligned_pairs p "
              f"LEFT JOIN mismatch_pairs m ON p.src_row_id = m.src_row_id "
              f"JOIN {qident(src_norm)} sn ON p.src_row_id = sn.__row_id "
              f"JOIN {qident(tgt_norm)} tn ON p.tgt_row_id = tn.__row_id "
              f"JOIN {qident(src_raw_view)} sv ON p.src_row_id = sv.__row_id "
              f"JOIN {qident(tgt_raw_view)} tv ON p.tgt_row_id = tv.__row_id "
              f"WHERE m.src_row_id IS NULL "
              f"ORDER BY {s_order}"
        ),
    }

    nk = len(keys)
    nv = len(val_cols)
    disp_width = (nk + 1 + nv + 1 + nv) if val_cols else (nk + 2)

    display_rows: List[List[str]] = []
    norm_rows: List[List[Optional[str]]] = []

    for status in list(EXTENDED_STATUS_ORDER) + ["MATCH"]:
        n = take.get(status, 0)
        if n <= 0:
            continue
        fetched = con.execute(f"{queries[status]} LIMIT {int(n)}").fetchall()
        for r in fetched:
            d_part = ["NULL" if v is None else str(v) for v in r[:disp_width]]
            display_rows.append(d_part)
            if val_cols:
                n_part = [None if v in (None, "NULL") else str(v) for v in r[disp_width:]]
                norm_rows.append(n_part)
            else:
                norm_rows.append([])

    return display_rows, norm_rows


def export_all_diffs(
    con: duckdb.DuckDBPyConnection,
    export_path: str,
    src_norm: str,
    tgt_norm: str,
    src_raw_view: str,
    tgt_raw_view: str,
    keys: Sequence[str],
    val_cols: Sequence[str],
    cfg: Config,
) -> str:
    """Export 100% of discrepancies to Parquet (ZSTD), CSV.GZ, CSV, or DuckDB."""
    abs_path = os.path.abspath(export_path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    sql = build_discrepancies_union_sql(
        src_norm=src_norm,
        tgt_norm=tgt_norm,
        src_raw_view=src_raw_view,
        tgt_raw_view=tgt_raw_view,
        keys=keys,
        val_cols=val_cols,
        cfg=cfg,
        include_row_meta=False,
        use_raw_values=True,
        apply_pii_mask=cfg.pii_mask_enabled,
    )
    low = abs_path.lower()
    if low.endswith((".parquet", ".pq")):
        con.execute(f"COPY ({sql}) TO {qlit(abs_path)} (FORMAT PARQUET, COMPRESSION ZSTD)")
    elif low.endswith(".csv.gz"):
        con.execute(f"COPY ({sql}) TO {qlit(abs_path)} (FORMAT CSV, HEADER TRUE, COMPRESSION GZIP)")
    elif low.endswith(".duckdb"):
        if os.path.exists(abs_path):
            os.remove(abs_path)
        con.execute(f"ATTACH {qlit(abs_path)} AS diff_out")
        try:
            con.execute(f"CREATE OR REPLACE TABLE diff_out.discrepancies AS {sql}")
        finally:
            con.execute("DETACH diff_out")
    else:
        con.execute(f"COPY ({sql}) TO {qlit(abs_path)} (FORMAT CSV, HEADER TRUE)")
    print(f" 📦 Exported full discrepancy dataset to: {abs_path}", flush=True)
    return abs_path


def write_excel_report(
    path: str,
    *,
    summary: List[List[Any]],
    keys: Sequence[str],
    val_cols: Sequence[str],
    rows: List[List[str]],
    norm_rows: Optional[List[List[Optional[str]]]] = None,
    profile: List[Tuple[Any, ...]],
    aggregates: Sequence[ColumnAggregate],
    only_src_cols: Sequence[str],
    only_tgt_cols: Sequence[str],
    src_header_map: Optional[Dict[str, str]] = None,
    tgt_header_map: Optional[Dict[str, str]] = None,
    cfg: Config,
) -> None:
    """
    Generate the per-pair 5-tab Excel workbook.
    ALWAYS creates all 5 sheets (`Summary`, `Reconciliation Report`, `Column Mismatch Profile`,
    `Numeric Aggregates`, `Schema Drift`), preserves original header names, uses neutral gray for orphans,
    and defends against formula injection.
    """
    s_map = src_header_map or {}
    t_map = tgt_header_map or {}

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
    ws_s.column_dimensions["A"].width = 40
    ws_s.column_dimensions["B"].width = 68

    # 2. Reconciliation Report
    ws = wb.create_sheet("Reconciliation Report")
    nk, nv = len(keys), len(val_cols)
    status_idx = nk + 1
    sep_idx = nk + 1 + nv + 1

    key_display = [s_map.get(k, t_map.get(k, k)) for k in keys]
    src_val_display = [f"source_{s_map.get(c, c)}" for c in val_cols]
    tgt_val_display = [f"target_{t_map.get(c, c)}" for c in val_cols]

    export_cols = key_display + ["status"] + src_val_display + [" "] + tgt_val_display
    for ci, name in enumerate(export_cols, 1):
        is_key_col = ci <= nk
        cell = _put(ws, 1, ci, name)
        cell.font, cell.alignment, cell.border = _FONT_HEADER, _CENTER, _BORDER
        cell.fill = _FILL_UID if is_key_col else _FILL_HEADER
    if sep_idx <= len(export_cols):
        ws.cell(row=1, column=sep_idx).fill = _FILL_SLATE

    for ri, row in enumerate(rows, 2):
        status_val = row[status_idx - 1]
        for ci, v in enumerate(row, 1):
            cell = _put(ws, ri, ci, v)
            cell.border = _BORDER
        ws.cell(row=ri, column=status_idx).font = _FONT_BOLD

        is_paired = status_val in ("VALUE_MISMATCH", "MATCH")
        n_pair_vals = norm_rows[ri - 2] if (norm_rows and (ri - 2) < len(norm_rows)) else None

        for k in range(nv):
            ca = ws.cell(row=ri, column=status_idx + 1 + k)
            cb = ws.cell(row=ri, column=sep_idx + 1 + k)
            if not is_paired:
                # Orphans, duplicates, and invalid-key rows always get neutral gray (never green NULL==NULL)
                ca.fill = cb.fill = _FILL_NEUTRAL
            else:
                if n_pair_vals and len(n_pair_vals) == 2 * nv:
                    va_cmp, vb_cmp = n_pair_vals[k], n_pair_vals[nv + k]
                else:
                    va_cmp, vb_cmp = ca.value, cb.value
                if cells_equal_python(va_cmp, vb_cmp, val_cols[k], cfg):
                    ca.fill = cb.fill = _FILL_GREEN
                else:
                    ca.fill = cb.fill = _FILL_RED
                    ca.font = cb.font = _FONT_BOLD
        if sep_idx <= len(export_cols):
            ws.cell(row=ri, column=sep_idx).fill = _FILL_SLATE

    if sep_idx <= len(export_cols):
        ws.column_dimensions[get_column_letter(sep_idx)].width = 4
    _autofit_columns(ws, min_w=12, max_w=48, skip_cols={sep_idx})
    ws.freeze_panes = ws.cell(row=2, column=nk + 1)
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(export_cols))}{len(rows) + 1}"

    # 3. Column Mismatch Profile (ALWAYS generated)
    wp = wb.create_sheet("Column Mismatch Profile")
    p_heads = [
        "Column", "Mismatching Rows", "% of Key-Matched Rows",
        "Primary Drift Pattern", "Pattern Confidence",
        "Example Key", "Example Source", "Example Target",
    ]
    for ci, h in enumerate(p_heads, 1):
        c = _put(wp, 1, ci, h)
        c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
    for ri, rec in enumerate(profile, 2):
        for ci, v in enumerate(rec, 1):
            _put(wp, ri, ci, v).border = _BORDER
    _autofit_columns(wp, min_w=16, max_w=52)
    wp.freeze_panes = "A2"
    if profile:
        wp.auto_filter.ref = f"A1:{get_column_letter(len(p_heads))}{len(profile) + 1}"

    # 4. Numeric Aggregates (ALWAYS generated)
    wa = wb.create_sheet("Numeric Aggregates")
    agg_heads = [
        "Column", "Src Nulls", "Tgt Nulls", "Src Distinct", "Tgt Distinct",
        "Src Sum", "Tgt Sum", "Sum Diff (Tgt-Src)",
        "Src Avg", "Tgt Avg", "Src Min", "Tgt Min", "Src Max", "Tgt Max",
    ]
    for ci, h in enumerate(agg_heads, 1):
        c = _put(wa, 1, ci, h)
        c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
    for ri, agg in enumerate(aggregates, 2):
        rec = agg.to_excel_row() if isinstance(agg, ColumnAggregate) else list(agg)
        rec[0] = s_map.get(str(rec[0]), t_map.get(str(rec[0]), str(rec[0])))
        for ci, v in enumerate(rec, 1):
            cell = _put(wa, ri, ci, v)
            cell.border = _BORDER
            if ci == 8 and isinstance(v, (int, float)) and v != 0:
                cell.fill = _FILL_RED
                cell.font = _FONT_BOLD
    _autofit_columns(wa, min_w=13, max_w=40)
    wa.freeze_panes = "B2"
    if aggregates:
        wa.auto_filter.ref = f"A1:N{len(aggregates) + 1}"

    # 5. Schema Drift (ALWAYS generated)
    wd = wb.create_sheet("Schema Drift")
    d_heads = ["Column Name", "Present In", "Status"]
    for ci, h in enumerate(d_heads, 1):
        c = _put(wd, 1, ci, h)
        c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER
    drift_rows = (
        [(s_map.get(c, c), "Source Only", "Not compared (missing in Target)") for c in only_src_cols]
        + [(t_map.get(c, c), "Target Only", "Not compared (missing in Source)") for c in only_tgt_cols]
    )
    for ri, rec in enumerate(drift_rows, 2):
        for ci, v in enumerate(rec, 1):
            _put(wd, ri, ci, v).border = _BORDER
    _autofit_columns(wd, min_w=20, max_w=50)
    wd.freeze_panes = "A2"
    if drift_rows:
        wd.auto_filter.ref = f"A1:C{len(drift_rows) + 1}"

    wb.save(path)


def write_master_batch_excel(
    master_path: str,
    *,
    batch_overview: List[List[Any]],
    results: Sequence[PairRunResult],
    unpaired_src: Sequence[str],
    unpaired_tgt: Sequence[str],
    ambiguous_candidates: Sequence[Dict[str, Any]] = (),
) -> None:
    """
    Create Master_Batch_Summary.xlsx with all 3 mandatory tabs:
    `Batch Overview`, `Pair Scorecard` (with relative hyperlinks), and `Unpaired Files`.
    """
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
    ws_o.column_dimensions["A"].width = 42
    ws_o.column_dimensions["B"].width = 68

    # 2. Pair Scorecard
    ws_p = wb.create_sheet("Pair Scorecard")
    headers = [
        "#", "Feed Name", "Status", "Source File", "Target File", "Primary Key(s)",
        "Source Rows", "Target Rows", "Key Match %", "Record Match %",
        "Matched", "Value Mismatches", "Only in Src", "Only in Tgt",
        "Src Dups", "Tgt Dups", "Invalid Keys", "Total Discrepancies", "Schema Drift Cols",
        "Top Mismatched Columns", "Elapsed (s)", "Detail Report", "Error / Notes",
    ]
    for ci, h in enumerate(headers, 1):
        c = _put(ws_p, 1, ci, h)
        c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER

    master_dir = os.path.dirname(os.path.abspath(master_path))
    for ri, res in enumerate(results, 2):
        inv_keys = res.invalid_keys_src + res.invalid_keys_tgt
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
            inv_keys,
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
            elif ci == 22 and res.excel_report and os.path.exists(res.excel_report):
                rel_link = os.path.relpath(res.excel_report, start=master_dir).replace("\\", "/")
                cell.hyperlink = rel_link
                cell.font = _FONT_LINK
                cell.alignment = _CENTER

    _autofit_columns(ws_p, min_w=12, max_w=46)
    ws_p.freeze_panes = "D2"
    if results:
        ws_p.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(results) + 1}"

    # 3. Unpaired Files (ALWAYS generated, including orphans and ambiguous pairing candidates)
    ws_u = wb.create_sheet("Unpaired Files")
    u_heads = ["Category", "File Name", "Location / Candidate", "Reason"]
    for ci, h in enumerate(u_heads, 1):
        c = _put(ws_u, 1, ci, h)
        c.font, c.fill, c.alignment, c.border = _FONT_HEADER, _FILL_HEADER, _CENTER, _BORDER

    u_rows: List[Tuple[str, str, str, str]] = (
        [("Source Only", os.path.basename(p), os.path.basename(os.path.dirname(p)), "No matching Target file found") for p in unpaired_src]
        + [("Target Only", os.path.basename(p), os.path.basename(os.path.dirname(p)), "No matching Source file found") for p in unpaired_tgt]
    )
    for amb in ambiguous_candidates:
        u_rows.append((
            "Needs Review",
            str(amb.get("source_name", "")),
            str(amb.get("target_name", "")),
            str(amb.get("reason", "Ambiguous multi-candidate match")),
        ))

    for ri, rec in enumerate(u_rows, 2):
        for ci, val in enumerate(rec, 1):
            cell = _put(ws_u, ri, ci, val)
            cell.border = _BORDER
            if ci == 1:
                cell.fill = _FILL_YELLOW
                cell.font = _FONT_BOLD
    _autofit_columns(ws_u, min_w=18, max_w=64)
    ws_u.freeze_panes = "A2"
    if u_rows:
        ws_u.auto_filter.ref = f"A1:D{len(u_rows) + 1}"

    wb.save(master_path)


def write_json_file(path: str, payload: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, allow_nan=False, default=str)


def write_audit_certificate_html(
    path: str,
    *,
    run_id: str,
    result: PairRunResult,
    src_ingest: IngestionSummary,
    tgt_ingest: IngestionSummary,
    aggregates: Sequence[ColumnAggregate],
    diagnostics: Sequence[DriftDiagnostic],
    sample_rows: Sequence[Sequence[str]] = (),
    cfg: Config,
    duckdb_version: str,
) -> str:
    """
    Write a self-contained HTML audit & UAT sign-off report (zero external CDN/fonts/scripts).
    Escapes all dynamic values and supports clean browser Print-to-PDF.
    """
    e = html.escape
    masked_cols = sorted(resolve_pii_masked_columns(result.compared_columns, cfg, result.keys))
    status_cls = "badge-pass" if result.status == "PASS" else ("badge-fail" if result.status == "FAIL" else "badge-err")

    mask_banner = ""
    if cfg.pii_mask_enabled:
        mask_banner = (
            f"<div class='banner banner-info'><strong>PII Presentation Masking Active:</strong> "
            f"Sample values in this report are masked for columns: <code>{e(', '.join(masked_cols) or 'None')}</code>. "
            f"Note: Masking applies to report/UI presentation and exports; it does not encrypt or erase original input files on disk.</div>"
        )
    else:
        mask_banner = (
            "<div class='banner banner-neutral'><strong>PII Masking Policy:</strong> Disabled (unmasked comparison values recorded).</div>"
        )

    # Diagnostics rows
    diag_rows_html = ""
    if diagnostics:
        for d in diagnostics:
            ex_s = mask_pii_value_py(d.example_source) if d.column in masked_cols else d.example_source
            ex_t = mask_pii_value_py(d.example_target) if d.column in masked_cols else d.example_target
            diag_rows_html += (
                f"<tr>"
                f"<td><code>{e(d.column)}</code></td>"
                f"<td><span class='chip'>{e(d.classifier_id)}</span></td>"
                f"<td class='num'>{d.confidence_pct:.1f}%</td>"
                f"<td class='num'>{d.matched_pattern_count:,} / {d.sample_count:,}</td>"
                f"<td>{e(d.evidence_summary)}<br/><small class='muted'>{e(d.explanation)}</small></td>"
                f"<td><code>{e(str(ex_s))}</code> &rarr; <code>{e(str(ex_t))}</code></td>"
                f"</tr>"
            )
    else:
        diag_rows_html = "<tr><td colspan='6' class='muted'>No column value mismatches detected.</td></tr>"

    # Control totals rows
    agg_rows_html = ""
    numeric_aggs = [a for a in aggregates if a.is_numeric]
    if numeric_aggs:
        for a in numeric_aggs:
            has_var = a.sum_diff not in (None, "", "0", "0.0")
            var_cls = "num variance-bad" if has_var else "num variance-ok"
            approx_tag = " <small class='muted'>(approx)</small>" if a.distinct_is_approximate else ""
            agg_rows_html += (
                f"<tr>"
                f"<td><code>{e(a.column)}</code></td>"
                f"<td class='num'>{a.src_nulls:,} / {a.tgt_nulls:,}</td>"
                f"<td class='num'>{a.src_distinct:,} / {a.tgt_distinct:,}{approx_tag}</td>"
                f"<td class='num'>{e(a.src_sum or '-')}</td>"
                f"<td class='num'>{e(a.tgt_sum or '-')}</td>"
                f"<td class='{var_cls}'>{e(a.sum_diff or '0')}</td>"
                f"<td class='num'>{e(a.src_min or '-')} .. {e(a.src_max or '-')}</td>"
                f"<td class='num'>{e(a.tgt_min or '-')} .. {e(a.tgt_max or '-')}</td>"
                f"</tr>"
            )
    else:
        agg_rows_html = "<tr><td colspan='8' class='muted'>No comparable numeric columns present.</td></tr>"

    only_s = result.schema_drift.get("only_in_source", [])
    only_t = result.schema_drift.get("only_in_target", [])
    drift_html = "None (100% aligned compared schema)"
    if only_s or only_t:
        parts = []
        if only_s:
            parts.append(f"Source-only ({len(only_s)}): <code>{e(', '.join(only_s))}</code>")
        if only_t:
            parts.append(f"Target-only ({len(only_t)}): <code>{e(', '.join(only_t))}</code>")
        drift_html = "<br/>".join(parts)

    # Sample discrepancy preview (up to 15 rows, HTML-escaped and already PII-masked by collect_excel_sample)
    nk = len(result.keys)
    nv = len(result.compared_columns)
    preview_cols = list(result.keys) + ["STATUS"] + [f"SRC_{c}" for c in result.compared_columns[:6]] + [f"TGT_{c}" for c in result.compared_columns[:6]]
    sample_th_html = "".join(f"<th>{e(h)}</th>" for h in preview_cols)
    sample_tr_html = ""
    if sample_rows:
        for sr in list(sample_rows)[:15]:
            k_cells = list(sr[:nk])
            st_cell = [sr[nk]] if len(sr) > nk else [""]
            src_cells = list(sr[nk + 1: nk + 1 + min(nv, 6)]) if nv > 0 else []
            sep_pos = nk + 1 + nv + 1
            tgt_cells = list(sr[sep_pos: sep_pos + min(nv, 6)]) if (nv > 0 and len(sr) >= sep_pos) else []
            rendered = k_cells + st_cell + src_cells + tgt_cells
            sample_tr_html += "<tr>" + "".join(f"<td><code>{e(str(v))}</code></td>" for v in rendered) + "</tr>"
    else:
        sample_tr_html = f"<tr><td colspan='{len(preview_cols)}' class='muted'>No sample rows available.</td></tr>"

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>ReconForge Audit Record — {e(result.feed_name)} ({e(run_id)})</title>
<style>
  :root {{
    --bg: #ffffff; --fg: #0f172a; --muted: #475569; --border: #cbd5e1;
    --surface: #f8fafc; --pass-bg: #dcfce7; --pass-fg: #166534;
    --fail-bg: #fee2e2; --fail-fg: #991b1b; --err-bg: #fef3c7; --err-fg: #92400e;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    color: var(--fg); background: var(--bg); margin: 0; padding: 28px 36px; font-size: 13px; line-height: 1.45;
  }}
  header {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #0f172a; padding-bottom: 14px; margin-bottom: 18px; }}
  h1 {{ font-size: 20px; margin: 0 0 4px 0; letter-spacing: -0.01em; }}
  h2 {{ font-size: 14px; text-transform: uppercase; letter-spacing: 0.04em; color: #1e293b; border-bottom: 1px solid var(--border); padding-bottom: 5px; margin: 22px 0 10px 0; }}
  .subtitle {{ color: var(--muted); font-size: 12px; }}
  .badge {{ display: inline-block; padding: 5px 12px; border-radius: 4px; font-weight: 700; font-size: 13px; letter-spacing: 0.03em; }}
  .badge-pass {{ background: var(--pass-bg); color: var(--pass-fg); border: 1px solid #86efac; }}
  .badge-fail {{ background: var(--fail-bg); color: var(--fail-fg); border: 1px solid #fca5a5; }}
  .badge-err {{ background: var(--err-bg); color: var(--err-fg); border: 1px solid #fcd34d; }}
  .banner {{ padding: 9px 12px; border-radius: 4px; margin-bottom: 14px; font-size: 12px; border: 1px solid var(--border); }}
  .banner-info {{ background: #eff6ff; border-color: #bfdbfe; color: #1e3a8a; }}
  .banner-neutral {{ background: var(--surface); color: var(--muted); }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }}
  .kpi-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 5px; padding: 10px 12px; }}
  .kpi-label {{ font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.03em; }}
  .kpi-val {{ font-size: 18px; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 2px; }}
  .kpi-sub {{ font-size: 11px; color: var(--muted); margin-top: 2px; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; font-size: 12px; }}
  th, td {{ border: 1px solid var(--border); padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; font-weight: 600; color: #1e293b; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11.5px; background: #f1f5f9; padding: 1px 4px; border-radius: 3px; word-break: break-all; }}
  .chip {{ display: inline-block; background: #e2e8f0; padding: 2px 6px; border-radius: 3px; font-weight: 600; font-size: 11px; font-family: ui-monospace, monospace; }}
  .muted {{ color: var(--muted); }}
  .variance-bad {{ color: #991b1b; font-weight: 700; background: #fef2f2; }}
  .variance-ok {{ color: #166534; }}
  .signoff-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-top: 10px; }}
  .signoff-box {{ border: 1px solid var(--border); border-radius: 4px; padding: 10px 12px; min-height: 86px; background: #fff; }}
  .signoff-line {{ border-bottom: 1px dashed #94a3b8; height: 22px; margin-bottom: 6px; }}
  footer {{ margin-top: 24px; padding-top: 10px; border-top: 1px solid var(--border); font-size: 11px; color: var(--muted); }}
  @media print {{
    body {{ padding: 10px 14px; font-size: 11.5px; }}
    .kpi-card, .signoff-box, tr {{ page-break-inside: avoid; }}
    h2 {{ page-break-after: avoid; }}
  }}
</style>
</head>
<body>
<header>
  <div>
    <h1>ReconForge Reconciliation Audit Record</h1>
    <div class="subtitle">Feed: <strong>{e(result.feed_name)}</strong> &bull; Run ID: <code>{e(run_id)}</code> &bull; Engine v{e(ENGINE_VERSION)} (DuckDB v{e(duckdb_version)})</div>
  </div>
  <div>
    <span class="badge {status_cls}">STATUS: {e(result.status)}</span>
  </div>
</header>

{mask_banner}

<div class="kpi-grid">
  <div class="kpi-card">
    <div class="kpi-label">Unique-Key Record Match Rate</div>
    <div class="kpi-val">{result.overall_match_rate_pct:.2f}%</div>
    <div class="kpi-sub">{result.matched:,} / {result.unique_keys_evaluated:,} evaluated unique keys</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-label">Row Key Alignment Rate</div>
    <div class="kpi-val">{result.key_match_rate_pct:.2f}%</div>
    <div class="kpi-sub">{result.aligned_records:,} / max({result.source_rows:,}, {result.target_rows:,}) rows</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-label">Total Discrepancies</div>
    <div class="kpi-val">{result.total_discrepancies:,}</div>
    <div class="kpi-sub">Val: {result.value_mismatch:,} | Orphan: {result.only_in_src + result.only_in_tgt:,} | Dup/Inv: {result.duplicates_src + result.duplicates_tgt + result.invalid_keys_src + result.invalid_keys_tgt:,}</div>
  </div>
  <div class="kpi-card">
    <div class="kpi-label">Elapsed / Peak RSS</div>
    <div class="kpi-val">{result.elapsed_seconds:.2f}s</div>
    <div class="kpi-sub">Peak RSS: {result.peak_rss_mb:.1f} MB &bull; Dup Policy: {e(cfg.dup_mode)}</div>
  </div>
</div>

<h2>1. Cryptographic Input Fingerprints &amp; Rule Configuration</h2>
<table>
  <tbody>
    <tr>
      <th style="width:22%">Source Dataset</th>
      <td><strong>{e(os.path.basename(result.source_file))}</strong> ({src_ingest.loaded_row_count:,} loaded rows; encoding: {e(src_ingest.encoding)}, format: {e(src_ingest.format)})<br/>SHA-256: <code>{e(result.source_sha256 or 'not-computed')}</code> &bull; Schema Fingerprint: <code>{e(src_ingest.schema_fingerprint)}</code></td>
    </tr>
    <tr>
      <th>Target Dataset</th>
      <td><strong>{e(os.path.basename(result.target_file))}</strong> ({tgt_ingest.loaded_row_count:,} loaded rows; encoding: {e(tgt_ingest.encoding)}, format: {e(tgt_ingest.format)})<br/>SHA-256: <code>{e(result.target_sha256 or 'not-computed')}</code> &bull; Schema Fingerprint: <code>{e(tgt_ingest.schema_fingerprint)}</code></td>
    </tr>
    <tr>
      <th>Primary Key(s) &amp; Rules</th>
      <td>Keys: <code>{e(', '.join(result.keys))}</code> &bull; Compared Columns: {len(result.compared_columns)} &bull; Tolerances: <code>abs={cfg.abs_tol}, rel={cfg.rel_tol}</code> &bull; Dates: <code>{e(str(cfg.normalize_dates))} ({e(cfg.date_order)})</code> &bull; Case-Sensitive: <code>{e(str(cfg.case_sensitive))}</code><br/>Config Fingerprint (SHA-256): <code>{e(result.config_fingerprint)}</code></td>
    </tr>
    <tr>
      <th>Schema Drift</th>
      <td>{drift_html}</td>
    </tr>
    <tr>
      <th>Ingestion Repairs &amp; Quarantine</th>
      <td>Source repaired: {src_ingest.repaired_wide_rows + src_ingest.padded_short_rows:,}, quarantined: {src_ingest.quarantined_rows:,} &bull; Target repaired: {tgt_ingest.repaired_wide_rows + tgt_ingest.padded_short_rows:,}, quarantined: {tgt_ingest.quarantined_rows:,}</td>
    </tr>
  </tbody>
</table>

<h2>2. Reconciliation Accounting Breakdown</h2>
<table>
  <thead>
    <tr>
      <th>Metric</th>
      <th class="num">Source (File A)</th>
      <th class="num">Target (File B)</th>
      <th>Accounting Definition</th>
    </tr>
  </thead>
  <tbody>
    <tr><td>Loaded Records</td><td class="num">{result.source_rows:,}</td><td class="num">{result.target_rows:,}</td><td>Records ingested after structural parsing</td></tr>
    <tr><td>Valid-Key Records</td><td class="num">{result.valid_key_rows_src:,}</td><td class="num">{result.valid_key_rows_tgt:,}</td><td>Records with non-null values across all primary-key columns</td></tr>
    <tr><td>Distinct Valid Keys</td><td class="num">{result.distinct_keys_src:,}</td><td class="num">{result.distinct_keys_tgt:,}</td><td>Unique primary-key combinations</td></tr>
    <tr><td>Invalid / Null-Key Records</td><td class="num">{result.invalid_keys_src:,}</td><td class="num">{result.invalid_keys_tgt:,}</td><td>Isolated prior to alignment (NULL never joins to NULL)</td></tr>
    <tr><td>Isolated Duplicate Records</td><td class="num">{result.duplicates_src:,}</td><td class="num">{result.duplicates_tgt:,}</td><td>Extra occurrences isolated under <code>dup_mode={e(cfg.dup_mode)}</code></td></tr>
    <tr><td>Unmatched / Orphan Records</td><td class="num">{result.only_in_src:,}</td><td class="num">{result.only_in_tgt:,}</td><td>Active valid keys present on one side only</td></tr>
    <tr><td>Aligned Key Pairs (Matched / Value Mismatch)</td><td class="num" colspan="2">{result.aligned_records:,} ({result.matched:,} matched / {result.value_mismatch:,} mismatched)</td><td>1-to-1 aligned records compared across {len(result.compared_columns)} column(s)</td></tr>
  </tbody>
</table>

<h2>3. Evidence-Based Drift Pattern Diagnostics (Advisory)</h2>
<table>
  <thead>
    <tr>
      <th>Column</th>
      <th>Pattern Class</th>
      <th class="num">Confidence</th>
      <th class="num">Pattern Hits</th>
      <th>Statistical Evidence &amp; Interpretation</th>
      <th>Example (Source &rarr; Target)</th>
    </tr>
  </thead>
  <tbody>
    {diag_rows_html}
  </tbody>
</table>

<h2>4. Numeric Control-Total Variances</h2>
<table>
  <thead>
    <tr>
      <th>Column</th>
      <th class="num">Nulls (Src / Tgt)</th>
      <th class="num">Distinct (Src / Tgt)</th>
      <th class="num">Source Sum</th>
      <th class="num">Target Sum</th>
      <th class="num">Variance (Tgt - Src)</th>
      <th class="num">Source Min .. Max</th>
      <th class="num">Target Min .. Max</th>
    </tr>
  </thead>
  <tbody>
    {agg_rows_html}
  </tbody>
</table>

<h2>5. Representative Sample Preview (Escaped / Masked)</h2>
<table>
  <thead>
    <tr>{sample_th_html}</tr>
  </thead>
  <tbody>
    {sample_tr_html}
  </tbody>
</table>

<h2>6. Migration UAT Sign-Off Block</h2>
<div class="signoff-grid">
  <div class="signoff-box">
    <strong>Prepared By (Data / Migration Engineer):</strong>
    <div class="signoff-line"></div>
    <div class="muted">Date: _______________________ &nbsp; Signature: _______________________</div>
  </div>
  <div class="signoff-box">
    <strong>Reviewed &amp; Approved By (Data Owner / QA Lead):</strong>
    <div class="signoff-line"></div>
    <div class="muted">Date: _______________________ &nbsp; Decision: [ &nbsp; ] Approved &nbsp; [ &nbsp; ] Rejected</div>
  </div>
</div>
<div class="signoff-box" style="margin-top:10px; min-height:64px;">
  <strong>Reviewer Notes &amp; Exception Sign-Off Justification:</strong>
</div>

<footer>
  <strong>Verification &amp; Integrity Notice:</strong> This self-contained HTML file (and any operator Print-to-PDF export produced from it) is an automated local reconciliation audit record generated by ReconForge v{e(ENGINE_VERSION)}. It records SHA-256 content digests of the compared files at execution time, but is not a cryptographically signed PKI certificate. Pattern diagnostics identify statistical data relationships and do not by themselves prove upstream business root causes.
</footer>
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return os.path.abspath(path)
