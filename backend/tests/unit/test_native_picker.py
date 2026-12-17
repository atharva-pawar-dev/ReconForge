"""Tests for scoped computer-wide user-authorised filesystem access, native picker, and security boundaries."""
from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import AppSettings


def test_native_picker_scoped_file_vs_directory_grants_and_revocation(tmp_path: Path) -> None:
    ws_dir = tmp_path / "workspace"
    ws_dir.mkdir(parents=True, exist_ok=True)
    ws_tgt = ws_dir / "target_orders.csv"
    ws_tgt.write_text("ID,AMT\n1,10.00\n", encoding="utf-8")

    # Simulate user folders outside workspace: Downloads, Desktop, Documents
    downloads = tmp_path / "Downloads"
    desktop = tmp_path / "Desktop"
    documents = tmp_path / "Documents"
    for d in (downloads, desktop, documents):
        d.mkdir(parents=True, exist_ok=True)

    selected_download = downloads / "orders_selected.csv"
    selected_download.write_text("ID,AMT\n1,10.00\n", encoding="utf-8")
    unselected_sibling = downloads / "unselected_secret.csv"
    unselected_sibling.write_text("ID,AMT\n1,999.00\n", encoding="utf-8")

    desktop_src = desktop / "desktop_batch"
    desktop_tgt = documents / "documents_batch"
    desktop_src.mkdir()
    desktop_tgt.mkdir()
    (desktop_src / "sales.csv").write_text("ID,AMT\n1,10.00\n", encoding="utf-8")
    (desktop_tgt / "sales.csv").write_text("ID,AMT\n1,10.00\n", encoding="utf-8")

    data_root = tmp_path / "data"
    runs_root = tmp_path / "runs"
    settings = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws_dir,
        data_root=data_root,
        runs_root=runs_root,
    )
    app = create_app(settings)

    with TestClient(app) as client, patch("backend.app.services.native_picker.sys.platform", "win32"):
        # 1. Before selection, outside Downloads file is denied (no background full-FS access)
        r_pre = client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": str(selected_download), "target_path": str(ws_tgt)},
        )
        assert r_pre.status_code == 403
        assert r_pre.json()["error"]["code"] == "PATH_ACCESS_DENIED"

        # 2. User picks single file in Downloads via native Explorer -> auto-authorised with scoped FILE grant
        with patch("backend.app.services.native_picker._invoke_windows_tk_dialog", return_value=str(selected_download)):
            res = client.post("/api/fs/pick", json={"kind": "file", "filter_preset": "data"})
        assert res.status_code == 200
        body = res.json()
        assert body["cancelled"] is False
        assert body["path"] == str(selected_download.resolve())
        assert body["kind"] == "file"
        assert body["grant_id"]
        file_grant_id = body["grant_id"]

        # Selected file is eligible for inspection and execution without RECONFORGE_ALLOWED_ROOTS
        ok_insp = client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": str(selected_download), "target_path": str(ws_tgt)},
        )
        assert ok_insp.status_code == 200
        ok_run = client.post(
            "/api/runs",
            json={
                "name": "Downloads Selected Validation",
                "mode": "single",
                "source_path": str(selected_download),
                "target_path": str(ws_tgt),
            },
        )
        assert ok_run.status_code == 202
        rid = ok_run.json()["run_id"]
        for _ in range(40):
            r_state = client.get(f"/api/runs/{rid}").json()["status"]
            if r_state in ("SUCCEEDED", "FAILED", "CANCELLED"):
                break
            time.sleep(0.1)
        assert r_state == "SUCCEEDED"

        # Unselected sibling file in Downloads MUST STILL BE DENIED!
        r_sib = client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": str(unselected_sibling), "target_path": str(ws_tgt)},
        )
        assert r_sib.status_code == 403

        # Attempting directory listing on file grant or traversal out of file grant MUST FAIL!
        assert client.get("/api/fs/browse", params={"path": str(selected_download)}).status_code == 403
        traversal_from_file = str(downloads / "orders_selected.csv" / ".." / "unselected_secret.csv")
        assert client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": traversal_from_file, "target_path": str(ws_tgt)},
        ).status_code == 403

        # 3. Cancel returns cleanly without modifying grants
        with patch("backend.app.services.native_picker._invoke_windows_tk_dialog", return_value=None):
            res_cancel = client.post("/api/fs/pick", json={"kind": "file"})
        assert res_cancel.status_code == 200
        assert res_cancel.json()["cancelled"] is True
        assert res_cancel.json()["grant_id"] is None

        # 4. Select Desktop & Documents folders for Folder Batch validation
        with patch("backend.app.services.native_picker._invoke_windows_tk_dialog", return_value=str(desktop_src)):
            r_d1 = client.post("/api/fs/pick", json={"kind": "directory"})
        with patch("backend.app.services.native_picker._invoke_windows_tk_dialog", return_value=str(desktop_tgt)):
            r_d2 = client.post("/api/fs/pick", json={"kind": "directory"})
        assert r_d1.status_code == 200 and r_d2.status_code == 200
        dir_grant_id = r_d1.json()["grant_id"]

        # Authorised folders support browse and bulk folder inspection
        browse_desk = client.get("/api/fs/browse", params={"path": str(desktop_src)})
        assert browse_desk.status_code == 200
        assert any(e["name"] == "sales.csv" for e in browse_desk.json()["entries"])
        assert any(af["name"] == "orders_selected.csv" for af in browse_desk.json()["authorized_files"])

        folder_insp = client.post(
            "/api/inspect",
            json={"mode": "folder", "source_path": str(desktop_src), "target_path": str(desktop_tgt)},
        )
        assert folder_insp.status_code == 200
        assert folder_insp.json()["auto_paired_count"] == 1

        # 5. Attempting bare OS root directory grant fails closed
        sys_root = Path(os.environ.get("SystemDrive", "C:") + "\\") if os.name == "nt" else Path("/")
        with patch("backend.app.services.native_picker._invoke_windows_tk_dialog", return_value=str(sys_root)):
            r_sys = client.post("/api/fs/pick", json={"kind": "directory"})
        assert r_sys.status_code == 403
        assert r_sys.json()["error"]["code"] == "PATH_ACCESS_DENIED"

        # 6. Grants appear in GET /api/fs/grants and revoking immediately blocks re-use
        grants_resp = client.get("/api/fs/grants")
        assert grants_resp.status_code == 200
        grant_ids = {g["grant_id"] for g in grants_resp.json()["grants"]}
        assert {file_grant_id, dir_grant_id}.issubset(grant_ids)

        del_file = client.delete(f"/api/fs/grants/{file_grant_id}")
        assert del_file.status_code == 200 and del_file.json()["revoked"] is True

        r_after_revoke = client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": str(selected_download), "target_path": str(ws_tgt)},
        )
        assert r_after_revoke.status_code == 403

    # 7. Remaining directory grants persist cleanly across server restart
    restarted_app = create_app(settings)
    with TestClient(restarted_app) as client2:
        grants_reloaded = {g["grant_id"] for g in client2.get("/api/fs/grants").json()["grants"]}
        assert dir_grant_id in grants_reloaded
        assert file_grant_id not in grants_reloaded
        assert client2.get("/api/fs/browse", params={"path": str(desktop_src)}).status_code == 200


