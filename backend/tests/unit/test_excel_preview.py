"""Backend integration & security tests for Pair-Specific Excel Preview endpoint."""
from __future__ import annotations

import csv
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import AppSettings


def _make_settings(tmp_path: Path, **extra) -> AppSettings:
    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    return AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws_dir,
        data_root=tmp_path / "data",
        runs_root=tmp_path / "runs",
        **extra,
    )


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return str(path)


def _wait_terminal(client: TestClient, run_id: str, headers: dict | None = None) -> dict:
    deadline = time.time() + 45.0
    while time.time() < deadline:
        r = client.get(f"/api/runs/{run_id}", headers=headers or {})
        assert r.status_code == 200
        body = r.json()
        if body["status"] in ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"):
            return body
        time.sleep(0.15)
    raise TimeoutError(f"Run {run_id} did not terminate within 45s.")


def _create_12_pair_batch(ws_root: Path) -> list[dict]:
    src_dir = ws_root / "batch12_src"
    tgt_dir = ws_root / "batch12_tgt"
    pairs = []
    for idx in range(1, 13):
        feed = f"FEED_{idx:02d}"
        sp = src_dir / f"{feed}.csv"
        tp = tgt_dir / f"{feed}.csv"
        key_val = f"PK-{idx:02d}-1001"
        src_amt = f"{100 * idx}.00"
        # Odd pairs match 100%, Even pairs (including Pair 8 & Pair 12) inject deliberate mismatch
        tgt_amt = f"{100 * idx + (5.55 if idx % 2 == 0 else 0.0):.2f}"
        _write_csv(
            sp,
            ["RECORD_ID", "FEED_CODE", "AMOUNT"],
            [
                [key_val, feed, src_amt],
                [f"PK-{idx:02d}-1002", feed, f"{200 * idx}.00"],
            ],
        )
        _write_csv(
            tp,
            ["RECORD_ID", "FEED_CODE", "AMOUNT"],
            [
                [key_val, feed, tgt_amt],
                [f"PK-{idx:02d}-1002", feed, f"{200 * idx}.00"],
            ],
        )
        pairs.append(
            {
                "feed_name": feed,
                "source_path": str(sp),
                "target_path": str(tp),
                "included": True,
                "key_override": ["RECORD_ID"],
            }
        )
    return pairs


