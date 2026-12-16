"""Health, storage-capacity, and readiness routes (redacted when unauthenticated in token mode)."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import duckdb
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.recon_engine import ENGINE_VERSION, KPI_DEFINITIONS

from ..services.native_picker import is_native_picker_supported

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def get_health(request: Request) -> dict:
    ctx = request.app.state.ctx
    settings = ctx.settings
    principal = getattr(request.state, "principal", None)

    if ctx.auth.auth_required and principal is None:
        return {
            "status": "ok",
            "application": "ReconForge",
            "auth_required": True,
            "authenticated": False,
        }

    return {
        "status": "ok",
        "application": "ReconForge",
        "version": ENGINE_VERSION,
        "duckdb_version": duckdb.__version__,
        "bind_host": settings.host,
        "bind_port": settings.port,
        "is_loopback_only": settings.is_loopback_only,
        "native_picker_available": is_native_picker_supported(settings),
        "auth_required": ctx.auth.auth_required,
        "authenticated": True,
        "role": principal.role if principal else "operator",
        "local_processing_badge": (
            "LOCAL LOOPBACK (127.0.0.1)" if settings.is_loopback_only else f"BOUND TO {settings.host} (AUTH REQUIRED)"
        ),
        "kpi_definitions": KPI_DEFINITIONS,
    }


@router.get("/ready")
def get_ready(request: Request):
    ctx = request.app.state.ctx
    settings = ctx.settings
    principal = getattr(request.state, "principal", None)
    checks = {
        "data_root_writable": settings.data_root.is_dir() and os.access(settings.data_root, os.W_OK),
        "runs_root_writable": settings.runs_root.is_dir() and os.access(settings.runs_root, os.W_OK),
        "sqlite_schema_ready": False,
        "duckdb_engine_ready": False,
        "storage_free_space_ok": False,
    }
    storage_info = {"min_free_disk_mb": settings.min_free_disk_mb}
    try:
        du_data = shutil.disk_usage(settings.data_root)
        du_runs = shutil.disk_usage(settings.runs_root)
        data_free_mb = int(du_data.free // (1024 * 1024))
        runs_free_mb = int(du_runs.free // (1024 * 1024))
        storage_info["data_root_free_mb"] = data_free_mb
        storage_info["runs_root_free_mb"] = runs_free_mb
        checks["storage_free_space_ok"] = (
            data_free_mb >= settings.min_free_disk_mb and runs_free_mb >= settings.min_free_disk_mb
        )
    except Exception:
        checks["storage_free_space_ok"] = False
    try:
        checks["sqlite_schema_ready"] = ctx.db.check_ready()
    except Exception:
        checks["sqlite_schema_ready"] = False

    try:
        con = duckdb.connect(":memory:")
        val = con.execute("SELECT 1").fetchone()[0]
        con.close()
        checks["duckdb_engine_ready"] = (val == 1)
    except Exception:
        checks["duckdb_engine_ready"] = False

    all_ok = all(checks.values())
    code = 200 if all_ok else 503
    if ctx.auth.auth_required and principal is None:
        # Minimal readiness probe for container HEALTHCHECK without leaking system details
        return JSONResponse(status_code=code, content={"ready": all_ok})

    return JSONResponse(
        status_code=code,
        content={"ready": all_ok, "version": ENGINE_VERSION, "checks": checks, "storage": storage_info},
    )


@router.post("/system/refresh-cache")
def refresh_system_cache(request: Request) -> JSONResponse:
    """Safely prune orphaned stale temp scratch dirs and report fresh-cache status.

    ReconForge executes runs in isolated per-run directories and ephemeral DuckDB
    sessions without cross-run result caching. This endpoint never touches run
    history, saved profiles, generated artifacts, active runs, or user files.
    """
    ctx = request.app.state.ctx
    principal = getattr(request.state, "principal", None)
    if ctx.auth.auth_required and principal is None:
        return JSONResponse(status_code=401, content={"detail": "Authentication required"})

    active_runs_preserved = ctx.db.count_active_runs()
    is_operator = (not ctx.auth.auth_required) or (
        principal is not None and getattr(principal, "role", None) == "operator"
    )

    stale_temp_dirs_cleaned = 0
    cleanup_skipped_reason: str | None = None
    if not is_operator:
        cleanup_skipped_reason = "operator_role_required_for_temp_cleanup"
    elif active_runs_preserved > 0:
        cleanup_skipped_reason = "active_runs_in_progress"
    else:
        tmp_root = Path(tempfile.gettempdir())
        cutoff = time.time() - 7200  # 2 hours
        try:
            for entry in tmp_root.iterdir():
                if not entry.is_dir():
                    continue
                if not (entry.name.startswith("rf_spill_") or entry.name.startswith("recon_inspect_")):
                    continue
                try:
                    if entry.stat().st_mtime < cutoff:
                        shutil.rmtree(entry, ignore_errors=True)
                        stale_temp_dirs_cleaned += 1
                except OSError:
                    continue
        except OSError:
            pass

    if stale_temp_dirs_cleaned > 0:
        msg = (
            f"Frontend queries invalidated and {stale_temp_dirs_cleaned} stale scratch "
            f"directory(ies) removed. No backend result cache exists; run history, profiles, "
            f"and user files were preserved."
        )
    elif cleanup_skipped_reason == "active_runs_in_progress":
        msg = (
            f"Frontend state refreshed; scratch cleanup skipped while {active_runs_preserved} "
            f"active run(s) execute. History, profiles, and user files were preserved."
        )
    else:
        msg = (
            "Frontend state refreshed. No backend cross-run result cache exists; "
            "all run history, profiles, artifacts, and user files remain untouched."
        )

    return JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "refreshed_at": datetime.now(timezone.utc).isoformat(),
            "backend_derived_caches": [],
            "stale_temp_dirs_cleaned": stale_temp_dirs_cleaned,
            "active_runs_preserved": active_runs_preserved,
            "cleanup_skipped_reason": cleanup_skipped_reason,
            "persistent_stores_untouched": [
                "sqlite_run_history",
                "saved_profiles",
                "run_artifacts",
                "auth_sessions",
                "user_input_files",
            ],
            "message": msg,
        },
    )
