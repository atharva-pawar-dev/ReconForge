"""Regression tests for deterministic extract-UUID/prefix pairing and manual 1-to-1 bulk recovery."""
from __future__ import annotations

import csv
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import AppSettings
from backend.recon_engine.batch import (
    discover_directory_pairs_detailed,
    extract_file_stems,
    normalize_dataset_filename,
    propose_directory_pairs,
)


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def test_real_world_eight_feed_uuid_and_prefix_pairing_suggestions_and_configured_prefix(tmp_path: Path) -> None:
    src_dir = tmp_path / "source"
    tgt_dir = tmp_path / "target"

    feeds = [
        ("CMP_SLS_YSTD_MTD", "aface5e1-d518-4669-b58a-0a349f79ba9b", "d5afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_INV_DAILY_BAL", "b1bce5e1-d518-4669-b58a-0a349f79ba9b", "e2afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_CUST_MASTER", "c2bce5e1-d518-4669-b58a-0a349f79ba9b", "f3afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_GL_JOURNAL_LN", "d3bce5e1-d518-4669-b58a-0a349f79ba9b", "14afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_AP_OPEN_ITEMS", "e4bce5e1-d518-4669-b58a-0a349f79ba9b", "25afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_AR_AGING_SUM", "f5bce5e1-d518-4669-b58a-0a349f79ba9b", "36afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_FX_RATES_EOD", "06bce5e1-d518-4669-b58a-0a349f79ba9b", "47afc944-e229-4ead-ac17-2bc1a0ccdee8"),
        ("CMP_TAX_LEDGER_DTL", "17bce5e1-d518-4669-b58a-0a349f79ba9b", "58afc944-e229-4ead-ac17-2bc1a0ccdee8"),
    ]

    for stem, src_uuid, tgt_uuid in feeds:
        _write_csv(src_dir / f"{stem}_{src_uuid}_20261124_090045.csv", ["ID", "AMT"], [["1", "10.00"]])
        _write_csv(
            tgt_dir / f"McLiveboard_archives_{stem}_{tgt_uuid}_20261124_090127.csv",
            ["ID", "AMT"],
            [["1", "10.00"]],
        )

    # Stem extractor strips timestamp + extract UUID cleanly
    assert extract_file_stems(f"CMP_SLS_YSTD_MTD_{feeds[0][1]}_20261124_090045.csv")[3] == "cmp_sls_ystd_mtd"
    assert (
        extract_file_stems(
            f"McLiveboard_archives_CMP_SLS_YSTD_MTD_{feeds[0][2]}_20261124_090127.csv",
            extra_prefixes=["McLiveboard_archives"],
        )[3]
        == "cmp_sls_ystd_mtd"
    )

    # Without manual custom prefix: Level 2 structural wrapper discovery automatically
    # recognizes the uniform 8/8 'McLiveboard_archives_' folder wrapper with 1-to-1 bijection!
    proposals, orphan_s, orphan_t = propose_directory_pairs(str(src_dir), str(tgt_dir))
    assert len(proposals) == 8
    assert all(p.status == "AUTO_PAIRED" and p.included for p in proposals)
    assert all(p.rule == "STRUCTURAL_FOLDER_WRAPPER" for p in proposals)
    assert all("mcliveboard_archives" in p.removed_prefixes for p in proposals)
    assert all(p.normalized_source_key == p.normalized_target_key for p in proposals)
    assert orphan_s == []
    assert orphan_t == []

    # With custom prefix configured explicitly: deterministic Level 1 Pass 4 AUTO_PAIRED across all 8 feeds!
    auto_props, rem_s, rem_t = propose_directory_pairs(
        str(src_dir), str(tgt_dir), extra_prefixes=["McLiveboard_archives"]
    )
    assert len(auto_props) == 8
    assert all(p.status == "AUTO_PAIRED" and p.included for p in auto_props)
    assert rem_s == []
    assert rem_t == []


