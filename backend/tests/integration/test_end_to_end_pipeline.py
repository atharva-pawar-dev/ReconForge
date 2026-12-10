"""End-to-end integration tests verifying fixture reconciliation, consistent PII masking across all outputs, and built SPA serving."""
from __future__ import annotations

from pathlib import Path

import duckdb
import openpyxl
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import AppSettings
from backend.recon_engine import Config, execute_single_pair, qlit, query_pair_diffs

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


def test_pii_masking_consistency_across_diff_db_excel_html_and_parquet(tmp_path: Path) -> None:
    src = str(FIXTURES_DIR / "sample_source.psv")
    tgt = str(FIXTURES_DIR / "sample_target.psv")
    out_dir = tmp_path / "masked_out"
    parquet_out = out_dir / "masked_diffs.parquet"

    cfg = Config(
        path_a=src,
        path_b=tgt,
        output_dir=str(out_dir),
        key_columns=["TXN_ID"],
        normalize_dates=True,
        normalize_booleans=True,
        pii_mask_enabled=True,
        pii_mask_columns=["CUSTOMER_EMAIL"],
        export_diffs=str(parquet_out),
    )
    res = execute_single_pair(cfg, explicit_out_dir=str(out_dir), quiet_console=True)
    assert res.status == "FAIL"
    assert res.value_mismatch == 2  # TX-00101 (11th decimal digit!) and TX-00102 (email changed before masking!)
    assert res.only_in_src == 1
    assert res.only_in_tgt == 1

    raw_emails = ("alice@example.org", "bob@example.org", "bob.updated@example.org", "carol@example.org", "dave@example.org")

    # 1. Diff DB / API query masks emails consistently
    diffs = query_pair_diffs(res.diff_db_path, limit=50)
    assert diffs["total"] == 4
    diff_blob = str(diffs["rows"])
    for raw_em in raw_emails:
        assert raw_em not in diff_blob

    # 2. HTML Audit Certificate masks emails
    html_text = Path(res.audit_html_path).read_text(encoding="utf-8")
    for raw_em in raw_emails:
        assert raw_em not in html_text
    assert "PII Presentation Masking Active" in html_text

    # 3. Excel workbook masks emails
    wb = openpyxl.load_workbook(res.excel_report)
    ws = wb["Reconciliation Report"]
    excel_cells = [str(ws.cell(row=r, column=c).value or "") for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1)]
    wb.close()
    joined_xl = " ".join(excel_cells)
    for raw_em in raw_emails:
        assert raw_em not in joined_xl

    # 4. Exported Parquet diffs mask emails
    con = duckdb.connect(":memory:")
    pq_rows = con.execute(f"SELECT * FROM read_parquet({qlit(str(parquet_out))})").fetchall()
    con.close()
    pq_blob = str(pq_rows)
    for raw_em in raw_emails:
        assert raw_em not in pq_blob


def test_pii_primary_keys_are_masked_in_all_persisted_outputs(tmp_path: Path) -> None:
    raw_emails = (
        "alice.private@example.org",
        "source.only@example.org",
        "target.only@example.org",
        "matched@example.org",
    )
    src = tmp_path / "source.csv"
    tgt = tmp_path / "target.csv"
    src.write_text(
        "CUSTOMER_EMAIL,NAME\n"
        "alice.private@example.org,Source value\n"
        "source.only@example.org,Source only\n"
        "matched@example.org,Same value\n",
        encoding="utf-8",
    )
    tgt.write_text(
        "CUSTOMER_EMAIL,NAME\n"
        "alice.private@example.org,Target value\n"
        "target.only@example.org,Target only\n"
        "matched@example.org,Same value\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "masked_key_out"
    parquet_out = out_dir / "masked_key_diffs.parquet"
    result = execute_single_pair(
        Config(
            path_a=str(src),
            path_b=str(tgt),
            output_dir=str(out_dir),
            key_columns=["CUSTOMER_EMAIL"],
            pii_mask_enabled=True,
            pii_mask_columns=["CUSTOMER_EMAIL"],
            export_diffs=str(parquet_out),
        ),
        quiet_console=True,
    )

    diffs = query_pair_diffs(result.diff_db_path, limit=50)
    assert diffs["total"] == 3
    for raw_email in raw_emails:
        assert raw_email not in str(diffs["rows"])

    diff_con = duckdb.connect(result.diff_db_path, read_only=True)
    matched_rows = diff_con.execute("SELECT * FROM matched_sample").fetchall()
    diff_con.close()
    for raw_email in raw_emails:
        assert raw_email not in str(matched_rows)

    html_text = Path(result.audit_html_path).read_text(encoding="utf-8")
    for raw_email in raw_emails:
        assert raw_email not in html_text
    summary_text = Path(result.summary_json).read_text(encoding="utf-8")
    for raw_email in raw_emails:
        assert raw_email not in summary_text

    workbook = openpyxl.load_workbook(result.excel_report)
    workbook_text = " ".join(
        str(cell.value or "")
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
    )
    workbook.close()
    for raw_email in raw_emails:
        assert raw_email not in workbook_text

    parquet_con = duckdb.connect(":memory:")
    parquet_rows = parquet_con.execute(
        f"SELECT * FROM read_parquet({qlit(str(parquet_out))})"
    ).fetchall()
    parquet_con.close()
    for raw_email in raw_emails:
        assert raw_email not in str(parquet_rows)


def test_spa_production_bundle_served_when_built(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    dist_index = repo_root / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        return
    settings = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=repo_root,
        data_root=tmp_path / "data",
        runs_root=tmp_path / "runs",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        resp = client.get("/")
        assert resp.status_code == 200
        assert "ReconForge" in resp.text
        assert client.get("/api/nonexistent_route").status_code == 404
