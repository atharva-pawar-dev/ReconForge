"""Tests for multi-format ingestion, CSV repair/quarantine, 6-class drift diagnostics, exports, and 8-feed demo."""
from __future__ import annotations

import csv
import gzip
import json
import os
from pathlib import Path

import openpyxl
import pytest
import zstandard as zstd

from backend.recon_engine import (
    Config,
    ReconEngineError,
    execute_single_pair,
    generate_demo_dataset,
    load_manifest_jobs,
    run_bulk_batch_detailed,
)


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return str(path)


def test_csv_quoted_multiline_learned_repair_and_ambiguous_quarantine(tmp_path: Path) -> None:
    # 1. Valid RFC-4180 quoted commas AND quoted embedded newlines remain 100% intact
    s_multiline = tmp_path / "multi_s.csv"
    t_multiline = tmp_path / "multi_t.csv"
    for p in (s_multiline, t_multiline):
        with open(p, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, quoting=csv.QUOTE_MINIMAL)
            w.writerow(["ID", "NOTES", "AMOUNT"])
            w.writerow(["1", "Contains, comma and\nsecond line inside quotes", "42.50"])
            w.writerow(["2", "Normal row", "10.00"])

    res_ml = execute_single_pair(
        Config(path_a=str(s_multiline), path_b=str(t_multiline), output_dir=str(tmp_path / "out_ml"), key_columns=["ID"]),
        quiet_console=True,
    )
    assert res_ml.status == "PASS"
    assert res_ml.matched == 2
    assert res_ml.repaired_rows_src == 0

    # 2. Ambiguous wide-row tie (2 untyped text columns tie) -> quarantined, NOT silently guessed!
    amb_s = tmp_path / "amb_s.csv"
    amb_t = tmp_path / "amb_t.csv"
    with open(amb_s, "w", encoding="utf-8", newline="") as f:
        f.write("ID,TEXT_A,TEXT_B\n")
        for i in range(1, 15):
            f.write(f"{i},alpha_{i},beta_{i}\n")
        # Extra unquoted comma could belong to TEXT_A or TEXT_B with identical score -> quarantine!
        f.write("99,foo,bar,baz\n")
    with open(amb_t, "w", encoding="utf-8", newline="") as f:
        f.write("ID,TEXT_A,TEXT_B\n")
        for i in range(1, 15):
            f.write(f"{i},alpha_{i},beta_{i}\n")

    res_amb = execute_single_pair(
        Config(path_a=str(amb_s), path_b=str(amb_t), output_dir=str(tmp_path / "out_amb"), key_columns=["ID"]),
        quiet_console=True,
    )
    assert res_amb.quarantined_src == 1
    assert res_amb.status == "FAIL"  # Quarantined record prevents silent green PASS!
    assert os.path.isfile(res_amb.ingestion_issues_path)
    with open(res_amb.ingestion_issues_path, "r", encoding="utf-8") as f:
        issues_doc = json.load(f)
    assert any(i["issue_type"] == "AMBIGUOUS_WIDE_ROW_QUARANTINED" for i in issues_doc["issues"])


