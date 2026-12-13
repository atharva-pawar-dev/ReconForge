"""Security boundary tests: filesystem allowlist, traversal/symlink rejection, artifact isolation, Host/Origin guards, and zero-outbound-network static audit."""
from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.app.main import create_app
from backend.app.settings import AppSettings
from backend.recon_engine import ConfigurationError


def _make_settings(tmp_path: Path) -> tuple[AppSettings, Path]:
    allowed_dir = tmp_path / "allowed_zone"
    outside_dir = tmp_path / "forbidden_outside_zone"
    allowed_dir.mkdir(parents=True)
    outside_dir.mkdir(parents=True)
    (outside_dir / "secret.csv").write_text("ID,SECRET\n1,top_secret\n", encoding="utf-8")

    settings = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=allowed_dir / "ws",
        data_root=allowed_dir / "data",
        runs_root=allowed_dir / "runs",
    )
    settings.workspace_root.mkdir(parents=True, exist_ok=True)
    return settings, outside_dir


def test_filesystem_allowlist_traversal_and_symlink_escape_rejection(tmp_path: Path) -> None:
    settings, outside_dir = _make_settings(tmp_path)
    secret_file = outside_dir / "secret.csv"
    app = create_app(settings)

    with TestClient(app) as client:
        # Allowed browse succeeds
        ok = client.get("/api/fs/browse")
        assert ok.status_code == 200

        # Direct outside path rejected with 403
        r_out = client.get("/api/fs/browse", params={"path": str(outside_dir)})
        assert r_out.status_code == 403

        # Relative '..' traversal escaping allowed root rejected with 403
        traversal = str(settings.data_root / ".." / ".." / "forbidden_outside_zone")
        r_trav = client.get("/api/fs/browse", params={"path": traversal})
        assert r_trav.status_code == 403

        # Inspecting or launching a run against an outside path is also rejected with 403!
        r_insp = client.post(
            "/api/inspect",
            json={"mode": "single", "source_path": str(secret_file), "target_path": str(secret_file)},
        )
        assert r_insp.status_code == 403

        r_run = client.post(
            "/api/runs",
            json={"mode": "single", "source_path": str(secret_file), "target_path": str(secret_file)},
        )
        assert r_run.status_code == 403

        # Symlink / directory junction escape test (if OS privileges allow creating symlink/junction)
        escape_link = settings.data_root / "escape_link"
        created_link = False
        try:
            os.symlink(str(outside_dir), str(escape_link), target_is_directory=True)
            created_link = True
        except OSError:
            created_link = False

        if created_link:
            r_sym = client.get("/api/fs/browse", params={"path": str(escape_link)})
            assert r_sym.status_code == 403


def test_artifact_download_traversal_and_tamper_rejection(tmp_path: Path) -> None:
    settings, outside_dir = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        app.state.ctx.db.create_run(
            run_id="run_sec_1",
            name="Sec Test",
            mode="single",
            profile_id=None,
            config_snapshot={},
            config_fingerprint="123",
            engine_version="2.0.0",
            total_pairs=1,
            output_dir=str(settings.runs_root / "run_sec_1"),
        )
        # Unknown artifact returns 404
        assert client.get("/api/runs/run_sec_1/artifacts/not_real").status_code == 404

        # Even if a malicious relative path were injected into SQLite metadata, resolve_download rejects it with 403!
        app.state.ctx.db.save_run_pairs_and_artifacts(
            "run_sec_1",
            [],
            [
                {
                    "artifact_id": "art_tampered",
                    "pair_index": 1,
                    "feed_name": "Sec",
                    "kind": "summary_json",
                    "file_name": "secret.csv",
                    "rel_path": "../../forbidden_outside_zone/secret.csv",
                    "media_type": "text/csv",
                    "size_bytes": 20,
                }
            ],
        )
        tampered_resp = client.get("/api/runs/run_sec_1/artifacts/art_tampered")
        assert tampered_resp.status_code == 403


