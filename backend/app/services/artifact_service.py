"""Allowlisted artifact registry, validated download path resolution, and Excel workbook preview reader."""
from __future__ import annotations

import datetime as dt
import os
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter
from openpyxl.utils.cell import coordinate_from_string

from backend.recon_engine import PairRunResult

from ..db import MetadataDatabase
from ..settings import AppSettings
from .filesystem_service import PathAccessDeniedError

MEDIA_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".html": "text/html; charset=utf-8",
    ".parquet": "application/octet-stream",
    ".gz": "application/gzip",
    ".log": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
}

_LARGE_WORKBOOK_READONLY_BYTES = 15 * 1024 * 1024  # 15 MB guard for 8 GB RAM hosts
_FAILURE_FILLS = {"#FEE2E2", "#FFC7CE", "#FECACA"}


def _extract_rgb_hex(color_obj: Any) -> Optional[str]:
    if color_obj is None:
        return None
    if getattr(color_obj, "type", None) != "rgb":
        return None
    raw = str(getattr(color_obj, "rgb", "") or "").strip().upper()
    if not raw or raw == "00000000":
        return None
    if len(raw) == 8:
        # openpyxl pads 6-digit RGB colors (e.g. "1E3A5F", "FEE2E2", "FFFFFF") with leading "00"
        return f"#{raw[2:]}"
    if len(raw) == 6:
        return f"#{raw}"
    return None


def _format_excel_value(val: Any, number_format: Optional[str]) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, dt.datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, dt.date):
        return val.isoformat()
    if isinstance(val, (int, float, Decimal)):
        fmt = (number_format or "").strip()
        if "%" in fmt:
            m = re.search(r"\.(0+)", fmt)
            dec = len(m.group(1)) if m else 0
            try:
                return f"{float(val) * 100.0:,.{dec}f}%"
            except (TypeError, ValueError):
                return str(val)
        if "," in fmt or re.search(r"0\.(0+)", fmt):
            m = re.search(r"\.(0+)", fmt)
            dec = len(m.group(1)) if m else 0
            try:
                if "," in fmt:
                    return f"{float(val):,.{dec}f}"
                return f"{float(val):.{dec}f}"
            except (TypeError, ValueError):
                return str(val)
        return str(val)
    return str(val)


def _parse_freeze_panes(freeze_panes: Any) -> Tuple[int, int]:
    if not freeze_panes:
        return 0, 0
    try:
        coord = getattr(freeze_panes, "coordinate", None) or str(freeze_panes)
        col_letters, row_num = coordinate_from_string(coord.upper())
        return max(0, int(row_num) - 1), max(0, column_index_from_string(col_letters) - 1)
    except Exception:
        return 0, 0


def _serialize_cell(cell: Any, *, read_only_mode: bool = False) -> Dict[str, Any]:
    val = cell.value if not isinstance(cell, tuple) else cell
    num_fmt = getattr(cell, "number_format", None) if not read_only_mode else None
    text = _format_excel_value(val, num_fmt)

    bg: Optional[str] = None
    fg: Optional[str] = None
    bold = False
    italic = False
    align = "right" if isinstance(val, (int, float, Decimal)) and not isinstance(val, bool) else "left"

    if not read_only_mode:
        fill = getattr(cell, "fill", None)
        if fill is not None and getattr(fill, "fill_type", None) == "solid":
            bg = _extract_rgb_hex(getattr(fill, "start_color", None))

        font = getattr(cell, "font", None)
        if font is not None:
            bold = bool(getattr(font, "bold", False))
            italic = bool(getattr(font, "italic", False))
            fg = _extract_rgb_hex(getattr(font, "color", None))

        al = getattr(cell, "alignment", None)
        horiz = getattr(al, "horizontal", None) if al is not None else None
        if horiz in ("left", "center", "right"):
            align = horiz

    return {
        "v": text,
        "bg": bg,
        "fg": fg,
        "bold": bold,
        "italic": italic,
        "align": align,
        "num_fmt": num_fmt if isinstance(num_fmt, str) and num_fmt != "General" else None,
    }


