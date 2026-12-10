"""Real-engine API integration tests covering inspect, runs, WebSockets, diffs, artifacts, profiles, comparison, and restart recovery."""
from __future__ import annotations

import csv
import io
import time
from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import AppSettings


def _make_settings(tmp_path: Path) -> AppSettings:
    ws_dir = tmp_path / "workspace"
    data_dir = tmp_path / "data"
    runs_dir = tmp_path / "runs"
    ws_dir.mkdir(parents=True, exist_ok=True)
    return AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws_dir,
        data_root=data_dir,
        runs_root=runs_dir,
    )


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return str(path)


def _wait_for_run_terminal(client: TestClient, run_id: str, timeout_s: float = 30.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(f"/api/runs/{run_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"):
            return body
        time.sleep(0.15)
    raise TimeoutError(f"Run {run_id} did not reach terminal state within {timeout_s}s.")


def test_pii_primary_key_is_masked_in_diff_api_response(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    src = settings.workspace_root / "source.csv"
    tgt = settings.workspace_root / "target.csv"
    raw_email = "contact.private@example.org"
    _write_csv(src, ["CUSTOMER_EMAIL", "NAME"], [[raw_email, "Source name"]])
    _write_csv(tgt, ["CUSTOMER_EMAIL", "NAME"], [[raw_email, "Target name"]])
    app = create_app(settings)

    with TestClient(app) as client:
        create = client.post(
            "/api/runs",
            json={
                "mode": "single",
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {
                    "key_columns": ["CUSTOMER_EMAIL"],
                    "pii_mask_enabled": True,
                    "pii_mask_columns": ["CUSTOMER_EMAIL"],
                },
            },
        )
        assert create.status_code == 202
        run_id = create.json()["run_id"]
        final_run = _wait_for_run_terminal(client, run_id)
        pair_index = final_run["pairs"][0]["index"]
        response = client.get(
            f"/api/runs/{run_id}/pairs/{pair_index}/diffs",
            params={"limit": 10, "status": "VALUE_MISMATCH"},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 1
        assert raw_email not in str(body)
        assert "c***g (len=27)" in str(body)


def test_health_ready_demo_inspect_all_modes_and_full_batch_lifecycle(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Health & Readiness
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["is_loopback_only"] is True
        r = client.get("/api/ready")
        assert r.status_code == 200
        assert r.json()["ready"] is True

        # 2. Generate 8-feed demo
        demo_resp = client.post("/api/demo/generate", json={"seed": 42, "rows_per_feed": 50})
        assert demo_resp.status_code == 200
        demo = demo_resp.json()
        assert demo["paired_feed_count"] == 8

        # 3. Inspect folder batch, single pair, manifest, and shards
        insp_folder = client.post(
            "/api/inspect",
            json={"mode": "folder", "source_path": demo["source_dir"], "target_path": demo["target_dir"]},
        )
        assert insp_folder.status_code == 200
        folder_data = insp_folder.json()
        assert folder_data["auto_paired_count"] == 8
        assert len(folder_data["unpaired_source"]) == 1

        first_prop = folder_data["proposals"][0]
        insp_single = client.post(
            "/api/inspect",
            json={
                "mode": "single",
                "source_path": first_prop["source_path"],
                "target_path": first_prop["target_path"],
            },
        )
        assert insp_single.status_code == 200
        assert len(insp_single.json()["pk_candidates"]) >= 1

        insp_manifest = client.post(
            "/api/inspect",
            json={"mode": "manifest", "manifest_path": demo["manifest_yaml"]},
        )
        assert insp_manifest.status_code == 200
        assert insp_manifest.json()["job_count"] == 8

        shard_s = settings.data_root / "shards_s"
        shard_t = settings.data_root / "shards_t"
        _write_csv(shard_s / "part_1.csv", ["ID", "AMT"], [["1", "10"], ["2", "20"]])
        _write_csv(shard_s / "part_2.csv", ["ID", "AMT"], [["3", "30"]])
        _write_csv(shard_t / "part_1.csv", ["ID", "AMT"], [["1", "10"], ["2", "20"], ["3", "30"]])

        insp_shards = client.post(
            "/api/inspect",
            json={
                "mode": "shards",
                "source_path": str(shard_s / "part_*.csv"),
                "target_path": str(shard_t / "part_*.csv"),
            },
        )
        assert insp_shards.status_code == 200
        assert len(insp_shards.json()["source"]["shards"]) == 2

        # 4. Launch 8-feed manifest run & stream WebSocket events + test reconnect replay
        create_resp = client.post(
            "/api/runs",
            json={
                "name": "Demo 8-Feed UAT Run",
                "mode": "manifest",
                "manifest_path": demo["manifest_yaml"],
                "rules": {"parallel_jobs": 2, "memory_limit": "512MB"},
            },
        )
        assert create_resp.status_code == 202
        run_id = create_resp.json()["run_id"]

        ws_events = []
        with client.websocket_connect(f"/ws/runs/{run_id}?after_seq=0") as ws:
            while True:
                msg = ws.receive_json()
                assert msg["schema_version"] == "2.0"
                ws_events.append(msg)
                st = msg.get("payload", {}).get("status")
                if st in ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"):
                    break
        assert len(ws_events) >= 2

        # Reconnect replay with after_seq=1 replays remaining persisted events cleanly
        with client.websocket_connect(f"/ws/runs/{run_id}?after_seq=1") as ws_replay:
            replayed = ws_replay.receive_json()
            assert replayed["seq"] >= 1

        final_run = _wait_for_run_terminal(client, run_id)
        assert final_run["status"] == "SUCCEEDED"
        assert final_run["outcome"] == "FAIL"
        assert final_run["total_pairs"] == 8
        assert final_run["passed_pairs"] == 1
        assert final_run["failed_pairs"] == 7

        # 5. Diff pagination & filters on Invoices feed
        inv_pair = next(p for p in final_run["pairs"] if p["feed_name"] == "Invoices")
        diffs_p1 = client.get(
            f"/api/runs/{run_id}/pairs/{inv_pair['index']}/diffs",
            params={"limit": 10, "status": "VALUE_MISMATCH", "column": "GROSS_AMOUNT", "failing_columns_only": True},
        )
        assert diffs_p1.status_code == 200
        d_body = diffs_p1.json()
        assert d_body["total"] == 25
        assert len(d_body["rows"]) == 10
        assert d_body["next_cursor"] is not None
        assert list(d_body["rows"][0]["values"].keys()) == ["GROSS_AMOUNT"]

        # 6. Artifact listing & validated downloads (Master Excel, Pair Excel, HTML, Parquet, CSV.GZ)
        arts_resp = client.get(f"/api/runs/{run_id}/artifacts")
        assert arts_resp.status_code == 200
        arts = arts_resp.json()["artifacts"]
        kinds = {a["kind"] for a in arts}
        assert {"master_excel", "pair_excel", "audit_html", "summary_json", "full_diffs_parquet", "full_diffs_csv_gz"} <= kinds

        master_art = next(a for a in arts if a["kind"] == "master_excel")
        dl_xl = client.get(master_art["download_url"])
        assert dl_xl.status_code == 200
        wb = openpyxl.load_workbook(io.BytesIO(dl_xl.content))
        assert wb.sheetnames == ["Batch Overview", "Pair Scorecard", "Unpaired Files"]
        wb.close()


def test_profiles_crud_import_export_concurrent_runs_comparison_cancel_and_restart_recovery(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        # 1. Profiles CRUD + Import/Export + Validation
        bad_prof = client.post(
            "/api/profiles",
            json={"name": "Invalid", "description": "", "rules": {"abs_tol": -1.0}},
        )
        assert bad_prof.status_code == 422

        created = client.post(
            "/api/profiles",
            json={
                "name": "Financial Tolerance Profile",
                "description": "Allows 0.50 rounding variance",
                "rules": {"abs_tol": 0.50, "normalize_dates": True, "dup_mode": "first"},
            },
        )
        assert created.status_code == 201
        pid = created.json()["profile_id"]
        assert created.json()["version"] == 1

        updated = client.put(
            f"/api/profiles/{pid}",
            json={
                "name": "Financial Tolerance Profile v2",
                "description": "Updated tolerance to 1.00",
                "rules": {"abs_tol": 1.00, "normalize_dates": True, "dup_mode": "first"},
            },
        )
        assert updated.status_code == 200
        assert updated.json()["version"] == 2

        exported = client.get(f"/api/profiles/{pid}/export")
        assert exported.status_code == 200
        exp_json = exported.json()
        assert exp_json["format"] == "reconforge_profile"

        imported = client.post("/api/profiles/import", json=exp_json)
        assert imported.status_code == 201
        imp_id = imported.json()["profile_id"]
        assert imp_id != pid

        assert len(client.get("/api/profiles").json()["items"]) == 2
        assert client.delete(f"/api/profiles/{imp_id}").status_code == 200
        assert client.get(f"/api/profiles/{imp_id}").status_code == 404

        # 2. Concurrent runs & Run-vs-Run Discrepancy Comparison (resolved vs remaining keys)
        f_src = _write_csv(
            settings.data_root / "cmp_src.csv",
            ["ID", "AMT"],
            [["K1", "100.00"], ["K2", "200.00"], ["K3", "300.00"]],
        )
        f_tgt = _write_csv(
            settings.data_root / "cmp_tgt.csv",
            ["ID", "AMT"],
            [["K1", "100.40"], ["K2", "250.00"], ["K3", "300.00"]],
        )

        # Launch two runs concurrently: Run A (strict 0 tol -> K1 & K2 fail), Run B (abs_tol=0.50 -> K1 resolved, K2 remains!)
        r_a = client.post(
            "/api/runs",
            json={"name": "Cycle 1 Baseline", "mode": "single", "source_path": f_src, "target_path": f_tgt, "rules": {"key_columns": ["ID"], "abs_tol": 0.0}},
        ).json()["run_id"]
        r_b = client.post(
            "/api/runs",
            json={"name": "Cycle 2 Tuned", "mode": "single", "source_path": f_src, "target_path": f_tgt, "rules": {"key_columns": ["ID"], "abs_tol": 0.5}},
        ).json()["run_id"]

        done_a = _wait_for_run_terminal(client, r_a)
        done_b = _wait_for_run_terminal(client, r_b)
        assert done_a["total_discrepancies"] == 2
        assert done_b["total_discrepancies"] == 1

        cmp_resp = client.get("/api/runs/compare", params={"baseline_run_id": r_a, "candidate_run_id": r_b})
        assert cmp_resp.status_code == 200
        cmp_data = cmp_resp.json()
        assert cmp_data["totals"]["resolved_keys"] == 1
        assert cmp_data["totals"]["remaining_keys"] == 1
        assert cmp_data["totals"]["regressed_keys"] == 0

        # 3. Cancellation endpoint transitions active/queued run safely
        app.state.ctx.db.create_run(
            run_id="run_queued_cancel_test",
            name="Queued Cancel Test",
            mode="single",
            profile_id=None,
            config_snapshot={},
            config_fingerprint="abc",
            engine_version="2.0.0",
            total_pairs=1,
            output_dir=str(settings.runs_root / "run_queued_cancel_test"),
        )
        c_resp = client.post("/api/runs/run_queued_cancel_test/cancel")
        assert c_resp.status_code == 200
        assert c_resp.json()["status"] == "CANCELLED"

        # Simulate stale RUNNING record before server restart
        app.state.ctx.db.create_run(
            run_id="run_crash_simulation",
            name="Crashed Mid-Flight Run",
            mode="single",
            profile_id=None,
            config_snapshot={},
            config_fingerprint="def",
            engine_version="2.0.0",
            total_pairs=1,
            output_dir=str(settings.runs_root / "run_crash_simulation"),
        )
        app.state.ctx.db.transition_run_state("run_crash_simulation", "RUNNING")

    # 4. Restarting application recovers stale RUNNING run as INTERRUPTED!
    app_restarted = create_app(settings)
    with TestClient(app_restarted) as client2:
        rec = client2.get("/api/runs/run_crash_simulation")
        assert rec.status_code == 200
        assert rec.json()["status"] == "INTERRUPTED"
        assert rec.json()["outcome"] == "INTERRUPTED"