def test_host_and_origin_guards_http_and_websocket(tmp_path: Path) -> None:
    settings, _ = _make_settings(tmp_path)
    app = create_app(settings)

    with TestClient(app) as client:
        bad_host = client.get("/api/health", headers={"Host": "evil.attacker.com"})
        assert bad_host.status_code == 403

        bad_origin = client.post("/api/demo/generate", headers={"Origin": "https://evil.attacker.com"})
        assert bad_origin.status_code == 403

        good_origin = client.get("/api/health", headers={"Origin": "http://127.0.0.1:5173"})
        assert good_origin.status_code == 200

        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/runs/nonexistent", headers={"Origin": "https://evil.attacker.com"}):
                pass


def test_docker_compose_publishes_only_to_host_loopback() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((repo_root / "docker-compose.yml").read_text(encoding="utf-8"))
    svc = compose["services"]["reconforge"]
    assert svc["ports"] == ["127.0.0.1:8000:8000"]
    assert svc["environment"]["RECONFORGE_AUTH_MODE"] == "token"

    dockerfile_text = (repo_root / "Dockerfile").read_text(encoding="utf-8")
    assert "RECONFORGE_AUTH_MODE=token" in dockerfile_text
    assert "RECONFORGE_AUTH_AUTO_INIT=0" in dockerfile_text
    assert "--require-hashes -r requirements-runtime-lock.txt" in dockerfile_text


def test_non_loopback_listener_fails_closed_without_auth_and_rejects_unauth_bypass(tmp_path: Path) -> None:
    # 1. Exact Dockerfile CMD environment (`0.0.0.0`, auth_mode=token, auto_init=0, NO token) MUST fail closed!
    with pytest.raises(ConfigurationError, match="Refusing to start ReconForge without API authentication"):
        create_app(
            AppSettings(
                host="0.0.0.0",
                port=8000,
                workspace_root=tmp_path,
                data_root=tmp_path / "data",
                runs_root=tmp_path / "runs",
                auth_mode="token",
                auth_auto_init=False,
            )
        )

    # 2. Attempting to force local_loopback mode on 0.0.0.0 MUST be rejected!
    with pytest.raises(ConfigurationError, match="Non-loopback listeners must use RECONFORGE_AUTH_MODE=token"):
        AppSettings(
            host="0.0.0.0",
            port=8000,
            workspace_root=tmp_path,
            data_root=tmp_path / "data2",
            runs_root=tmp_path / "runs2",
            auth_mode="local_loopback",
        )

    # 3. Weak/short auth token (< 24 chars) MUST be rejected!
    with pytest.raises(ConfigurationError, match="at least 24 characters"):
        create_app(
            AppSettings(
                host="0.0.0.0",
                port=8000,
                workspace_root=tmp_path,
                data_root=tmp_path / "data3",
                runs_root=tmp_path / "runs3",
                auth_mode="token",
                auth_token="too-short",
            )
        )


