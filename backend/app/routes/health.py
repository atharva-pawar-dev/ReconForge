"""Health, storage-capacity, and readiness routes (redacted when unauthenticated in token mode)."""
from __future__ import annotations

import os
import shutil

import duckdb
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from backend.recon_engine import ENGINE_VERSION, KPI_DEFINITIONS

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