def test_12_pair_excel_preview_strict_pair_isolation_and_formatting(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    pairs = _create_12_pair_batch(settings.workspace_root)
    app = create_app(settings)

    with TestClient(app) as client:
        create = client.post(
            "/api/runs",
            json={
                "mode": "folder",
                "name": "12-Pair Excel Preview Batch",
                "source_path": str(settings.workspace_root / "batch12_src"),
                "target_path": str(settings.workspace_root / "batch12_tgt"),
                "pair_overrides": pairs,
                "rules": {"key_columns": ["RECORD_ID"]},
            },
        )
        assert create.status_code == 202
        run_id = create.json()["run_id"]
        finished = _wait_terminal(client, run_id)
        assert finished["status"] == "SUCCEEDED"
        assert len(finished["pairs"]) == 12

        seen_artifact_ids = set()
        for pair_idx in range(1, 13):
            res = client.get(f"/api/runs/{run_id}/pairs/{pair_idx}/excel-preview")
            assert res.status_code == 200
            data = res.json()
            expected_feed = f"FEED_{pair_idx:02d}"
            assert data["run_id"] == run_id
            assert data["pair_index"] == pair_idx
            assert data["feed_name"] == expected_feed
            assert expected_feed in data["file_name"]
            assert data["artifact_id"] not in seen_artifact_ids
            seen_artifact_ids.add(data["artifact_id"])

            # Verify workbook sheets & frozen panes
            sheet_names = [s["name"] for s in data["sheets"]]
            assert "Summary" in sheet_names
            assert "Reconciliation Report" in sheet_names
            assert "Column Mismatch Profile" in sheet_names
            assert "Numeric Aggregates" in sheet_names
            assert data["active_sheet"] == "Reconciliation Report"
            assert data["freeze_rows"] >= 1
            assert data["freeze_cols"] >= 1
            assert len(data["col_widths"]) == data["total_cols"]

            # Strictly verify zero cross-pair key leakage
            all_cell_texts = " | ".join(
                c["v"] for row in data["rows"] for c in row["cells"] if c["v"]
            )
            assert f"PK-{pair_idx:02d}-1001" in all_cell_texts
            other_pair = 8 if pair_idx != 8 else 1
            assert f"PK-{other_pair:02d}-1001" not in all_cell_texts

            # Verify header formatting (#1E3A5F dark navy banner) & status highlight fills
            hdr_cells = data["header_rows"][0]["cells"]
            assert any(c["bg"] == "#1E3A5F" and c["bold"] for c in hdr_cells)
            if pair_idx % 2 == 0:
                assert any(c["bg"] == "#FEE2E2" for r in data["rows"] for c in r["cells"])
            else:
                assert any(c["bg"] == "#DCFCE7" for r in data["rows"] for c in r["cells"])

        # Switch sheet to Summary on Pair 8 and verify authentic Summary tab values + download works
        summary_res = client.get(
            f"/api/runs/{run_id}/pairs/8/excel-preview",
            params={"sheet": "Summary"},
        )
        assert summary_res.status_code == 200
        summary_data = summary_res.json()
        assert summary_data["active_sheet"] == "Summary"
        summary_text = " ".join(c["v"] for r in summary_data["rows"] for c in r["cells"])
        assert "FEED_08" in summary_text

        # Test failure/search filtering & pagination on Pair 8
        fail_res = client.get(
            f"/api/runs/{run_id}/pairs/8/excel-preview",
            params={"only_failures": "true", "status": "VALUE_MISMATCH", "search": "PK-08-1001"},
        )
        assert fail_res.status_code == 200
        fail_data = fail_res.json()
        assert fail_data["filtered_body_rows"] == 1
        assert len(fail_data["rows"]) == 1
        assert fail_data["next_offset"] is None

        # Verify original .xlsx download succeeds via preview.download_url
        dl = client.get(summary_data["download_url"])
        assert dl.status_code == 200
        assert dl.content[:2] == b"PK"

        # Non-existent pair returns 404 cleanly
        missing_pair = client.get(f"/api/runs/{run_id}/pairs/99/excel-preview")
        assert missing_pair.status_code == 404

        # Removing Pair 2's xlsx on disk produces clean 404 without breaking Pair 8
        p2_preview = client.get(f"/api/runs/{run_id}/pairs/2/excel-preview").json()
        arts = client.get(f"/api/runs/{run_id}/artifacts").json()["artifacts"]
        p2_art = next(a for a in arts if a["artifact_id"] == p2_preview["artifact_id"])
        disk_matches = list(settings.runs_root.rglob(p2_art["file_name"]))
        assert disk_matches
        os.remove(disk_matches[0])

        p2_missing = client.get(f"/api/runs/{run_id}/pairs/2/excel-preview")
        assert p2_missing.status_code == 404
        assert client.get(f"/api/runs/{run_id}/pairs/8/excel-preview").status_code == 200


def test_excel_preview_enforces_auth_and_allows_viewer(tmp_path: Path) -> None:
    settings = _make_settings(
        tmp_path,
        auth_mode="token",
        auth_token="op-secret-preview-token-0123456789",
        readonly_token="vw-secret-preview-token-0123456789",
    )
    src = settings.workspace_root / "a.csv"
    tgt = settings.workspace_root / "b.csv"
    _write_csv(src, ["ID", "VAL"], [["1", "10"], ["2", "20"]])
    _write_csv(tgt, ["ID", "VAL"], [["1", "10"], ["2", "25"]])

    app = create_app(settings)
    op_hdr = {"Authorization": "Bearer op-secret-preview-token-0123456789"}
    vw_hdr = {"Authorization": "Bearer vw-secret-preview-token-0123456789"}

    with TestClient(app) as client:
        run_resp = client.post(
            "/api/runs",
            headers=op_hdr,
            json={
                "mode": "single",
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert run_resp.status_code == 202
        run_id = run_resp.json()["run_id"]
        _wait_terminal(client, run_id, headers=op_hdr)

        # Unauthenticated rejected
        assert client.get(f"/api/runs/{run_id}/pairs/1/excel-preview").status_code == 401
        # Viewer and Operator permitted
        vw_res = client.get(f"/api/runs/{run_id}/pairs/1/excel-preview", headers=vw_hdr)
        assert vw_res.status_code == 200
        assert vw_res.json()["run_id"] == run_id
