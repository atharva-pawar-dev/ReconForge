"""FastAPI application factory, fail-closed auth & security middlewares, WebSocket endpoint, and SPA static serving."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Optional

from fastapi import FastAPI, Query, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.recon_engine import (
    ENGINE_VERSION,
    ConfigurationError,
    KeyReviewRequiredError,
    ManifestValidationError,
    ReconEngineError,
)

from .auth import (
    SESSION_COOKIE_NAME,
    AuthManager,
    is_authorized_for_role,
    is_loopback_client,
    is_public_unauthenticated_http_route,
)
from .db import MetadataDatabase
from .routes import auth, demo, diffs, filesystem, health, inspect, profiles, runs
from .services.artifact_service import ArtifactService
from .services.filesystem_service import FilesystemService, PathAccessDeniedError
from .services.inspect_service import InspectService
from .services.profile_service import ProfileService
from .services.run_service import RunService
from .settings import AppSettings
from .ws import RunEventHub

logger = logging.getLogger("reconforge.api")


@dataclass
class AppContext:
    settings: AppSettings
    auth: AuthManager
    db: MetadataDatabase
    hub: RunEventHub
    fs: FilesystemService
    artifacts: ArtifactService
    inspect: InspectService
    profiles: ProfileService
    runs: RunService


def create_app(settings: Optional[AppSettings] = None) -> FastAPI:
    cfg = settings or AppSettings()
    cfg.ensure_directories()

    # Fail-closed auth initialization BEFORE exposing any route or binding state
    auth_mgr = AuthManager(cfg)

    db = MetadataDatabase(cfg.sqlite_path)
    hub = RunEventHub(db)
    fs = FilesystemService(cfg)
    artifacts = ArtifactService(cfg, db)
    inspect_svc = InspectService(cfg, fs)
    profiles_svc = ProfileService(cfg, db)
    runs_svc = RunService(cfg, db, hub, fs, artifacts)

    ctx = AppContext(
        settings=cfg,
        auth=auth_mgr,
        db=db,
        hub=hub,
        fs=fs,
        artifacts=artifacts,
        inspect=inspect_svc,
        profiles=profiles_svc,
        runs=runs_svc,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        recovered = db.initialize()
        if recovered:
            logger.warning("Recovered %d interrupted run(s) from previous session.", recovered)
        hub.bind_event_loop(asyncio.get_running_loop())
        yield
        runs_svc.shutdown()

    app = FastAPI(
        title="ReconForge Local Reconciliation API",
        version=ENGINE_VERSION,
        description="Local-first out-of-core enterprise data migration validation and reconciliation service.",
        lifespan=lifespan,
    )
    app.state.ctx = ctx

    # Strict local-only CORS (never wildcard with credentials)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.allowed_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "Authorization", "X-ReconForge-Token"],
    )

    allowed_hosts_lower = {h.lower() for h in cfg.allowed_hosts}
    allowed_origins_lower = {o.lower() for o in cfg.allowed_origins}

    @app.middleware("http")
    async def security_boundary_middleware(request: Request, call_next):
        host = (request.headers.get("host") or "").strip().lower()
        if host:
            host_only = host.split(":", 1)[0]
            if host not in allowed_hosts_lower and host_only not in allowed_hosts_lower:
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "INVALID_HOST", "message": "Untrusted Host header rejected."}},
                )
        origin = (request.headers.get("origin") or "").strip().lower()
        if origin and origin not in allowed_origins_lower and origin != "null":
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "INVALID_ORIGIN", "message": "Cross-origin browser request rejected."}},
            )

        client_host = request.client.host if request.client else None

        # Authenticate principal
        principal = auth_mgr.authenticate_headers_and_cookies(
            authorization=request.headers.get("authorization"),
            x_token=request.headers.get("x-reconforge-token"),
            session_cookie=request.cookies.get(SESSION_COOKIE_NAME),
        )
        request.state.principal = principal

        # In local_loopback mode, still reject non-loopback network peers!
        if not auth_mgr.auth_required:
            if not is_loopback_client(client_host):
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "NON_LOOPBACK_CLIENT_REJECTED",
                            "message": "Unauthenticated access from non-loopback network address is denied.",
                        }
                    },
                )
        else:
            # In token auth mode, enforce authentication & role authorization on all protected routes
            req_path = request.url.path
            if not is_public_unauthenticated_http_route(request.method, req_path):
                if principal is None:
                    return JSONResponse(
                        status_code=401,
                        headers={"WWW-Authenticate": "Bearer"},
                        content={
                            "error": {
                                "code": "UNAUTHORIZED",
                                "message": "Authentication required. Provide a valid Bearer token or sign in via /api/auth/login.",
                            }
                        },
                    )
                if not is_authorized_for_role(request.method, req_path, principal.role):
                    return JSONResponse(
                        status_code=403,
                        content={
                            "error": {
                                "code": "FORBIDDEN",
                                "message": f"Role {principal.role!r} is not authorized for {request.method} {req_path}.",
                            }
                        },
                    )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store" if request.url.path.startswith("/api/") else response.headers.get("Cache-Control", "")
        return response

    # Consistent structured error handlers (never leaking raw data rows)
    @app.exception_handler(PathAccessDeniedError)
    async def handle_access_denied(_: Request, exc: PathAccessDeniedError):
        return JSONResponse(
            status_code=403,
            content={"error": {"code": "PATH_ACCESS_DENIED", "message": str(exc)}},
        )

    @app.exception_handler(FileNotFoundError)
    async def handle_file_not_found(_: Request, exc: FileNotFoundError):
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "FILE_NOT_FOUND", "message": str(exc)}},
        )

    @app.exception_handler(KeyError)
    async def handle_key_error(_: Request, exc: KeyError):
        msg = exc.args[0] if exc.args else str(exc)
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "NOT_FOUND", "message": str(msg)}},
        )

    @app.exception_handler(ManifestValidationError)
    async def handle_manifest_error(_: Request, exc: ManifestValidationError):
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "MANIFEST_VALIDATION_ERROR", "message": str(exc), "details": exc.errors}},
        )

    @app.exception_handler(KeyReviewRequiredError)
    async def handle_pk_review(_: Request, exc: KeyReviewRequiredError):
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "KEY_REVIEW_REQUIRED", "message": str(exc), "candidates": exc.candidates}},
        )

    @app.exception_handler(ConfigurationError)
    async def handle_config_error(_: Request, exc: ConfigurationError):
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "CONFIGURATION_ERROR", "message": str(exc)}},
        )

    @app.exception_handler(ValueError)
    async def handle_value_error(_: Request, exc: ValueError):
        return JSONResponse(
            status_code=400,
            content={"error": {"code": "BAD_REQUEST", "message": str(exc)}},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_pydantic_error(_: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request payload failed schema validation.",
                    "details": exc.errors(),
                }
            },
        )

    @app.exception_handler(ReconEngineError)
    async def handle_engine_error(_: Request, exc: ReconEngineError):
        logger.exception("ReconEngineError during API request")
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "ENGINE_ERROR", "message": str(exc)}},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_: Request, exc: Exception):
        logger.exception("Unhandled exception in API")
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "INTERNAL_ERROR", "message": f"{type(exc).__name__}: {exc}"}},
        )

    # Register REST routers
    app.include_router(auth.router)
    app.include_router(health.router)
    app.include_router(inspect.router)
    app.include_router(runs.router)
    app.include_router(diffs.router)
    app.include_router(profiles.router)
    app.include_router(demo.router)
    app.include_router(filesystem.router)

    # Replayable WebSocket endpoint with Origin + Peer + Auth check
    @app.websocket("/ws/runs/{run_id}")
    async def ws_run_events(
        websocket: WebSocket,
        run_id: str,
        after_seq: int = Query(default=0, ge=0),
        ticket: Optional[str] = Query(default=None),
    ):
        host = (websocket.headers.get("host") or "").strip().lower()
        if host:
            host_only = host.split(":", 1)[0]
            if host not in allowed_hosts_lower and host_only not in allowed_hosts_lower:
                await websocket.close(code=1008)
                return

        origin = (websocket.headers.get("origin") or "").strip().lower()
        if origin and origin not in allowed_origins_lower:
            await websocket.close(code=1008)
            return

        client_host = websocket.client.host if websocket.client else None
        if not auth_mgr.auth_required:
            if not is_loopback_client(client_host):
                await websocket.close(code=1008)
                return
        else:
            principal = auth_mgr.authenticate_headers_and_cookies(
                authorization=websocket.headers.get("authorization"),
                x_token=websocket.headers.get("x-reconforge-token"),
                session_cookie=websocket.cookies.get(SESSION_COOKIE_NAME),
                ws_ticket=ticket,
            )
            if principal is None:
                await websocket.close(code=4401)
                return

        await hub.stream_to_websocket(websocket, run_id, after_seq=after_seq)

    # Serve production frontend bundle when `frontend/dist` exists
    dist_dir = cfg.frontend_dist_dir
    if dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa(full_path: str):
            if full_path.startswith(("api/", "ws/")):
                return JSONResponse(status_code=404, content={"error": {"code": "NOT_FOUND", "message": "Endpoint not found."}})
            candidate = (dist_dir / full_path).resolve()
            try:
                candidate.relative_to(dist_dir.resolve())
                if candidate.is_file():
                    return FileResponse(str(candidate))
            except ValueError:
                pass
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