def test_folder_grant_still_blocks_symlink_escape(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws_sym"
    granted_dir = tmp_path / "granted_desktop"
    secret_dir = tmp_path / "outside_secret"
    for d in (ws_dir, granted_dir, secret_dir):
        d.mkdir(parents=True, exist_ok=True)
    secret_file = secret_dir / "bank.csv"
    secret_file.write_text("ID,BAL\n1,99999\n", encoding="utf-8")
    target_csv = granted_dir / "tgt.csv"
    target_csv.write_text("ID,BAL\n1,100\n", encoding="utf-8")
    link_csv = granted_dir / "leak_link.csv"
    try:
        link_csv.symlink_to(secret_file)
    except OSError:
        pytest.skip("Symlink creation requires elevated privilege on this Windows host")

    settings = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws_dir,
        data_root=tmp_path / "data_sym",
        runs_root=tmp_path / "runs_sym",
    )
    app = create_app(settings)
    with TestClient(app) as client, patch("backend.app.services.native_picker.sys.platform", "win32"):
        with patch("backend.app.services.native_picker._invoke_windows_tk_dialog", return_value=str(granted_dir)):
            assert client.post("/api/fs/pick", json={"kind": "directory"}).status_code == 200

        # Folder is authorised, yet symlink pointing outside granted_dir MUST be rejected!
        r_sym = client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": str(link_csv), "target_path": str(target_csv)},
        )
        assert r_sym.status_code == 403
        assert r_sym.json()["error"]["code"] == "PATH_ACCESS_DENIED"


def test_native_picker_and_grants_restricted_for_remote_linux_and_viewer_rbac(tmp_path: Path) -> None:
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    op_tok = "operator-picker-token-0123456789"
    ro_tok = "readonly-picker-token-0123456789"

    # Non-loopback deployment must refuse native picker and prevent remote arbitrary grant creation
    net_app = create_app(
        AppSettings(
            host="0.0.0.0",
            port=8000,
            auth_mode="token",
            auth_token=op_tok,
            readonly_token=ro_tok,
            workspace_root=ws_dir,
            data_root=tmp_path / "data_net",
            runs_root=tmp_path / "runs_net",
        )
    )
    with TestClient(net_app) as client:
        hdrs = {"Authorization": f"Bearer {op_tok}"}
        assert client.get("/api/health", headers=hdrs).json()["native_picker_available"] is False
        r_net = client.post("/api/fs/pick", headers=hdrs, json={"kind": "file"})
        assert r_net.status_code == 403
        assert r_net.json()["error"]["code"] == "PICKER_UNAVAILABLE"

    # Loopback token-mode: viewer role is denied /api/fs/pick, /api/fs/grants GET/DELETE
    local_app = create_app(
        AppSettings(
            host="127.0.0.1",
            port=8000,
            auth_mode="token",
            auth_token=op_tok,
            readonly_token=ro_tok,
            workspace_root=ws_dir,
            data_root=tmp_path / "data_loc",
            runs_root=tmp_path / "runs_loc",
        )
    )
    with TestClient(local_app) as client:
        ro_hdrs = {"Authorization": f"Bearer {ro_tok}"}
        op_hdrs = {"Authorization": f"Bearer {op_tok}"}
        assert client.post("/api/fs/pick", headers=ro_hdrs, json={"kind": "file"}).status_code == 403
        assert client.get("/api/fs/grants", headers=ro_hdrs).status_code == 403
        assert client.delete("/api/fs/grants/grant_fake", headers=ro_hdrs).status_code == 403

        with patch("backend.app.services.native_picker.sys.platform", "linux"):
            r_lin = client.post("/api/fs/pick", headers=op_hdrs, json={"kind": "file"})
        assert r_lin.status_code == 403
        assert r_lin.json()["error"]["code"] == "PICKER_UNAVAILABLE"
