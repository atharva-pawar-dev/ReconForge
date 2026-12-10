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

    assert compose["services"]["reconforge"]["ports"] == ["127.0.0.1:8000:8000"]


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