class ArtifactService:
    def __init__(self, settings: AppSettings, db: MetadataDatabase):
        self._settings = settings
        self._db = db

    def build_artifact_entry(
        self,
        *,
        run_id: str,
        abs_file_path: str,
        kind: str,
        pair_index: Optional[int] = None,
        feed_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if not abs_file_path or not os.path.isfile(abs_file_path):
            return None
        resolved = Path(abs_file_path).resolve()
        runs_root = self._settings.runs_root.resolve()
        try:
            rel_path = resolved.relative_to(runs_root).as_posix()
        except ValueError:
            return None

        ext = ".gz" if resolved.name.lower().endswith(".csv.gz") else resolved.suffix.lower()
        return {
            "artifact_id": f"art_{uuid.uuid4().hex[:14]}",
            "run_id": run_id,
            "pair_index": pair_index,
            "feed_name": feed_name,
            "kind": kind,
            "file_name": resolved.name,
            "rel_path": rel_path,
            "media_type": MEDIA_TYPES.get(ext, "application/octet-stream"),
            "size_bytes": resolved.stat().st_size,
        }

    def collect_pair_artifacts(self, run_id: str, pair: PairRunResult) -> List[Dict[str, Any]]:
        candidates = [
            ("pair_excel", pair.excel_report),
            ("summary_json", pair.summary_json),
            ("audit_html", pair.audit_html_path),
            ("full_diffs_parquet", pair.full_diffs_path),
            ("ingestion_issues", pair.ingestion_issues_path),
            ("execution_log", pair.log_path),
        ]
        # Also generate a .csv.gz full diff sibling if full_diffs_path is parquet so both Parquet and CSV.GZ are downloadable!
        if pair.full_diffs_path and os.path.isfile(pair.full_diffs_path) and pair.full_diffs_path.lower().endswith(".parquet"):
            csvgz_path = pair.full_diffs_path[: -len(".parquet")] + ".csv.gz"
            if not os.path.exists(csvgz_path):
                try:
                    import duckdb
                    from backend.recon_engine import qlit

                    con = duckdb.connect(":memory:")
                    try:
                        con.execute(
                            f"COPY (SELECT * FROM read_parquet({qlit(pair.full_diffs_path)})) "
                            f"TO {qlit(csvgz_path)} (FORMAT CSV, HEADER TRUE, COMPRESSION GZIP)"
                        )
                    finally:
                        con.close()
                except Exception:
                    pass
            if os.path.isfile(csvgz_path):
                candidates.append(("full_diffs_csv_gz", csvgz_path))

        entries: List[Dict[str, Any]] = []
        for kind, fpath in candidates:
            entry = self.build_artifact_entry(
                run_id=run_id,
                abs_file_path=fpath,
                kind=kind,
                pair_index=pair.index,
                feed_name=pair.feed_name,
            )
            if entry:
                entries.append(entry)
        return entries

    def list_artifacts(self, run_id: str) -> List[Dict[str, Any]]:
        run = self._db.get_run(run_id, include_details=False)
        if not run:
            raise KeyError(f"Run {run_id!r} not found.")
        return self._db.list_run_artifacts(run_id)

    def resolve_download(self, run_id: str, artifact_id: str) -> Tuple[Path, str, str]:
        """
        Validate `artifact_id` belongs to `run_id` in the allowlisted manifest and resolves
        to a regular non-symlink file strictly beneath `settings.runs_root`.
        """
        rec = self._db.get_artifact_record(run_id, artifact_id)
        if not rec:
            raise KeyError(f"Artifact {artifact_id!r} not found for run {run_id!r}.")

        runs_root = self._settings.runs_root.resolve()
        candidate = (runs_root / rec["rel_path"]).resolve()

        try:
            Path(os.path.normcase(str(candidate))).relative_to(Path(os.path.normcase(str(runs_root))))
        except ValueError as exc:
            raise PathAccessDeniedError("Artifact path escaped configured runs root.") from exc

        raw_unres = runs_root / rec["rel_path"]
        if raw_unres.is_symlink():
            raise PathAccessDeniedError("Symlinked artifacts are disallowed.")
        if not candidate.is_file():
            raise FileNotFoundError(f"Artifact file is missing on disk: {rec['file_name']}")

        return candidate, rec["file_name"], rec["media_type"]

    def read_pair_excel_preview(
        self,
        run_id: str,
        pair_index: int,
        *,
        sheet_name: Optional[str] = None,
        offset: int = 0,
        limit: int = 200,
        only_failures: bool = False,
        status_filter: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Read a paginated, style-preserving spreadsheet preview from the ACTUAL generated
        `pair_excel` artifact keyed strictly by `(run_id, pair_index)`.
        """
        run_rec = self._db.get_run(run_id, include_details=True)
        if not run_rec:
            raise KeyError(f"Run {run_id!r} not found.")

        pair_meta = next(
            (p for p in run_rec.get("pairs", []) if int(p["index"]) == int(pair_index)),
            None,
        )
        if pair_meta is None:
            raise KeyError(f"Pair #{pair_index} not found in run {run_id!r}.")

        artifacts = self._db.list_run_artifacts(run_id)
        excel_art = next(
            (
                a
                for a in artifacts
                if a.get("pair_index") is not None
                and int(a["pair_index"]) == int(pair_index)
                and a.get("kind") == "pair_excel"
            ),
            None,
        )
        if not excel_art:
            raise FileNotFoundError(
                f"No Excel workbook artifact was generated for pair #{pair_index} ({pair_meta.get('feed_name')})."
            )

        xlsx_path, file_name, _ = self.resolve_download(run_id, excel_art["artifact_id"])
        file_size = xlsx_path.stat().st_size
        use_read_only = file_size > _LARGE_WORKBOOK_READONLY_BYTES

        wb = openpyxl.load_workbook(str(xlsx_path), read_only=use_read_only, data_only=True)
        try:
            if not wb.worksheets:
                raise ValueError(f"Workbook {file_name!r} contains no worksheets.")

            sheets_meta = [
                {
                    "name": s.title,
                    "rows": int(s.max_row or 0),
                    "cols": int(s.max_column or 0),
                }
                for s in wb.worksheets
            ]

            if sheet_name and sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
            elif "Reconciliation Report" in wb.sheetnames:
                ws = wb["Reconciliation Report"]
            else:
                ws = wb.worksheets[0]

            active_sheet = ws.title
            max_row = int(ws.max_row or 0)
            max_col = int(ws.max_column or 0)
            freeze_rows, freeze_cols = _parse_freeze_panes(ws.freeze_panes)
            if freeze_rows > max_row:
                freeze_rows = 0

            # Compute pixel column widths directly from Excel column dimensions
            col_widths: List[int] = []
            col_letters: List[str] = []
            for c_idx in range(1, max_col + 1):
                letter = get_column_letter(c_idx)
                col_letters.append(letter)
                dim_w = None
                if not use_read_only and letter in ws.column_dimensions:
                    dim_w = ws.column_dimensions[letter].width
                px = int(round(max(52, min(420, (float(dim_w) if dim_w else 14.0) * 7.8 + 16))))
                col_widths.append(px)

            # Extract header rows (frozen top rows) cleanly
            header_rows: List[Dict[str, Any]] = []
            status_col_idx: Optional[int] = None
            if freeze_rows > 0:
                for r_idx in range(1, freeze_rows + 1):
                    if use_read_only:
                        row_cells = next(ws.iter_rows(min_row=r_idx, max_row=r_idx, values_only=False))
                        ser_cells = [_serialize_cell(c, read_only_mode=False) for c in row_cells]
                    else:
                        ser_cells = [
                            _serialize_cell(ws.cell(row=r_idx, column=c_idx), read_only_mode=False)
                            for c_idx in range(1, max_col + 1)
                        ]
                    for idx0, c_obj in enumerate(ser_cells):
                        if c_obj["v"].strip().lower() == "status":
                            status_col_idx = idx0
                    header_rows.append({"row_num": r_idx, "cells": ser_cells})

            body_start_row = freeze_rows + 1
            search_clean = (search or "").strip().lower()
            status_clean = (status_filter or "").strip().upper()
            has_filter = bool(only_failures or status_clean or search_clean)

            total_body_rows = max(0, max_row - freeze_rows)
            body_rows: List[Dict[str, Any]] = []

            if not has_filter and max_row >= body_start_row:
                slice_start = body_start_row + offset
                slice_end = min(max_row, slice_start + limit - 1)
                if slice_start <= max_row:
                    if use_read_only:
                        for offset_i, raw_row in enumerate(
                            ws.iter_rows(min_row=slice_start, max_row=slice_end, values_only=True)
                        ):
                            r_num = slice_start + offset_i
                            cells = [_serialize_cell(v, read_only_mode=True) for v in raw_row]
                            body_rows.append({"row_num": r_num, "cells": cells})
                    else:
                        for r_num in range(slice_start, slice_end + 1):
                            cells = [
                                _serialize_cell(ws.cell(row=r_num, column=c_idx), read_only_mode=False)
                                for c_idx in range(1, max_col + 1)
                            ]
                            body_rows.append({"row_num": r_num, "cells": cells})
                filtered_total = total_body_rows
            elif max_row >= body_start_row:
                matched_indices: List[int] = []
                if use_read_only:
                    for offset_i, raw_row in enumerate(
                        ws.iter_rows(min_row=body_start_row, max_row=max_row, values_only=True)
                    ):
                        r_num = body_start_row + offset_i
                        vals_str = [str(v or "") for v in raw_row]
                        st_val = vals_str[status_col_idx].strip().upper() if (status_col_idx is not None and status_col_idx < len(vals_str)) else ""
                        if status_clean and st_val != status_clean:
                            continue
                        if only_failures and st_val in ("", "MATCH"):
                            continue
                        if search_clean and not any(search_clean in s.lower() for s in vals_str):
                            continue
                        matched_indices.append(r_num)
                else:
                    for r_num in range(body_start_row, max_row + 1):
                        row_cells = [ws.cell(row=r_num, column=c_idx) for c_idx in range(1, max_col + 1)]
                        st_val = (
                            str(row_cells[status_col_idx].value or "").strip().upper()
                            if (status_col_idx is not None and status_col_idx < len(row_cells))
                            else ""
                        )
                        if status_clean and st_val != status_clean:
                            continue
                        if only_failures:
                            is_fail_status = bool(st_val) and st_val != "MATCH"
                            has_fail_fill = any(
                                _extract_rgb_hex(getattr(c.fill, "start_color", None)) in _FAILURE_FILLS
                                for c in row_cells
                                if getattr(c.fill, "fill_type", None) == "solid"
                            )
                            if not (is_fail_status or has_fail_fill):
                                continue
                        if search_clean:
                            if not any(search_clean in _format_excel_value(c.value, c.number_format).lower() for c in row_cells):
                                continue
                        matched_indices.append(r_num)

                filtered_total = len(matched_indices)
                page_indices = matched_indices[offset : offset + limit]
                for r_num in page_indices:
                    if use_read_only:
                        row_vals = next(ws.iter_rows(min_row=r_num, max_row=r_num, values_only=True))
                        cells = [_serialize_cell(v, read_only_mode=True) for v in row_vals]
                    else:
                        cells = [
                            _serialize_cell(ws.cell(row=r_num, column=c_idx), read_only_mode=False)
                            for c_idx in range(1, max_col + 1)
                        ]
                    body_rows.append({"row_num": r_num, "cells": cells})
            else:
                filtered_total = 0

            next_offset = (offset + len(body_rows)) if (offset + len(body_rows)) < filtered_total else None

            return {
                "run_id": run_id,
                "pair_index": int(pair_index),
                "feed_name": pair_meta.get("feed_name"),
                "source_file_name": pair_meta.get("source_file_name"),
                "target_file_name": pair_meta.get("target_file_name"),
                "artifact_id": excel_art["artifact_id"],
                "file_name": file_name,
                "download_url": excel_art["download_url"],
                "read_only_streamed": use_read_only,
                "sheets": sheets_meta,
                "active_sheet": active_sheet,
                "total_rows": max_row,
                "total_cols": max_col,
                "filtered_body_rows": filtered_total,
                "offset": offset,
                "limit": limit,
                "next_offset": next_offset,
                "freeze_rows": freeze_rows,
                "freeze_cols": freeze_cols,
                "col_letters": col_letters,
                "col_widths": col_widths,
                "header_rows": header_rows,
                "rows": body_rows,
            }
        finally:
            wb.close()