def test_authenticated_network_deployment_protects_all_endpoints_and_enforces_rbac(tmp_path: Path) -> None:
    op_token = "operator-secret-token-0123456789abcdef"
    ro_token = "readonly-viewer-token-0123456789abcdef"
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True)
    src = ws_dir / "s.csv"
    tgt = ws_dir / "t.csv"
    src.write_text("ID,VAL\n1,A\n", encoding="utf-8")
    tgt.write_text("ID,VAL\n1,B\n", encoding="utf-8")

    settings = AppSettings(
        host="0.0.0.0",
        port=8000,
        workspace_root=ws_dir,
        data_root=tmp_path / "data",
        runs_root=tmp_path / "runs",
        auth_mode="token",
        auth_token=op_token,
        readonly_token=ro_token,
        allowed_hosts=["127.0.0.1", "localhost", "testserver", "reconforge.internal.local"],
        allowed_origins=["https://reconforge.internal.local"],
    )
    app = create_app(settings)

    with TestClient(app) as client:
        # Unauthenticated readiness/health return minimal redacted payloads (no version/paths/KPIs)
        ready_unauth = client.get("/api/ready")
        assert ready_unauth.status_code == 200
        assert ready_unauth.json() == {"ready": True}

        health_unauth = client.get("/api/health")
        assert health_unauth.status_code == 200
        assert health_unauth.json()["auth_required"] is True
        assert health_unauth.json()["authenticated"] is False
        assert "version" not in health_unauth.json()

        # Unauthenticated requests to ALL sensitive endpoints MUST return 401!
        protected_calls = [
            ("GET", "/api/fs/browse", None),
            ("POST", "/api/inspect", {"mode": "single", "source_path": str(src), "target_path": str(tgt)}),
            ("POST", "/api/runs", {"mode": "single", "source_path": str(src), "target_path": str(tgt)}),
            ("GET", "/api/runs", None),
            ("GET", "/api/runs/run_missing", None),
            ("POST", "/api/runs/run_missing/cancel", None),
            ("GET", "/api/runs/run_missing/pairs/1/diffs", None),
            ("GET", "/api/runs/run_missing/artifacts", None),
            ("GET", "/api/runs/run_missing/artifacts/art_missing", None),
            ("GET", "/api/profiles", None),
            ("POST", "/api/demo/generate", {}),
            ("GET", "/openapi.json", None),
        ]
        for method, path, body in protected_calls:
            resp = client.request(method, path, json=body, headers={"Host": "reconforge.internal.local"})
            assert resp.status_code == 401, f"Expected 401 for unauthenticated {method} {path}, got {resp.status_code}"

        # Unauthenticated WebSocket rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws/runs/run_missing", headers={"Host": "reconforge.internal.local"}):
                pass

        # Authenticated Operator via Bearer token succeeds across filesystem, inspect, run, diffs, artifacts
        op_hdrs = {"Authorization": f"Bearer {op_token}", "Host": "reconforge.internal.local"}
        assert client.get("/api/fs/browse", headers=op_hdrs).status_code == 200
        insp = client.post(
            "/api/inspect",
            headers=op_hdrs,
            json={"mode": "single", "source_path": str(src), "target_path": str(tgt)},
        )
        assert insp.status_code == 200

        created = client.post(
            "/api/runs",
            headers=op_hdrs,
            json={"mode": "single", "source_path": str(src), "target_path": str(tgt), "rules": {"key_columns": ["ID"]}},
        )
        assert created.status_code == 202
        run_id = created.json()["run_id"]

        # Wait for run completion
        import time
        for _ in range(50):
            rr = client.get(f"/api/runs/{run_id}", headers=op_hdrs).json()
            if rr["status"] in ("SUCCEEDED", "FAILED"):
                break
            time.sleep(0.1)

        # Viewer role can read runs, diffs, and artifacts, but is DENIED (403) on fs/browse, inspect, demo, run creation, and profile mutations!
        ro_hdrs = {"Authorization": f"Bearer {ro_token}", "Host": "reconforge.internal.local"}
        assert client.get(f"/api/runs/{run_id}", headers=ro_hdrs).status_code == 200
        assert client.get(f"/api/runs/{run_id}/pairs/1/diffs", headers=ro_hdrs).status_code == 200
        assert client.get(f"/api/runs/{run_id}/artifacts", headers=ro_hdrs).status_code == 200

        assert client.get("/api/fs/browse", headers=ro_hdrs).status_code == 403
        assert client.post("/api/demo/generate", headers=ro_hdrs, json={}).status_code == 403
        assert client.post(
            "/api/runs",
            headers=ro_hdrs,
            json={"mode": "single", "source_path": str(src), "target_path": str(tgt)},
        ).status_code == 403
        assert client.post(
            "/api/profiles",
            headers=ro_hdrs,
            json={"name": "Nope", "description": "", "rules": {}},
        ).status_code == 403

        # Browser Cookie Login + WS Ticket + Logout flow
        bad_login = client.post("/api/auth/login", json={"token": "wrong-token"}, headers={"Host": "reconforge.internal.local"})
        assert bad_login.status_code == 401

        good_login = client.post(
            "/api/auth/login",
            json={"token": op_token},
            headers={"Host": "reconforge.internal.local", "Origin": "https://reconforge.internal.local"},
        )
        assert good_login.status_code == 200
        assert good_login.json()["role"] == "operator"
        assert "reconforge_session" in client.cookies

        assert client.get("/api/fs/browse", headers={"Host": "reconforge.internal.local"}).status_code == 200
        ticket_resp = client.post("/api/auth/ws-ticket", headers={"Host": "reconforge.internal.local"})
        assert ticket_resp.status_code == 200
        ticket = ticket_resp.json()["ticket"]

        with client.websocket_connect(
            f"/ws/runs/{run_id}?ticket={ticket}",
            headers={"Host": "reconforge.internal.local", "Origin": "https://reconforge.internal.local"},
        ) as ws:
            msg = ws.receive_json()
            assert msg["run_id"] == run_id

        # Logout revokes session cookie
        assert client.post("/api/auth/logout", headers={"Host": "reconforge.internal.local"}).status_code == 200
        assert client.get("/api/fs/browse", headers={"Host": "reconforge.internal.local"}).status_code == 401

        # Brute-force rate limiter triggers 429 after 10 failed attempts
        for _ in range(10):
            client.post("/api/auth/login", json={"token": "bad-attempt"}, headers={"Host": "reconforge.internal.local"})
        rate_limited = client.post("/api/auth/login", json={"token": "bad-attempt"}, headers={"Host": "reconforge.internal.local"})
        assert rate_limited.status_code == 429


