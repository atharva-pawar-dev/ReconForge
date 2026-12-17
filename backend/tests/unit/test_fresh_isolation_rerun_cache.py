"""Comprehensive tests for fresh run execution isolation, input integrity, idempotency,
redo-validation preflight/lineage, concurrency/cancellation isolation, and cache refresh.
"""
from __future__ import annotations

import csv
import os
import sqlite3
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.db import LATEST_SCHEMA_VERSION, MetadataDatabase
from backend.app.main import create_app
from backend.app.settings import AppSettings


def _make_settings(tmp_path: Path, auth_mode: str = "local_loopback", token: str = "") -> AppSettings:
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
        auth_mode=auth_mode,
        auth_token=token or None,
        allowed_hosts=["127.0.0.1", "localhost", "testserver"],
    )


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return path


def _wait_terminal(client: TestClient, run_id: str, headers: dict | None = None, timeout_s: float = 30.0) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(f"/api/runs/{run_id}", headers=headers or {})
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"):
            return body
        time.sleep(0.1)
    raise TimeoutError(f"Run {run_id} did not reach terminal state within {timeout_s}s.")


def test_schema_v4_migration_from_v3_database(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v3.db"
    con = sqlite3.connect(db_path)
    con.executescript(
        """
        CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
        INSERT INTO schema_migrations(version, applied_at) VALUES (3, '2026-01-01T00:00:00Z');
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            mode TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    con.commit()
    con.close()

    db = MetadataDatabase(db_path)
    db.initialize(backup_before_migrate=True)
    assert db.get_schema_version() == LATEST_SCHEMA_VERSION
    assert (tmp_path / "legacy_v3.db.pre_v3_to_v4.bak").is_file()
    assert LATEST_SCHEMA_VERSION >= 4
    cols = {
        row[1]
        for row in sqlite3.connect(db_path).execute("PRAGMA table_info(runs)").fetchall()
    }
    assert {"rerun_of_run_id", "idempotency_key", "input_manifest_json"}.issubset(cols)


def test_fresh_execution_isolation_idempotency_and_modified_input(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    src = _write_csv(
        settings.workspace_root / "src.csv",
        ["ID", "AMT"],
        [["1", "100"], ["2", "200"]],
    )
    tgt = _write_csv(
        settings.workspace_root / "tgt.csv",
        ["ID", "AMT"],
        [["1", "100"], ["2", "250"]],
    )
    app = create_app(settings)

    with TestClient(app) as client:
        idem = f"key-{uuid.uuid4().hex}"
        r1_resp = client.post(
            "/api/runs",
            headers={"X-Idempotency-Key": idem},
            json={
                "name": "Isolation Run 1",
                "mode": "single",
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert r1_resp.status_code == 202
        run_a_id = r1_resp.json()["run_id"]

        # Duplicate click with identical X-Idempotency-Key returns same run cleanly (HTTP 200)
        dup_resp = client.post(
            "/api/runs",
            headers={"X-Idempotency-Key": idem},
            json={
                "name": "Isolation Run 1",
                "mode": "single",
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert dup_resp.status_code == 200
        assert dup_resp.json()["run_id"] == run_a_id

        run_a = _wait_terminal(client, run_a_id)
        assert run_a["status"] == "SUCCEEDED"
        assert run_a["matched_records"] == 1
        assert run_a["total_discrepancies"] == 1
        assert len(run_a["input_manifest"]["files"]) == 2
        sha_a = {f["name"]: f["sha256"] for f in run_a["input_manifest"]["files"]}

        # Mutate target CSV so all rows match now
        _write_csv(tgt, ["ID", "AMT"], [["1", "100"], ["2", "200"]])

        # Deliberate new submission (distinct idempotency key) must recompute from updated disk files
        r2_resp = client.post(
            "/api/runs",
            headers={"X-Idempotency-Key": f"key-{uuid.uuid4().hex}"},
            json={
                "name": "Isolation Run 2",
                "mode": "single",
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert r2_resp.status_code == 202
        run_b_id = r2_resp.json()["run_id"]
        assert run_b_id != run_a_id

        run_b = _wait_terminal(client, run_b_id)
        assert run_b["status"] == "SUCCEEDED"
        assert run_b["matched_records"] == 2
        assert run_b["total_discrepancies"] == 0
        sha_b = {f["name"]: f["sha256"] for f in run_b["input_manifest"]["files"]}
        assert sha_b["tgt.csv"] != sha_a["tgt.csv"]

        # Original Run A remains completely immutable and retains its original artifacts
        run_a_again = client.get(f"/api/runs/{run_a_id}").json()
        assert run_a_again["matched_records"] == 1
        assert run_a_again["total_discrepancies"] == 1
        assert (settings.runs_root / run_a_id).exists()
        assert (settings.runs_root / run_b_id).exists()


def test_mid_execution_input_modification_is_detected_and_fails_run(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    src = _write_csv(settings.workspace_root / "src.csv", ["ID", "AMT"], [["1", "100"]])
    tgt = _write_csv(settings.workspace_root / "tgt.csv", ["ID", "AMT"], [["1", "100"]])
    app = create_app(settings)

    from backend.app.services.run_service import RunService

    orig_verify = RunService._verify_input_manifest_unchanged

    def _mutate_before_verify(self, pre_manifest):
        _write_csv(tgt, ["ID", "AMT"], [["1", "999"]])
        return orig_verify(self, pre_manifest)

    with TestClient(app) as client:
        with patch.object(RunService, "_verify_input_manifest_unchanged", new=_mutate_before_verify):
            resp = client.post(
                "/api/runs",
                json={
                    "name": "Mutated Mid Run",
                    "mode": "single",
                    "source_path": str(src),
                    "target_path": str(tgt),
                    "rules": {"key_columns": ["ID"]},
                },
            )
            assert resp.status_code == 202
            run_data = _wait_terminal(client, resp.json()["run_id"])
            assert run_data["status"] == "FAILED"
            assert run_data["outcome"] == "ERROR"
            assert "modified during" in (run_data.get("error_message") or "").lower()
            assert run_data["summary"]["input_integrity_verified"] is False
            assert run_data["input_manifest"]["verified_unchanged"] is False


def test_rerun_preflight_changes_lineage_and_frozen_rules(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    src_dir = settings.workspace_root / "folder_src"
    tgt_dir = settings.workspace_root / "folder_tgt"
    _write_csv(src_dir / "orders.csv", ["ID", "AMT"], [["1", "10.00"]])
    _write_csv(tgt_dir / "orders.csv", ["ID", "AMT"], [["1", "10.00"]])
    app = create_app(settings)

    with TestClient(app) as client:
        # Run A using abs_tol 0.5
        create_resp = client.post(
            "/api/runs",
            json={
                "name": "Folder Baseline",
                "mode": "folder",
                "source_path": str(src_dir),
                "target_path": str(tgt_dir),
                "rules": {"abs_tol": 0.5},
            },
        )
        assert create_resp.status_code == 202
        run_a_id = create_resp.json()["run_id"]
        run_a = _wait_terminal(client, run_a_id)
        assert run_a["status"] == "SUCCEEDED"

        # 1) Unchanged preflight
        pf_same = client.get(f"/api/runs/{run_a_id}/rerun-preflight")
        assert pf_same.status_code == 200
        pf_same_body = pf_same.json()
        assert pf_same_body["can_start_directly"] is True
        assert pf_same_body["inputs_changed"] is False
        assert pf_same_body["changes"]["modified_inputs"] == []

        # 2) Modify existing input file content only -> direct rerun still allowed with modified notice
        _write_csv(tgt_dir / "orders.csv", ["ID", "AMT"], [["1", "10.25"]])
        pf_mod = client.get(f"/api/runs/{run_a_id}/rerun-preflight").json()
        assert pf_mod["inputs_changed"] is True
        assert "orders.csv" in pf_mod["changes"]["modified_inputs"]
        assert pf_mod["can_start_directly"] is True

        # Execute direct rerun with frozen snapshot rules (abs_tol=0.5)
        rerun_resp = client.post(
            f"/api/runs/{run_a_id}/rerun",
            json={"idempotency_key": f"rerun-{uuid.uuid4().hex}"},
        )
        assert rerun_resp.status_code == 202
        run_b_id = rerun_resp.json()["run_id"]
        assert run_b_id != run_a_id
        run_b = _wait_terminal(client, run_b_id)
        assert run_b["status"] == "SUCCEEDED"
        assert run_b["rerun_of_run_id"] == run_a_id
        # abs_tol 0.5 came from frozen config, so 10.00 vs 10.25 matches
        assert run_b["total_pairs"] == 1
        assert run_b["matched_records"] == 1

        # 3) Add a new pair inside the folder -> preflight flags pairing_changed & requires_review=True
        _write_csv(src_dir / "customers.csv", ["ID", "NAME"], [["C1", "Alice"]])
        _write_csv(tgt_dir / "customers.csv", ["ID", "NAME"], [["C1", "Alice"]])
        pf_added = client.get(f"/api/runs/{run_a_id}/rerun-preflight").json()
        assert pf_added["pairing_changed"] is True
        assert pf_added["requires_review"] is True
        assert pf_added["can_start_directly"] is False
        assert len(pf_added["discovered_proposals"]) == 2
        # Direct rerun without pair_overrides rejects cleanly with 400
        assert client.post(f"/api/runs/{run_a_id}/rerun", json={}).status_code == 400

        # Passing reviewed pair_overrides from discovered_proposals succeeds & links lineage
        reviewed_overrides = [
            {
                "feed_name": p["feed_name"],
                "source_path": p["source_path"],
                "target_path": p["target_path"],
                "included": True,
                "key_override": p.get("key_override") or [],
            }
            for p in pf_added["discovered_proposals"]
        ]
        run_c_resp = client.post(
            f"/api/runs/{run_a_id}/rerun",
            json={"pair_overrides": reviewed_overrides, "idempotency_key": f"rerun-{uuid.uuid4().hex}"},
        )
        assert run_c_resp.status_code == 202
        run_c = _wait_terminal(client, run_c_resp.json()["run_id"])
        assert run_c["total_pairs"] == 2
        assert run_c["matched_records"] == 2

        # Parent run lists child_reruns
        parent_now = client.get(f"/api/runs/{run_a_id}").json()
        child_ids = {c["run_id"] for c in parent_now["child_reruns"]}
        assert run_b_id in child_ids and run_c["run_id"] in child_ids

        # 4) Missing input file blocks direct rerun cleanly
        (tgt_dir / "orders.csv").unlink()
        (src_dir / "orders.csv").unlink()
        (tgt_dir / "customers.csv").unlink()
        (src_dir / "customers.csv").unlink()
        pf_missing = client.get(f"/api/runs/{run_a_id}/rerun-preflight").json()
        assert pf_missing["can_start_directly"] is False
        assert pf_missing["blockers"]

        blocked_exec = client.post(f"/api/runs/{run_a_id}/rerun", json={})
        assert blocked_exec.status_code == 400


def test_concurrent_runs_and_cancellation_isolation(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    src1 = _write_csv(
        settings.workspace_root / "s1.csv",
        ["ID", "V"],
        [[str(i), str(i * 2)] for i in range(1, 50)],
    )
    tgt1 = _write_csv(
        settings.workspace_root / "t1.csv",
        ["ID", "V"],
        [[str(i), str(i * 2)] for i in range(1, 50)],
    )
    src2 = _write_csv(
        settings.workspace_root / "s2.csv",
        ["ID", "V"],
        [[str(i), str(i * 3)] for i in range(1, 20)],
    )
    tgt2 = _write_csv(
        settings.workspace_root / "t2.csv",
        ["ID", "V"],
        [[str(i), str(i * 3 + 1)] for i in range(1, 20)],
    )
    app = create_app(settings)

    with TestClient(app) as client:
        r1 = client.post(
            "/api/runs",
            json={
                "name": "Concurrent Cancel",
                "mode": "single",
                "source_path": str(src1),
                "target_path": str(tgt1),
                "rules": {"key_columns": ["ID"]},
            },
        )
        r2 = client.post(
            "/api/runs",
            json={
                "name": "Concurrent Healthy",
                "mode": "single",
                "source_path": str(src2),
                "target_path": str(tgt2),
                "rules": {"key_columns": ["ID"]},
            },
        )
        id1 = r1.json()["run_id"]
        id2 = r2.json()["run_id"]
        client.post(f"/api/runs/{id1}/cancel")

        t1 = _wait_terminal(client, id1)
        t2 = _wait_terminal(client, id2)
        assert t1["status"] in ("CANCELLED", "SUCCEEDED")
        assert t2["status"] == "SUCCEEDED"
        assert t2["total_discrepancies"] == 19
        arts = client.get(f"/api/runs/{id2}/artifacts").json()["artifacts"]
        xlsx = next((a for a in arts if a["file_name"].endswith(".xlsx")), None)
        assert xlsx is not None


def test_refresh_cache_headers_auth_and_persistence_preservation(tmp_path: Path) -> None:
    op_token = "operator-secret-token-0123456789abcdef"
    settings = _make_settings(tmp_path, auth_mode="token", token=op_token)
    src = _write_csv(settings.workspace_root / "s.csv", ["ID", "V"], [["1", "a"]])
    tgt = _write_csv(settings.workspace_root / "t.csv", ["ID", "V"], [["1", "b"]])

    stale_dir = Path(tempfile.gettempdir()) / f"rf_spill_test_{uuid.uuid4().hex[:8]}"
    fresh_dir = Path(tempfile.gettempdir()) / f"rf_spill_fresh_{uuid.uuid4().hex[:8]}"
    stale_dir.mkdir(parents=True, exist_ok=True)
    fresh_dir.mkdir(parents=True, exist_ok=True)
    old_ts = time.time() - 10800
    os.utime(stale_dir, (old_ts, old_ts))

    app = create_app(settings)
    op_hdrs = {"Authorization": f"Bearer {op_token}"}
    try:
        with TestClient(app) as client:
            unauth = client.post("/api/system/refresh-cache")
            assert unauth.status_code == 401

            prof = client.post(
                "/api/profiles",
                headers=op_hdrs,
                json={"name": "KeepMe", "description": "Persisted rule profile", "rules": {"abs_tol": 0.1}},
            )
            assert prof.status_code == 201
            prof_id = prof.json()["profile_id"]

            run_resp = client.post(
                "/api/runs",
                headers=op_hdrs,
                json={
                    "name": "KeepMyHistory",
                    "mode": "single",
                    "source_path": str(src),
                    "target_path": str(tgt),
                    "rules": {"key_columns": ["ID"]},
                },
            )
            assert run_resp.status_code == 202
            run_id = run_resp.json()["run_id"]
            _wait_terminal(client, run_id, headers=op_hdrs)

            ref = client.post("/api/system/refresh-cache", headers=op_hdrs)
            assert ref.status_code == 200
            cc = ref.headers.get("cache-control", "").lower()
            assert "no-store" in cc and "no-cache" in cc and "must-revalidate" in cc
            assert ref.headers.get("pragma", "").lower() == "no-cache"
            body = ref.json()
            assert body["status"] == "ok"
            assert body["backend_derived_caches"] == []
            assert body["stale_temp_dirs_cleaned"] >= 1
            assert not stale_dir.exists()
            assert fresh_dir.exists()

            # Persistence stores & user files must remain untouched
            assert src.exists() and tgt.exists()
            assert client.get(f"/api/runs/{run_id}", headers=op_hdrs).status_code == 200
            profs = client.get("/api/profiles", headers=op_hdrs).json()["items"]
            assert any(p["profile_id"] == prof_id for p in profs)
    finally:
        for d in (stale_dir, fresh_dir):
            if d.exists():
                for child in d.iterdir():
                    child.unlink(missing_ok=True)
                d.rmdir()


def test_input_summary_availability_and_path_redaction_on_get_run(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    src = _write_csv(settings.workspace_root / "src_live.csv", ["ID", "AMT"], [["1", "10"]])
    tgt = _write_csv(settings.workspace_root / "tgt_live.csv", ["ID", "AMT"], [["1", "10"]])
    app = create_app(settings)

    with TestClient(app) as client:
        resp = client.post(
            "/api/runs",
            json={"name": "Availability Test", "mode": "single", "source_path": str(src), "target_path": str(tgt)},
        )
        assert resp.status_code == 202
        run_id = resp.json()["run_id"]
        done = _wait_terminal(client, run_id)
        assert done["status"] == "SUCCEEDED"

        files = done["input_manifest"]["files"]
        assert len(files) == 2
        for f in files:
            assert "path_key" not in f
            assert f["currently_available"] is True
            assert f["file_format"] == "CSV"

        # Remove target input file after run completes -> recorded metadata stays intact, currently_available=False
        tgt.unlink()
        after_unlink = client.get(f"/api/runs/{run_id}").json()
        by_name = {f["name"]: f for f in after_unlink["input_manifest"]["files"]}
        assert by_name["src_live.csv"]["currently_available"] is True
        assert by_name["tgt_live.csv"]["currently_available"] is False
        assert by_name["tgt_live.csv"]["size_bytes"] > 0
        assert len(by_name["tgt_live.csv"]["sha256"]) == 64
        assert after_unlink["matched_records"] == 1