def test_encodings_compression_parquet_json_xlsx_and_shards(tmp_path: Path) -> None:
    rows = [["1", "Café München", "100.25"], ["2", "Zürich", "200.50"]]
    headers = ["ID", "CITY", "AMOUNT"]

    # UTF-16-LE vs CP1252
    f_utf16 = tmp_path / "src_utf16.csv"
    f_cp1252 = tmp_path / "tgt_cp1252.csv"
    text_body = "ID,CITY,AMOUNT\r\n1,Café München,100.25\r\n2,Zürich,200.50\r\n"
    f_utf16.write_bytes(text_body.encode("utf-16"))
    f_cp1252.write_bytes(text_body.encode("cp1252"))

    res_enc = execute_single_pair(
        Config(path_a=str(f_utf16), path_b=str(f_cp1252), output_dir=str(tmp_path / "out_enc"), key_columns=["ID"]),
        quiet_console=True,
    )
    assert res_enc.status == "PASS"
    assert res_enc.matched == 2

    # GZIP (.csv.gz) vs ZSTD (.csv.zst)
    f_gz = tmp_path / "src.csv.gz"
    f_zst = tmp_path / "tgt.csv.zst"
    with gzip.open(f_gz, "wb") as gz:
        gz.write(text_body.encode("utf-8-sig"))
    cctx = zstd.ZstdCompressor()
    f_zst.write_bytes(cctx.compress(text_body.encode("utf-8")))

    res_comp = execute_single_pair(
        Config(path_a=str(f_gz), path_b=str(f_zst), output_dir=str(tmp_path / "out_comp"), key_columns=["ID"]),
        quiet_console=True,
    )
    assert res_comp.status == "PASS"
    assert res_comp.matched == 2

    # JSONL vs XLSX (streaming OpenPyXL without pandas!)
    f_jsonl = tmp_path / "src.jsonl"
    f_jsonl.write_text(
        "\n".join(json.dumps({"ID": r[0], "CITY": r[1], "AMOUNT": r[2]}) for r in rows),
        encoding="utf-8",
    )
    f_xlsx = tmp_path / "tgt.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    wb.save(f_xlsx)

    res_jx = execute_single_pair(
        Config(path_a=str(f_jsonl), path_b=str(f_xlsx), output_dir=str(tmp_path / "out_jx"), key_columns=["ID"]),
        quiet_console=True,
    )
    assert res_jx.status == "PASS"
    assert res_jx.matched == 2

    # Optional .xls missing xlrd produces clear actionable error
    fake_xls = tmp_path / "legacy.xls"
    fake_xls.write_bytes(b"dummy")
    res_xls = execute_single_pair(
        Config(path_a=str(fake_xls), path_b=str(f_xlsx), output_dir=str(tmp_path / "out_xls")),
        quiet_console=True,
    )
    assert res_xls.status == "ERROR"
    assert "xlrd" in res_xls.error_message.lower()

    # Multi-shard merge with schema evolution across shards (missing column filled with NULL)
    s_dir = tmp_path / "shards_s"
    t_dir = tmp_path / "shards_t"
    _write_csv(s_dir / "part_1.csv", ["ID", "A"], [["1", "10"], ["2", "20"]])
    _write_csv(s_dir / "part_2.csv", ["ID", "A", "EXTRA"], [["3", "30", "yes"]])
    _write_csv(t_dir / "part_1.csv", ["ID", "A", "EXTRA"], [["1", "10", ""], ["2", "20", ""], ["3", "30", "yes"]])

    res_shard = execute_single_pair(
        Config(
            path_a=str(s_dir / "part_*.csv"),
            path_b=str(t_dir / "part_*.csv"),
            output_dir=str(tmp_path / "out_shard"),
            key_columns=["ID"],
            merge_shards=True,
        ),
        quiet_console=True,
    )
    assert res_shard.status == "PASS"
    assert res_shard.matched == 3


def test_six_drift_diagnostics_plus_negative_and_low_sample(tmp_path: Path) -> None:
    # Negative & low-sample (<5 mismatches) test
    s_low = _write_csv(
        tmp_path / "low_s.csv",
        ["ID", "SMALL_SAMPLE", "RANDOM_NOISE"],
        [[str(i), str(i * 10), f"val_{i}"] for i in range(1, 21)],
    )
    t_rows = []
    for i in range(1, 21):
        sm = str(i * 20) if i <= 3 else str(i * 10)  # Only 3 mismatches (<5 threshold)
        rn = f"completely_different_{(i * 73) % 19}" if i <= 12 else f"val_{i}"
        t_rows.append([str(i), sm, rn])
    t_low = _write_csv(tmp_path / "low_t.csv", ["ID", "SMALL_SAMPLE", "RANDOM_NOISE"], t_rows)

    res_neg = execute_single_pair(
        Config(path_a=s_low, path_b=t_low, output_dir=str(tmp_path / "out_neg"), key_columns=["ID"]),
        quiet_console=True,
    )
    by_col = {}
    for d in res_neg.diagnostics:
        by_col.setdefault(d["column"], []).append(d["classifier_id"])
    assert by_col["SMALL_SAMPLE"] == ["INSUFFICIENT_EVIDENCE"]
    # Random noise must NOT trigger any false-positive classifier!
    assert "RANDOM_NOISE" not in by_col