def test_local_loopback_mode_rejects_non_loopback_peer_and_compose_auto_token(tmp_path: Path) -> None:
    # 1. local_loopback mode accepts local TestClient ("testclient") AND rejects non-loopback TCP peer IPs!
    settings, _ = _make_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/api/fs/browse").status_code == 200

    with TestClient(app, client=("203.0.113.99", 45123)) as remote_client:
        resp = remote_client.get("/api/fs/browse")
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "NON_LOOPBACK_CLIENT_REJECTED"

        resp_runs = remote_client.get("/api/runs")
        assert resp_runs.status_code == 403

    # 2. Compose auto-init token file works and enforces auth
    token_file = tmp_path / "compose_data" / ".reconforge_token"
    compose_settings = AppSettings(
        host="0.0.0.0",
        port=8000,
        workspace_root=tmp_path / "ws2",
        data_root=tmp_path / "compose_data",
        runs_root=tmp_path / "compose_runs",
        auth_mode="token",
        auth_token_file=token_file,
        auth_auto_init=True,
    )
    compose_settings.workspace_root.mkdir(parents=True, exist_ok=True)
    compose_app = create_app(compose_settings)
    assert token_file.is_file()
    generated_token = token_file.read_text(encoding="utf-8").strip()
    assert len(generated_token) >= 32

    with TestClient(compose_app) as c_client:
        assert c_client.get("/api/fs/browse").status_code == 401
        assert c_client.get("/api/fs/browse", headers={"Authorization": f"Bearer {generated_token}"}).status_code == 200


def test_python_supply_chain_hash_locks_and_installed_versions() -> None:
    import importlib.metadata as md

    repo_root = Path(__file__).resolve().parents[2]
    for lock_name in ("requirements-lock.txt", "requirements-runtime-lock.txt"):
        text = (repo_root / lock_name).read_text(encoding="utf-8")
        assert "--hash=sha256:" in text, f"{lock_name} missing SHA-256 package hashes"

    pins_lines = (repo_root / "requirements-pins.in").read_text(encoding="utf-8").splitlines()
    for line in pins_lines:
        clean = line.strip()
        if not clean or clean.startswith("#"):
            continue
        pkg, ver = clean.split("==", 1)
        assert md.version(pkg) == ver, f"Installed {pkg} version mismatch vs requirements-pins.in"


def test_static_zero_external_network_audit() -> None:
    """
    Verify runtime engine, CLI, and FastAPI modules import zero outbound HTTP/cloud/LLM client libraries
    and reference zero external remote CDN or API URLs.
    """
    repo_root = Path(__file__).resolve().parents[2]
    runtime_files = [repo_root / "cli.py", repo_root / "file_comp_optimized.py"]
    runtime_files.extend((repo_root / "backend" / "recon_engine").rglob("*.py"))
    runtime_files.extend((repo_root / "backend" / "app").rglob("*.py"))

    forbidden_imports = {
        "requests",
        "urllib3",
        "aiohttp",
        "httpx",
        "openai",
        "anthropic",
        "google.generativeai",
        "boto3",
        "sentry_sdk",
        "posthog",
    }

    for py_file in runtime_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden_imports and alias.name != "urllib.request", (
                        f"Forbidden outbound network client import {alias.name!r} in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in forbidden_imports and not node.module.startswith("urllib.request"), (
                    f"Forbidden outbound network import {node.module!r} in {py_file}"
                )
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                if "http://" in s or "https://" in s:
                    assert any(loc in s for loc in ("127.0.0.1", "localhost")), (
                        f"Unexpected non-loopback URL literal {s!r} in runtime module {py_file}"
                    )


