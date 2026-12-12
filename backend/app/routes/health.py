"""Health and readiness routes (redacted when unauthenticated in token mode)."""
from __future__ import annotations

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
        "data_root_writable": settings.data_root.is_dir(),
        "runs_root_writable": settings.runs_root.is_dir(),
        "sqlite_schema_ready": False,
        "duckdb_engine_ready": False,
    }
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
        content={"ready": all_ok, "version": ENGINE_VERSION, "checks": checks},
    )
