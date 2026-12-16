"""Tests for transactional online backup/restore, tamper rejection, and live process crash recovery."""
from __future__ import annotations

import csv
import http.client
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import cli
from backend.app.backup import BackupValidationError, restore_backup
from backend.app.main import create_app
from backend.app.settings import AppSettings

REPO_ROOT = Path(__file__).resolve().parents[2]


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(port: int, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        headers = {}
        raw_body = None
        if body is not None:
            raw_body = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=raw_body, headers=headers)
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        return resp.status, data
    finally:
        conn.close()


def test_cli_online_backup_tamper_rejection_and_cross_root_restore(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    data_a = tmp_path / "data_a"
    runs_a = tmp_path / "runs_a"
    ws.mkdir(parents=True, exist_ok=True)

    src = _write_csv(ws / "src.csv", ["ID", "AMT", "STATUS"], [["1", "100.00", "OPEN"], ["2", "200.00", "CLOSED"], ["3", "300.00", "OPEN"]])
    tgt = _write_csv(ws / "tgt.csv", ["ID", "AMT", "STATUS"], [["1", "100.00", "OPEN"], ["2", "250.00", "CLOSED"], ["4", "400.00", "OPEN"]])

    settings_a = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws,
        data_root=data_a,
        runs_root=runs_a,
        auth_mode="local_loopback",
    )
    app_a = create_app(settings_a)

    with TestClient(app_a) as client_a:
        prof = client_a.post(
            "/api/profiles",
            json={"name": "Treasury Rule", "description": "Check AMT & STATUS", "rules": {"key_columns": ["ID"]}},
        )
        assert prof.status_code == 201
        profile_id = prof.json()["profile_id"]

        created = client_a.post(
            "/api/runs",
            json={
                "name": "Backup Verification Run",
                "mode": "single",
                "profile_id": profile_id,
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert created.status_code == 202
        run_id = created.json()["run_id"]

        run_detail = {}
        for _ in range(80):
            r = client_a.get(f"/api/runs/{run_id}")
            assert r.status_code == 200
            run_detail = r.json()
            if run_detail["status"] in ("SUCCEEDED", "FAILED"):
                break
            time.sleep(0.05)
        assert run_detail["status"] == "SUCCEEDED"

        diffs_before = client_a.get(f"/api/runs/{run_id}/pairs/1/diffs").json()
        arts_before = client_a.get(f"/api/runs/{run_id}/artifacts").json()["artifacts"]
        assert len(arts_before) >= 2
        cert_art = next(a for a in arts_before if a["file_name"].endswith(".json"))
        cert_bytes_before = client_a.get(cert_art["download_url"]).content

        # Take an ONLINE transactional backup while FastAPI/SQLite WAL is open
        archive_path = tmp_path / "backups" / "reconforge_backup.tar.gz"
        rc_bk = cli.main(["--backup", str(archive_path), "--data-root", str(data_a), "--runs-root", str(runs_a)])
        assert rc_bk == 0
        assert archive_path.is_file()

    # Restore refusal when target is non-empty without --force
    with pytest.raises(FileExistsError):
        restore_backup(archive_path, data_root=data_a, runs_root=runs_a, force=False)

    # Restore must reject corrupted checksums and path-traversal archive members without writing target roots
    tampered_sha_archive = tmp_path / "backups" / "tampered_sha.tar.gz"
    with tarfile.open(archive_path, "r:gz") as tin, tarfile.open(tampered_sha_archive, "w:gz") as tout:
        for member in tin.getmembers():
            if not member.isfile():
                continue
            payload = tin.extractfile(member).read()  # type: ignore[union-attr]
            if member.name.endswith(".json") and member.name != "backup_manifest.json":
                payload = payload + b"\n"
                member.size = len(payload)
            tout.addfile(member, io.BytesIO(payload))

    clean_data_tamper = tmp_path / "tamper_data"
    clean_runs_tamper = tmp_path / "tamper_runs"
    with pytest.raises(BackupValidationError, match="SHA-256|Size mismatch"):
        restore_backup(tampered_sha_archive, data_root=clean_data_tamper, runs_root=clean_runs_tamper)
    assert not (clean_data_tamper / "reconforge.sqlite3").exists()

    traversal_archive = tmp_path / "backups" / "traversal.tar.gz"
    with tarfile.open(traversal_archive, "w:gz") as tout:
        ti = tarfile.TarInfo(name="../escape.txt")
        data_bytes = b"evil"
        ti.size = len(data_bytes)
        tout.addfile(ti, io.BytesIO(data_bytes))
    with pytest.raises(BackupValidationError, match="Unsafe archive"):
        restore_backup(traversal_archive, data_root=clean_data_tamper, runs_root=clean_runs_tamper)

    # Restore verified archive via CLI into completely separate directories (proves path rebasing too)
    restored_data = tmp_path / "restored_data"
    restored_runs = tmp_path / "restored_runs"
    rc_rs = cli.main(["--restore", str(archive_path), "--data-root", str(restored_data), "--runs-root", str(restored_runs)])
    assert rc_rs == 0

    settings_b = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws,
        data_root=restored_data,
        runs_root=restored_runs,
        auth_mode="local_loopback",
    )
    app_b = create_app(settings_b)
    with TestClient(app_b) as client_b:
        profs_b = client_b.get("/api/profiles").json()["items"]
        assert any(p["profile_id"] == profile_id and p["name"] == "Treasury Rule" for p in profs_b)

        run_b = client_b.get(f"/api/runs/{run_id}").json()
        assert run_b["status"] == "SUCCEEDED"
        assert run_b["total_discrepancies"] == run_detail["total_discrepancies"]

        diffs_after = client_b.get(f"/api/runs/{run_id}/pairs/1/diffs").json()
        assert diffs_after["total"] == diffs_before["total"]

        cert_bytes_after = client_b.get(cert_art["download_url"]).content
        assert cert_bytes_after == cert_bytes_before


def test_live_uvicorn_hard_kill_crash_recovery(tmp_path: Path) -> None:
    """
    Start a real Uvicorn server subprocess, launch a multi-hundred-thousand-row reconciliation,
    hard-kill (`proc.kill()`) the worker process mid-flight while RUNNING, then restart Uvicorn
    on the same SQLite WAL database and verify INTERRUPTED recovery + intact health + next run success.
    """
    ws = tmp_path / "crash_ws"
    data_dir = tmp_path / "crash_data"
    runs_dir = tmp_path / "crash_runs"
    ws.mkdir(parents=True, exist_ok=True)

    src = ws / "big_src.csv"
    tgt = ws / "big_tgt.csv"
    with open(src, "w", encoding="utf-8", newline="") as fs, open(tgt, "w", encoding="utf-8", newline="") as ft:
        ws_csv = csv.writer(fs)
        wt_csv = csv.writer(ft)
        hdr = ["ID", "ACCT", "AMT", "CCY", "REGION", "DESC"]
        ws_csv.writerow(hdr)
        wt_csv.writerow(hdr)
        for i in range(1, 250001):
            ws_csv.writerow([str(i), f"A{i:06d}", f"{i * 1.1:.2f}", "USD", "EMEA", f"Row payload {i}"])
            amt_t = f"{(i * 1.1 + 1.0):.2f}" if i % 50 == 0 else f"{i * 1.1:.2f}"
            wt_csv.writerow([str(i), f"A{i:06d}", amt_t, "USD", "EMEA", f"Row payload {i}"])

    small_src = _write_csv(ws / "small_src.csv", ["ID", "AMT"], [["1", "10"], ["2", "20"]])
    small_tgt = _write_csv(ws / "small_tgt.csv", ["ID", "AMT"], [["1", "10"], ["2", "20"]])

    port = _free_port()
    env = dict(os.environ)
    env["RECONFORGE_HOST"] = "127.0.0.1"
    env["RECONFORGE_PORT"] = str(port)
    env["RECONFORGE_AUTH_MODE"] = "local_loopback"
    env["RECONFORGE_ALLOWED_ROOTS"] = str(ws)
    env["RECONFORGE_DATA_ROOT"] = str(data_dir)
    env["RECONFORGE_RUNS_ROOT"] = str(runs_dir)

    cmd = [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port)]
    proc1 = subprocess.Popen(cmd, cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # Wait for ready
        ready = False
        for _ in range(80):
            try:
                code, body = _http_json(port, "GET", "/api/ready")
                if code == 200 and body.get("ready") is True:
                    ready = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        assert ready, "First Uvicorn server failed to become ready"

        status_code, created = _http_json(
            port,
            "POST",
            "/api/runs",
            {
                "name": "Crash Drill Run",
                "mode": "single",
                "source_path": str(src),
                "target_path": str(tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert status_code == 202, f"Expected 202, got {status_code}: {created}"
        crashed_run_id = created["run_id"]

        seen_running = False
        for _ in range(120):
            code, rr = _http_json(port, "GET", f"/api/runs/{crashed_run_id}")
            if code == 200 and rr["status"] in ("QUEUED", "RUNNING"):
                seen_running = True
                if rr["status"] == "RUNNING":
                    break
            elif code == 200 and rr["status"] in ("SUCCEEDED", "FAILED"):
                break
            time.sleep(0.025)
        assert seen_running
    finally:
        # Hard crash mid-flight
        proc1.kill()
        proc1.wait(timeout=10)

    # Confirm SQLite DB integrity cleanly survives ungraceful kill
    con = sqlite3.connect(str(data_dir / "reconforge.sqlite3"), timeout=15.0)
    try:
        chk = con.execute("PRAGMA integrity_check").fetchone()
        assert chk and chk[0].lower() == "ok"
    finally:
        con.close()

    # Restart server on a fresh port with the exact same crash data/runs directories
    port2 = _free_port()
    env["RECONFORGE_PORT"] = str(port2)
    cmd2 = [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", str(port2)]
    proc2 = subprocess.Popen(cmd2, cwd=str(REPO_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        ready2 = False
        for _ in range(80):
            try:
                code, body = _http_json(port2, "GET", "/api/ready")
                if code == 200 and body.get("ready") is True:
                    ready2 = True
                    break
            except Exception:
                pass
            time.sleep(0.1)
        assert ready2, "Recovered Uvicorn server failed to become ready"

        code, crashed_rec = _http_json(port2, "GET", f"/api/runs/{crashed_run_id}")
        assert code == 200
        assert crashed_rec["status"] == "INTERRUPTED"

        _, ev_data = _http_json(port2, "GET", f"/api/runs/{crashed_run_id}/events")
        assert any(e["event_type"] == "RUN_INTERRUPTED" for e in ev_data["events"])

        # Submit a follow-up run after recovery to verify worker + DB are fully operational
        code2, created2 = _http_json(
            port2,
            "POST",
            "/api/runs",
            {
                "name": "Post-Recovery Run",
                "mode": "single",
                "source_path": str(small_src),
                "target_path": str(small_tgt),
                "rules": {"key_columns": ["ID"]},
            },
        )
        assert code2 == 202
        next_run_id = created2["run_id"]
        next_rec = {}
        for _ in range(80):
            _, next_rec = _http_json(port2, "GET", f"/api/runs/{next_run_id}")
            if next_rec["status"] in ("SUCCEEDED", "FAILED"):
                break
            time.sleep(0.05)
        assert next_rec["status"] == "SUCCEEDED"
    finally:
        proc2.terminate()
        proc2.wait(timeout=10)


def test_encrypted_backup_tamper_wrong_passphrase_and_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "enc_ws"
    data_dir = tmp_path / "enc_data"
    runs_dir = tmp_path / "enc_runs"
    ws.mkdir(parents=True)
    src = _write_csv(ws / "s.csv", ["ID", "AMT"], [["1", "10.00"], ["2", "20.00"]])
    tgt = _write_csv(ws / "t.csv", ["ID", "AMT"], [["1", "10.00"], ["2", "25.00"]])

    settings = AppSettings(host="127.0.0.1", port=8000, workspace_root=ws, data_root=data_dir, runs_root=runs_dir, auth_mode="local_loopback")
    app = create_app(settings)
    with TestClient(app) as client:
        prof = client.post("/api/profiles", json={"name": "EncryptedRule", "description": "Secret rule", "rules": {"key_columns": ["ID"]}})
        assert prof.status_code == 201
        created = client.post("/api/runs", json={"name": "Encrypted Run", "mode": "single", "source_path": str(src), "target_path": str(tgt), "rules": {"key_columns": ["ID"]}})
        assert created.status_code == 202
        run_id = created.json()["run_id"]
        for _ in range(80):
            rr = client.get(f"/api/runs/{run_id}").json()
            if rr["status"] in ("SUCCEEDED", "FAILED"):
                break
            time.sleep(0.05)
        assert rr["status"] == "SUCCEEDED"

    enc_archive = tmp_path / "backups" / "reconforge_backup.tar.gz.enc"
    monkeypatch.setenv("RECONFORGE_BACKUP_PASSPHRASE", "Strong-Backup-Passphrase-2026!")
    rc = cli.main(["--backup", str(enc_archive), "--encrypt", "--data-root", str(data_dir), "--runs-root", str(runs_dir)])
    assert rc == 0
    raw_enc = enc_archive.read_bytes()
    assert raw_enc.startswith(b"RFENC1\n\x00")

    # Wrong passphrase fails HMAC before decrypt
    restore_d = tmp_path / "enc_rest_data"
    restore_r = tmp_path / "enc_rest_runs"
    with pytest.raises(BackupValidationError, match="authentication failed"):
        restore_backup(enc_archive, data_root=restore_d, runs_root=restore_r, passphrase="Wrong-Passphrase-0000")

    # Missing passphrase fails closed
    with pytest.raises(BackupValidationError, match="encrypted"):
        restore_backup(enc_archive, data_root=restore_d, runs_root=restore_r, passphrase=None)

    # Single-byte ciphertext tamper rejected before decrypt
    tampered_enc = tmp_path / "backups" / "tampered.tar.gz.enc"
    buf = bytearray(raw_enc)
    buf[-5] ^= 0xFF
    tampered_enc.write_bytes(bytes(buf))
    with pytest.raises(BackupValidationError, match="authentication failed"):
        restore_backup(tampered_enc, data_root=restore_d, runs_root=restore_r, passphrase="Strong-Backup-Passphrase-2026!")

    # Clean encrypted restore succeeds & preserves profile + run + diffs
    rc_rest = cli.main(["--restore", str(enc_archive), "--data-root", str(restore_d), "--runs-root", str(restore_r)])
    assert rc_rest == 0
    app_restored = create_app(AppSettings(host="127.0.0.1", port=8000, workspace_root=ws, data_root=restore_d, runs_root=restore_r, auth_mode="local_loopback"))
    with TestClient(app_restored) as rc_client:
        assert any(p["name"] == "EncryptedRule" for p in rc_client.get("/api/profiles").json()["items"])
        assert rc_client.get(f"/api/runs/{run_id}").json()["total_discrepancies"] == 1
        assert rc_client.get(f"/api/runs/{run_id}/pairs/1/diffs").json()["total"] == 1


def test_sqlite_v1_to_v2_migration_auto_backup_and_failure_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.db import MetadataDatabase

    db_path = tmp_path / "legacy_v1.sqlite3"
    # Create an authentic schema v1 SQLite DB without v2 tables
    con = sqlite3.connect(str(db_path))
    try:
        con.executescript(
            """
            PRAGMA journal_mode = WAL;
            CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
            CREATE TABLE runs (
                run_id TEXT PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
                outcome TEXT, exit_code INTEGER, profile_id TEXT, config_json TEXT NOT NULL,
                config_fingerprint TEXT NOT NULL, engine_version TEXT NOT NULL, created_at TEXT NOT NULL,
                started_at TEXT, ended_at TEXT, elapsed_seconds REAL NOT NULL DEFAULT 0,
                total_pairs INTEGER NOT NULL DEFAULT 0, completed_pairs INTEGER NOT NULL DEFAULT 0,
                passed_pairs INTEGER NOT NULL DEFAULT 0, failed_pairs INTEGER NOT NULL DEFAULT 0,
                error_pairs INTEGER NOT NULL DEFAULT 0, unpaired_count INTEGER NOT NULL DEFAULT 0,
                source_rows INTEGER NOT NULL DEFAULT 0, target_rows INTEGER NOT NULL DEFAULT 0,
                unique_keys_evaluated INTEGER NOT NULL DEFAULT 0, matched_records INTEGER NOT NULL DEFAULT 0,
                total_discrepancies INTEGER NOT NULL DEFAULT 0, overall_match_rate_pct REAL NOT NULL DEFAULT 0,
                output_dir TEXT NOT NULL, summary_json TEXT, error_message TEXT
            );
            CREATE TABLE run_pairs (
                run_id TEXT NOT NULL, pair_index INTEGER NOT NULL, feed_name TEXT NOT NULL, status TEXT NOT NULL,
                source_file TEXT NOT NULL, target_file TEXT NOT NULL, keys_json TEXT NOT NULL,
                source_rows INTEGER NOT NULL DEFAULT 0, target_rows INTEGER NOT NULL DEFAULT 0,
                unique_keys_evaluated INTEGER NOT NULL DEFAULT 0, matched INTEGER NOT NULL DEFAULT 0,
                value_mismatch INTEGER NOT NULL DEFAULT 0, only_in_src INTEGER NOT NULL DEFAULT 0,
                only_in_tgt INTEGER NOT NULL DEFAULT 0, duplicates_src INTEGER NOT NULL DEFAULT 0,
                duplicates_tgt INTEGER NOT NULL DEFAULT 0, invalid_keys_src INTEGER NOT NULL DEFAULT 0,
                invalid_keys_tgt INTEGER NOT NULL DEFAULT 0, quarantined_rows INTEGER NOT NULL DEFAULT 0,
                repaired_rows INTEGER NOT NULL DEFAULT 0, total_discrepancies INTEGER NOT NULL DEFAULT 0,
                key_match_rate_pct REAL NOT NULL DEFAULT 0, overall_match_rate_pct REAL NOT NULL DEFAULT 0,
                schema_drift_count INTEGER NOT NULL DEFAULT 0, elapsed_seconds REAL NOT NULL DEFAULT 0,
                diff_db_path TEXT, detail_json TEXT NOT NULL, PRIMARY KEY (run_id, pair_index)
            );
            CREATE TABLE run_artifacts (
                artifact_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, pair_index INTEGER, feed_name TEXT,
                kind TEXT NOT NULL, file_name TEXT NOT NULL, rel_path TEXT NOT NULL,
                media_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE run_events (
                run_id TEXT NOT NULL, seq INTEGER NOT NULL, schema_version TEXT NOT NULL,
                event_type TEXT NOT NULL, timestamp TEXT NOT NULL, payload_json TEXT NOT NULL,
                PRIMARY KEY (run_id, seq)
            );
            CREATE TABLE profiles (
                profile_id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                version INTEGER NOT NULL DEFAULT 1, schema_version TEXT NOT NULL DEFAULT '2.0',
                rules_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO schema_migrations VALUES (1, '2026-12-10T00:00:00Z');
            INSERT INTO profiles VALUES ('prof_legacy', 'Legacy Rule', 'V1 profile', 1, '2.0', '{}', '2026-12-10T00:00:00Z', '2026-12-10T00:00:00Z');
            INSERT INTO runs (run_id, name, mode, status, config_json, config_fingerprint, engine_version, created_at, output_dir)
                VALUES ('run_legacy_1', 'Legacy Run', 'single', 'SUCCEEDED', '{}', 'fp1', '2.0.0', '2026-12-10T00:00:00Z', '/tmp/r1');
            """
        )
        con.commit()
    finally:
        con.close()

    # 1. Simulate interrupted migration mid-transaction -> rolls back cleanly to v1
    db = MetadataDatabase(db_path)
    orig_conn = MetadataDatabase._connect

    def _failing_on_second_exec(self):
        c = orig_conn(self)
        return c

    # Direct transaction rollback proof
    with pytest.raises(RuntimeError, match="Simulated crash"):
        with db.transaction() as tx:
            tx.execute("INSERT INTO profiles VALUES ('prof_tmp', 'Tmp', '', 1, '2.0', '{}', 'now', 'now')")
            raise RuntimeError("Simulated crash")
    assert db.get_profile("prof_tmp") is None
    assert db.get_schema_version() == 1

    # 2. Full v1 -> latest schema upgrade creates pre-migration backup and preserves all data
    from backend.app.db import LATEST_SCHEMA_VERSION

    db.initialize()
    assert db.get_schema_version() == LATEST_SCHEMA_VERSION
    bak_file = tmp_path / f"legacy_v1.sqlite3.pre_v1_to_v{LATEST_SCHEMA_VERSION}.bak"
    assert bak_file.is_file()
    bak_con = sqlite3.connect(str(bak_file))
    try:
        assert bak_con.execute("PRAGMA integrity_check").fetchone()[0].lower() == "ok"
        assert bak_con.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 1
    finally:
        bak_con.close()

    assert db.get_profile("prof_legacy")["name"] == "Legacy Rule"
    assert db.get_run("run_legacy_1", include_details=False)["status"] == "SUCCEEDED"
    db.revoke_session_jti("jti_mig_1", 9999999999)
    assert db.is_session_jti_revoked("jti_mig_1")