def test_dockerfile_env_fails_closed_when_started_without_token(tmp_path: Path) -> None:
    """
    Simulate an operator running the container image directly (`docker run -p 8000:8000 reconforge`)
    with Dockerfile defaults (`RECONFORGE_HOST=0.0.0.0`, `RECONFORGE_AUTH_MODE=token`,
    `RECONFORGE_AUTH_AUTO_INIT=0`) and no `RECONFORGE_AUTH_TOKEN`.
    The Uvicorn server must exit non-zero on startup rather than exposing an unauthenticated API.
    """
    import os
    import subprocess
    import sys

    repo_root = Path(__file__).resolve().parents[2]
    dockerfile_text = (repo_root / "Dockerfile").read_text(encoding="utf-8")
    assert "RECONFORGE_AUTH_MODE=token" in dockerfile_text
    assert "RECONFORGE_AUTH_AUTO_INIT=0" in dockerfile_text

    env = dict(os.environ)
    env["RECONFORGE_HOST"] = "0.0.0.0"
    env["RECONFORGE_PORT"] = "8765"
    env["RECONFORGE_AUTH_MODE"] = "token"
    env["RECONFORGE_AUTH_AUTO_INIT"] = "0"
    env["RECONFORGE_DATA_ROOT"] = str(tmp_path / "data")
    env["RECONFORGE_RUNS_ROOT"] = str(tmp_path / "runs")
    env["RECONFORGE_WORKSPACE_ROOT"] = str(tmp_path / "ws")
    env.pop("RECONFORGE_AUTH_TOKEN", None)
    env.pop("RECONFORGE_READONLY_TOKEN", None)
    env.pop("RECONFORGE_AUTH_TOKEN_FILE", None)

    proc = subprocess.run(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8765"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert proc.returncode != 0
    combined = proc.stdout + proc.stderr
    assert "RECONFORGE_AUTH_TOKEN" in combined or "ConfigurationError" in combined


def test_persistent_session_revocation_proxy_headers_csrf_caps_and_audit_log(tmp_path: Path) -> None:
    op_token = "operator-secret-token-0123456789abcdef"
    ro_token = "readonly-viewer-token-0123456789abcdef"
    ws = tmp_path / "ws"
    data_dir = tmp_path / "data"
    runs_dir = tmp_path / "runs"
    ws.mkdir(parents=True)

    # 1. Persistent logout revocation survives full app restart & DB reopen
    cfg_tok = AppSettings(
        host="0.0.0.0",
        port=8000,
        workspace_root=ws,
        data_root=data_dir,
        runs_root=runs_dir,
        auth_mode="token",
        auth_token=op_token,
        readonly_token=ro_token,
        trust_proxy_headers=True,
        allowed_hosts=["reconforge.internal.local"],
        allowed_origins=["https://reconforge.internal.local"],
        max_request_bytes=4096,
    )
    app1 = create_app(cfg_tok)
    saved_cookie = None
    with TestClient(app1, base_url="https://reconforge.internal.local") as c1:
        hdrs = {"Origin": "https://reconforge.internal.local", "X-Forwarded-Proto": "https"}
        login = c1.post("/api/auth/login", json={"token": op_token}, headers=hdrs)
        assert login.status_code == 200
        saved_cookie = c1.cookies.get("reconforge_session")
        assert saved_cookie

        # Security headers + X-Request-ID + HSTS under trusted HTTPS proxy
        assert login.headers.get("X-Content-Type-Options") == "nosniff"
        assert login.headers.get("X-Frame-Options") == "DENY"
        assert login.headers.get("Referrer-Policy") == "no-referrer"
        assert "object-src 'none'" in (login.headers.get("Content-Security-Policy") or "")
        assert "max-age=31536000" in (login.headers.get("Strict-Transport-Security") or "")
        assert login.headers.get("X-Request-ID")

        # Sec-Fetch-Site: cross-site blocked on mutating route
        csrf_resp = c1.post("/api/auth/logout", headers={**hdrs, "Sec-Fetch-Site": "cross-site"})
        assert csrf_resp.status_code == 403
        assert csrf_resp.json()["error"]["code"] == "INVALID_ORIGIN"

        # Oversized payload rejected with 413
        huge = c1.post(
            "/api/profiles",
            headers=hdrs,
            json={"name": "Big", "description": "x" * 6000, "rules": {}},
        )
        assert huge.status_code == 413
        assert huge.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

        # Invalid feed_name and memory_limit rejected cleanly (422)
        bad_feed = c1.post(
            "/api/runs",
            headers=hdrs,
            json={
                "mode": "folder",
                "pair_overrides": [{"feed_name": "../../evil", "source_path": str(ws / "a.csv"), "target_path": str(ws / "b.csv")}],
            },
        )
        assert bad_feed.status_code == 422

        bad_mem = c1.post(
            "/api/runs",
            headers=hdrs,
            json={"mode": "single", "source_path": "a.csv", "target_path": "b.csv", "rules": {"memory_limit": "999GB"}},
        )
        assert bad_mem.status_code == 422

        # Create profile -> verify audit events recorded; viewer denied audit log (403)
        prof = c1.post("/api/profiles", headers=hdrs, json={"name": "AuditCheck", "description": "", "rules": {}})
        assert prof.status_code == 201

        audit_op = c1.get("/api/audit/events", headers=hdrs)
        assert audit_op.status_code == 200
        actions = {e["action"] for e in audit_op.json()["items"]}
        assert {"LOGIN", "PROFILE_CREATED"}.issubset(actions)

        audit_ro = c1.get("/api/audit/events", headers={"Host": "reconforge.internal.local", "Authorization": f"Bearer {ro_token}"})
        assert audit_ro.status_code == 403

        assert c1.post("/api/auth/logout", headers=hdrs).status_code == 200

    # New app instance against same data_dir MUST reject the revoked session cookie!
    app2 = create_app(cfg_tok)
    with TestClient(app2, base_url="https://reconforge.internal.local") as c2:
        c2.cookies.set("reconforge_session", saved_cookie)
        res = c2.get("/api/profiles")
        assert res.status_code == 401

    # 2. Proxy X-Forwarded-For enforcement & anti-spoofing in local_loopback mode
    cfg_proxy_local = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws,
        data_root=tmp_path / "data_p",
        runs_root=tmp_path / "runs_p",
        auth_mode="local_loopback",
        trust_proxy_headers=True,
    )
    app_p = create_app(cfg_proxy_local)
    with TestClient(app_p, client=("127.0.0.1", 51000)) as pc:
        # Loopback proxy forwarding remote client IP must be rejected!
        proxied_remote = pc.get("/api/fs/browse", headers={"X-Forwarded-For": "203.0.113.55"})
        assert proxied_remote.status_code == 403
        assert proxied_remote.json()["error"]["code"] == "NON_LOOPBACK_CLIENT_REJECTED"
    with TestClient(app_p, client=("203.0.113.55", 51000)) as direct_remote:
        # Remote peer trying to spoof X-Forwarded-For: 127.0.0.1 must still be rejected!
        spoofed = direct_remote.get("/api/fs/browse", headers={"X-Forwarded-For": "127.0.0.1"})
        assert spoofed.status_code == 403