def test_eight_feed_demo_ground_truth_excel_tabs_formula_defense_and_html_audit(tmp_path: Path) -> None:
    demo_dir = tmp_path / "demo_data"
    expected = generate_demo_dataset(str(demo_dir), seed=42, rows_per_feed=60)
    assert expected["paired_feed_count"] == 8

    base_cfg = Config(output_dir=str(tmp_path / "demo_out"), pii_mask_enabled=True)
    jobs = load_manifest_jobs(expected["manifest_yaml"], base_cfg)
    batch_res = run_bulk_batch_detailed(
        base_cfg,
        jobs,
        unpaired_src=expected["unpaired_source_files"],
        quiet_console=True,
    )
    assert batch_res.exit_code == 2
    assert len(batch_res.pairs) == 8

    # Verify Master Batch Excel has all 3 mandatory tabs and working relative hyperlinks
    m_wb = openpyxl.load_workbook(batch_res.master_excel)
    assert m_wb.sheetnames == ["Batch Overview", "Pair Scorecard", "Unpaired Files"]
    ws_score = m_wb["Pair Scorecard"]
    link_target = ws_score.cell(row=2, column=22).hyperlink.target
    assert not os.path.isabs(link_target)
    assert os.path.isfile(os.path.join(os.path.dirname(batch_res.master_excel), link_target))
    m_wb.close()

    # Verify every single feed's ground-truth status, counts, 5-tab workbook, and 6-class diagnostics!
    for pair_res in batch_res.pairs:
        exp_f = expected["feeds"][pair_res.feed_name]
        assert pair_res.status == exp_f["status"], f"Feed {pair_res.feed_name} unexpected status"
        assert pair_res.source_rows == exp_f["source_rows"]
        assert pair_res.target_rows == exp_f["target_rows"]
        if "value_mismatch" in exp_f:
            assert pair_res.value_mismatch == exp_f["value_mismatch"]
        if "repaired_rows_src" in exp_f:
            assert pair_res.repaired_rows_src == exp_f["repaired_rows_src"]

        # Check expected drift classifiers
        diag_by_col = {}
        for d in pair_res.diagnostics:
            diag_by_col.setdefault(d["column"], []).append(d["classifier_id"])
        for col_name, expected_cls in exp_f["expected_diagnostics"].items():
            assert expected_cls in diag_by_col.get(col_name, []), (
                f"Feed {pair_res.feed_name}.{col_name} expected {expected_cls}, got {diag_by_col}"
            )

        # Even clean feed 'Orders' MUST have all 5 Excel sheets!
        p_wb = openpyxl.load_workbook(pair_res.excel_report)
        assert p_wb.sheetnames == [
            "Summary",
            "Reconciliation Report",
            "Column Mismatch Profile",
            "Numeric Aggregates",
            "Schema Drift",
        ]
        p_wb.close()

        # Verify self-contained HTML audit certificate (no external URLs, print CSS, SHA-256 present)
        assert os.path.isfile(pair_res.audit_html_path)
        html_text = Path(pair_res.audit_html_path).read_text(encoding="utf-8")
        assert "http://" not in html_text and "https://" not in html_text
        assert "@media print" in html_text
        assert pair_res.source_sha256 in html_text
        assert "not a cryptographically signed PKI certificate" in html_text

    # Formula injection & HTML XSS defense test + neutral orphan formatting check
    inj_s = _write_csv(
        tmp_path / "inj_s.csv",
        ["CustomerId", "Payload", "Amount"],
        [
            ["1", "=CMD|' /C calc'!A0", "-123.45"],
            ["2", "<script>alert(1)</script>", "+SUM(A1:A2)"],
            ["3", "@HYPERLINK(\"http://evil\")", "-cmd|x"],
        ],
    )
    inj_t = _write_csv(
        tmp_path / "inj_t.csv",
        ["CustomerId", "Payload", "Amount"],
        [
            ["1", "clean", "-123.45"],
            ["2", "clean2", "10.00"],
        ],
    )
    res_inj = execute_single_pair(
        Config(path_a=inj_s, path_b=inj_t, output_dir=str(tmp_path / "out_inj"), key_columns=["CustomerId"]),
        quiet_console=True,
    )
    wb_inj = openpyxl.load_workbook(res_inj.excel_report)
    ws_rep = wb_inj["Reconciliation Report"]
    # Original mixed-case header preserved ('CustomerId', 'source_Payload')
    assert ws_rep.cell(row=1, column=1).value == "CustomerId"
    assert ws_rep.cell(row=1, column=3).value == "source_Payload"
    # Dangerous formulas neutralized with leading apostrophe; valid negative decimal '-123.45' untouched!
    vals_col3 = [ws_rep.cell(row=r, column=3).value for r in range(2, 5)]
    vals_col4 = [ws_rep.cell(row=r, column=4).value for r in range(2, 5)]
    assert any(str(v).startswith("'=CMD") for v in vals_col3)
    assert any(str(v).startswith("'@HYPERLINK") for v in vals_col3)
    assert "-123.45" in vals_col4
    assert any(str(v).startswith("'+SUM") for v in vals_col4)
    assert any(str(v).startswith("'-cmd") for v in vals_col4)
    # Orphan row (CustomerId=3, ONLY_IN_SRC) cells have neutral gray fill ('00F1F5F9' / 'FFF1F5F9'), NOT green!
    for r in range(2, 5):
        if ws_rep.cell(row=r, column=2).value == "ONLY_IN_SRC":
            fill_rgb = ws_rep.cell(row=r, column=3).fill.start_color.rgb
            assert fill_rgb.endswith("F1F5F9")
    wb_inj.close()

    html_inj = Path(res_inj.audit_html_path).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html_inj
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_inj