def test_folder_inspect_returns_file_lists_for_zero_auto_matches_and_manual_override_runs(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    src_dir = ws_dir / "legacy_drop"
    tgt_dir = ws_dir / "cloud_drop"
    _write_csv(src_dir / "feed_alpha_extract.csv", ["ID", "VAL"], [["1", "100"], ["2", "200"]])
    _write_csv(tgt_dir / "table_zeta_export.csv", ["ID", "VAL"], [["1", "100"], ["2", "250"]])

    app = create_app(
        AppSettings(
            host="127.0.0.1",
            port=8000,
            workspace_root=ws_dir,
            data_root=tmp_path / "data",
            runs_root=tmp_path / "runs",
        )
    )

    with TestClient(app) as client:
        insp = client.post(
            "/api/inspect",
            json={"mode": "folder", "source_path": str(src_dir), "target_path": str(tgt_dir)},
        )
        assert insp.status_code == 200
        body = insp.json()
        assert body["auto_paired_count"] == 0
        assert body["needs_review_count"] == 0
        assert body["proposals"] == []
        assert len(body["source_files"]) == 1
        assert body["source_files"][0]["name"] == "feed_alpha_extract.csv"
        assert len(body["target_files"]) == 1
        assert body["target_files"][0]["name"] == "table_zeta_export.csv"
        assert "manual 1-to-1 selector" in body["diagnostic_summary"].lower()

        # Launching without overrides must still fail closed rather than running ambiguous/empty batches
        bad_run = client.post(
            "/api/runs",
            json={"mode": "folder", "source_path": str(src_dir), "target_path": str(tgt_dir), "rules": {}},
        )
        assert bad_run.status_code == 400

        # Submitting an explicit manual 1-to-1 override executes the batch accurately!
        manual_run = client.post(
            "/api/runs",
            json={
                "name": "Manual Recovery Batch",
                "mode": "folder",
                "source_path": str(src_dir),
                "target_path": str(tgt_dir),
                "pair_overrides": [
                    {
                        "feed_name": "Alpha_Zeta",
                        "source_path": body["source_files"][0]["path"],
                        "target_path": body["target_files"][0]["path"],
                        "included": True,
                        "key_override": ["ID"],
                    }
                ],
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert manual_run.status_code == 202
        run_id = manual_run.json()["run_id"]
        deadline = time.time() + 20
        final = None
        while time.time() < deadline:
            r = client.get(f"/api/runs/{run_id}").json()
            if r["status"] in ("SUCCEEDED", "FAILED"):
                final = r
                break
            time.sleep(0.15)
        assert final is not None and final["status"] == "SUCCEEDED"
        assert final["pairs"][0]["value_mismatch"] == 1


def test_normalization_edge_cases_and_boundary_safety() -> None:
    # Unicode NFKC + case + hyphen/space/dot separator unification + stacked prefixes + timestamps/UUIDs
    assert (
        normalize_dataset_filename("Ｏｒｄｅｒｓ-Line Items 2026-11-24T08-30-29Z.csv").canonical_key
        == "orders_line_items"
    )
    # Stacked default prefixes (SRC_ + APT_)
    stacked = normalize_dataset_filename("src_apt_orders.csv")
    assert stacked.canonical_key == "orders"
    assert stacked.removed_prefixes == ["src", "apt"]

    # Custom multi-word prefix with space/hyphen matching underscore filename at boundary
    custom = normalize_dataset_filename(
        "McLiveboard_archives_CMP_SLS_YSTD_MTD_d67effe2-cefc-44cb-8caf-846dc5404480_20261124_083057.csv",
        extra_prefixes=["McLiveboard archives"],
    )
    assert custom.canonical_key == "cmp_sls_ystd_mtd"
    assert "mcliveboard_archives" in custom.removed_prefixes

    # Configurable AWS / GCP environment aliases only stripped at boundary, NEVER mid-name
    aws_boundary = normalize_dataset_filename(
        "aws_CMP_SLS_20261124_083029.csv", environment_aliases=["aws", "gcp"]
    )
    gcp_boundary = normalize_dataset_filename(
        "CMP_SLS_gcp.csv", environment_aliases=["aws", "gcp"]
    )
    mid_token = normalize_dataset_filename(
        "sales_gcp_summary.csv", environment_aliases=["aws", "gcp"]
    )
    assert aws_boundary.canonical_key == "cmp_sls"
    assert gcp_boundary.canonical_key == "cmp_sls"
    assert mid_token.canonical_key == "sales_gcp_summary"

    # Preserve meaningful numbers/versions (_v2, _2025, table_1)
    assert normalize_dataset_filename("orders_v2.csv").canonical_key == "orders_v2"
    assert normalize_dataset_filename("Legacy_Archive_Audit_2025.csv").canonical_key == "legacy_archive_audit_2025"


def test_comprehensive_matching_scenarios_nested_conflicts_extensions_and_profile_persistence(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    src_dir = ws / "AWS"
    tgt_dir = ws / "gcp"

    # 1-11: Exact, SRC_/TGT_, APT_, custom multiword prefix, AWS/GCP folder+file env aliases,
    # UUIDs, timestamps, case/separators, different extensions (.csv vs .tsv/.parquet/.csv.gz), nested subdirs
    _write_csv(src_dir / "Exact_Match.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(tgt_dir / "exact_match.tsv", ["ID", "V"], [["1", "a"]])

    _write_csv(src_dir / "SRC_Orders-Daily_20261124_083000.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(tgt_dir / "APT_TGT_orders_daily_20261124_083100.csv", ["ID", "V"], [["1", "a"]])

    _write_csv(src_dir / "aws_Customers Detail_c1f2985b-779a-416b-babb-917f9768fb43.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(tgt_dir / "gcp-customers_detail-d67effe2-cefc-44cb-8caf-846dc5404480.csv", ["ID", "V"], [["1", "a"]])

    # Nested directories disambiguating identical basenames deterministically (2025/ledger vs 2026/ledger)
    _write_csv(src_dir / "2025" / "ledger.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(tgt_dir / "2025" / "TGT_ledger.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(src_dir / "2026" / "ledger.csv", ["ID", "V"], [["1", "b"]])
    _write_csv(tgt_dir / "2026" / "TGT_ledger.csv", ["ID", "V"], [["1", "b"]])

    # Ambiguous stem collision (2 source files map to 2 targets -> MUST stay NEEDS_REVIEW, never auto-paired!)
    _write_csv(src_dir / "ambig_report_20261124_010000.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(src_dir / "ambig_report_20261124_020000.csv", ["ID", "V"], [["1", "b"]])
    _write_csv(tgt_dir / "ambig_report_20261124_030000.csv", ["ID", "V"], [["1", "a"]])

    # Missing source / Missing target + Unsupported extension
    _write_csv(src_dir / "only_src_orphan.csv", ["ID", "V"], [["1", "a"]])
    _write_csv(tgt_dir / "only_tgt_orphan.csv", ["ID", "V"], [["1", "a"]])
    (src_dir / "ignore_me.md").write_text("notes", encoding="utf-8")

    det = discover_directory_pairs_detailed(
        str(src_dir),
        str(tgt_dir),
        extra_prefixes=["Prod Archive"],
        environment_aliases=["aws", "gcp"],
    )
    props = det["proposals"]
    auto_map = {p.normalized_source_key: p for p in props if p.status == "AUTO_PAIRED"}
    rev_list = [p for p in props if p.status == "NEEDS_REVIEW"]

    assert "exact_match" in auto_map
    assert "orders_daily" in auto_map
    assert "customers_detail" in auto_map
    # Both 2025/ledger and 2026/ledger matched cleanly by relative dir + canonical key!
    ledger_pairs = [p for p in props if p.status == "AUTO_PAIRED" and p.normalized_source_key == "ledger"]
    assert len(ledger_pairs) == 2
    assert {p.source_rel_path for p in ledger_pairs} == {"2025/ledger.csv", "2026/ledger.csv"}
    assert {p.target_rel_path for p in ledger_pairs} == {"2025/TGT_ledger.csv", "2026/TGT_ledger.csv"}

    # Ambiguous collision stayed NEEDS_REVIEW (not auto-paired) with reason!
    ambig_props = [p for p in rev_list if p.normalized_source_key == "ambig_report"]
    assert len(ambig_props) == 2
    assert all(not p.included and p.rule == "AMBIGUOUS_STEM_COLLISION" for p in ambig_props)

    # Unsupported & orphan diagnostics populated accurately
    assert len(det["unsupported_source"]) == 1
    assert det["unsupported_source"][0]["name"] == "ignore_me.md"
    assert str(src_dir / "only_src_orphan.csv") in det["unmatched_reasons"]
    assert str(tgt_dir / "only_tgt_orphan.csv") in det["unmatched_reasons"]

    # Profile persistence + API inspect round-trip & many-to-one protection
    app = create_app(
        AppSettings(
            host="127.0.0.1",
            port=8000,
            workspace_root=ws,
            data_root=tmp_path / "data",
            runs_root=tmp_path / "runs",
        )
    )
    with TestClient(app) as client:
        prof = client.post(
            "/api/profiles",
            json={
                "name": "AWS_TO_GCP_Profile",
                "description": "Persists prefixes and env aliases",
                "rules": {
                    "pair_prefixes": ["McLiveboard_archives", "PROD_EXT"],
                    "environment_aliases": ["aws", "gcp"],
                },
            },
        )
        assert prof.status_code in (200, 201)
        prof_id = prof.json()["profile_id"]
        profs = client.get("/api/profiles").json()["items"]
        reopened = next(p for p in profs if p["profile_id"] == prof_id)
        assert reopened["rules"]["pair_prefixes"] == ["McLiveboard_archives", "PROD_EXT"]
        assert reopened["rules"]["environment_aliases"] == ["aws", "gcp"]

        # Many-to-one override rejection on /api/runs
        dup_tgt = str(tgt_dir / "exact_match.tsv")
        many_to_one = client.post(
            "/api/runs",
            json={
                "mode": "folder",
                "source_path": str(src_dir),
                "target_path": str(tgt_dir),
                "pair_overrides": [
                    {"feed_name": "P1", "source_path": str(src_dir / "Exact_Match.csv"), "target_path": dup_tgt, "included": True, "key_override": ["ID"]},
                    {"feed_name": "P2", "source_path": str(src_dir / "only_src_orphan.csv"), "target_path": dup_tgt, "included": True, "key_override": ["ID"]},
                ],
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert many_to_one.status_code == 400