def test_shard_multi_token_escape_and_redacted_500_errors(tmp_path: Path) -> None:
    ws = tmp_path / "ws_shard"
    outside = tmp_path / "outside_secret"
    ws.mkdir(parents=True)
    outside.mkdir(parents=True)
    secret_file = outside / "part_secret.csv"
    secret_file.write_text("ID,SECRET\n1,TOP_SECRET\n", encoding="utf-8")
    (ws / "part_1.csv").write_text("ID,SECRET\n1,OK\n", encoding="utf-8")
    (ws / "tgt.csv").write_text("ID,SECRET\n1,OK\n", encoding="utf-8")

    settings, _ = _make_settings(tmp_path)
    settings.workspace_root = ws
    app = create_app(settings)

    @app.get("/api/_test_boom", include_in_schema=False)
    def _boom():
        raise RuntimeError(r"C:\secret\internal\db_path_leak")

    with TestClient(app, raise_server_exceptions=False) as client:
        # Multi-token shard spec mixing allowed and outside paths must fail with 403
        resp_multi = client.post(
            "/api/inspect",
            json={
                "mode": "shards",
                "source_path": f"{ws / 'part_*.csv'};{secret_file}",
                "target_path": str(ws / "tgt.csv"),
            },
        )
        assert resp_multi.status_code == 403
        assert resp_multi.json()["error"]["code"] == "PATH_ACCESS_DENIED"

        # 500 error must redact internal path/exception strings while returning request_id
        resp_500 = client.get("/api/_test_boom")
        assert resp_500.status_code == 500
        err_body = resp_500.json()["error"]
        assert "db_path_leak" not in err_body["message"]
        assert err_body["request_id"]


def test_shard_glob_symlink_escape_rejected(tmp_path: Path) -> None:
    ws = tmp_path / "ws_shard_sym"
    outside = tmp_path / "outside_sym"
    ws.mkdir(parents=True)
    outside.mkdir(parents=True)
    secret_file = outside / "part_secret.csv"
    secret_file.write_text("ID,SECRET\n1,TOP_SECRET\n", encoding="utf-8")
    (ws / "tgt.csv").write_text("ID,SECRET\n1,TOP_SECRET\n", encoding="utf-8")

    link_path = ws / "part_1.csv"
    try:
        link_path.symlink_to(secret_file)
    except OSError:
        pytest.skip("Symlink creation requires elevated privilege on this Windows host")

    settings, _ = _make_settings(tmp_path)
    settings.workspace_root = ws
    app = create_app(settings)
    with TestClient(app) as client:
        resp_inspect = client.post(
            "/api/inspect",
            json={"mode": "shards", "source_path": str(ws / "part_*.csv"), "target_path": str(ws / "tgt.csv")},
        )
        assert resp_inspect.status_code == 403
        assert resp_inspect.json()["error"]["code"] == "PATH_ACCESS_DENIED"


def test_prod_compose_hardening_storage_readiness_and_json_logging(tmp_path: Path) -> None:
    import logging

    from backend.app.main import _JsonLogFormatter

    repo_root = Path(__file__).resolve().parents[2]
    prod = yaml.safe_load((repo_root / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    svc = prod["services"]["reconforge"]
    assert svc["read_only"] is True
    assert svc["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in svc["security_opt"]
    assert svc["ports"] == ["127.0.0.1:8000:8000"]
    assert svc["environment"]["RECONFORGE_AUTH_AUTO_INIT"] == "0"
    assert svc["environment"]["RECONFORGE_LOG_FORMAT"] == "json"
    assert svc["environment"]["HOME"] == "/tmp"
    assert svc["pids_limit"] <= 512

    op_token = "operator-secret-token-0123456789abcdef"
    ws = tmp_path / "ws_ready"
    ws.mkdir()
    cfg = AppSettings(
        host="0.0.0.0",
        port=8000,
        workspace_root=ws,
        data_root=tmp_path / "data_ready",
        runs_root=tmp_path / "runs_ready",
        auth_mode="token",
        auth_token=op_token,
        allowed_hosts=["reconforge.internal.local"],
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        unauth = client.get("/api/ready", headers={"Host": "reconforge.internal.local"})
        assert unauth.status_code == 200
        assert unauth.json() == {"ready": True}

        auth_rd = client.get(
            "/api/ready",
            headers={"Host": "reconforge.internal.local", "Authorization": f"Bearer {op_token}"},
        )
        assert auth_rd.status_code == 200
        body = auth_rd.json()
        assert body["checks"]["storage_free_space_ok"] is True
        assert body["storage"]["data_root_free_mb"] >= 0

    # Extreme disk threshold triggers 503 readiness failure cleanly
    cfg_low_disk = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws,
        data_root=tmp_path / "data_low",
        runs_root=tmp_path / "runs_low",
        auth_mode="local_loopback",
        min_free_disk_mb=999_999_999,
    )
    app_low = create_app(cfg_low_disk)
    with TestClient(app_low) as client_low:
        low_rd = client_low.get("/api/ready")
        assert low_rd.status_code == 503
        assert low_rd.json()["ready"] is False
        assert low_rd.json()["checks"]["storage_free_space_ok"] is False

    # JSON log formatter emits valid single-line JSON
    rec = logging.LogRecord("reconforge.test", logging.INFO, __file__, 1, "health check ok", (), None)
    parsed = yaml.safe_load(_JsonLogFormatter().format(rec))
    assert parsed["level"] == "INFO" and parsed["message"] == "health check ok"


