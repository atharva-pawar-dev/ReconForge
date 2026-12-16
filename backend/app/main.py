"""FastAPI application factory, fail-closed auth & security middlewares, WebSocket endpoint, and SPA static serving."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Optional

from fastapi import FastAPI, Query, Request, WebSocket
from fastapi.encoders import jsonable_encoder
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
    resolve_effective_client_ip,
)
from .db import MetadataDatabase
from .routes import audit, auth, demo, diffs, filesystem, health, inspect, profiles, runs
from .services.artifact_service import ArtifactService
from .services.filesystem_service import FilesystemService, PathAccessDeniedError
from .services.inspect_service import InspectService
from .services.profile_service import ProfileService
from .services.run_service import RunService
from .settings import AppSettings
from .ws import RunEventHub

logger = logging.getLogger("reconforge.api")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self' ws: wss:; "
    "object-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


class _JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def _configure_logging(log_format: str) -> None:
    if log_format == "json":
        root_logger = logging.getLogger()
        for handler in root_logger.handlers:
            handler.setFormatter(_JsonLogFormatter())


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
    _configure_logging(cfg.log_format)

    # Fail-closed auth initialization BEFORE exposing any route or binding state
    auth_mgr = AuthManager(cfg)

    db = MetadataDatabase(cfg.sqlite_path)
    auth_mgr.bind_db(db)
    hub = RunEventHub(db)
    fs = FilesystemService(cfg, db=db)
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
        allow_headers=["Content-Type", "Accept", "Authorization", "X-ReconForge-Token", "X-Idempotency-Key"],
    )

    allowed_hosts_lower = {h.lower() for h in cfg.allowed_hosts}
    allowed_origins_lower = {o.lower() for o in cfg.allowed_origins}

    @app.middleware("http")
    async def security_boundary_middleware(request: Request, call_next):
        raw_req_id = (request.headers.get("x-request-id") or "").strip()
        req_id = raw_req_id if _REQUEST_ID_RE.match(raw_req_id) else uuid.uuid4().hex[:16]
        request.state.request_id = req_id

        def _finish(resp):
            resp.headers["X-Request-ID"] = req_id
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["X-Frame-Options"] = "DENY"
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            resp.headers["Content-Security-Policy"] = _CSP_HEADER
            if request.url.scheme == "https" or (
                cfg.trust_proxy_headers and request.headers.get("x-forwarded-proto", "").lower() == "https"
            ):
                resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            if request.url.path.startswith("/api/"):
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                resp.headers["Pragma"] = "no-cache"
                resp.headers["Expires"] = "0"
            else:
                resp.headers["Cache-Control"] = resp.headers.get("Cache-Control", "")
            return resp

        host = (request.headers.get("host") or "").strip().lower()
        if host:
            host_only = host.split(":", 1)[0]
            if host not in allowed_hosts_lower and host_only not in allowed_hosts_lower:
                return _finish(
                    JSONResponse(
                        status_code=403,
                        content={"error": {"code": "INVALID_HOST", "message": "Untrusted Host header rejected.", "request_id": req_id}},
                    )
                )

        origin = (request.headers.get("origin") or "").strip().lower()
        if origin and origin not in allowed_origins_lower and origin != "null":
            return _finish(
                JSONResponse(
                    status_code=403,
                    content={"error": {"code": "INVALID_ORIGIN", "message": "Cross-origin browser request rejected.", "request_id": req_id}},
                )
            )

        if request.method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site == "cross-site":
                return _finish(
                    JSONResponse(
                        status_code=403,
                        content={"error": {"code": "INVALID_ORIGIN", "message": "Cross-site request rejected.", "request_id": req_id}},
                    )
                )

        # Enforce request body byte cap before JSON schema parsing
        cl_raw = request.headers.get("content-length")
        if cl_raw:
            try:
                if int(cl_raw) > cfg.max_request_bytes:
                    return _finish(
                        JSONResponse(
                            status_code=413,
                            content={
                                "error": {
                                    "code": "PAYLOAD_TOO_LARGE",
                                    "message": f"Request body exceeds maximum allowed size ({cfg.max_request_bytes} bytes).",
                                    "request_id": req_id,
                                }
                            },
                        )
                    )
            except ValueError:
                return _finish(
                    JSONResponse(
                        status_code=400,
                        content={"error": {"code": "INVALID_CONTENT_LENGTH", "message": "Invalid Content-Length header.", "request_id": req_id}},
                    )
                )
        elif request.method.upper() in ("POST", "PUT", "PATCH"):
            body_bytes = await request.body()
            if len(body_bytes) > cfg.max_request_bytes:
                return _finish(
                    JSONResponse(
                        status_code=413,
                        content={
                            "error": {
                                "code": "PAYLOAD_TOO_LARGE",
                                "message": f"Request body exceeds maximum allowed size ({cfg.max_request_bytes} bytes).",
                                "request_id": req_id,
                            }
                        },
                    )
                )

        client_host = resolve_effective_client_ip(
            request.client.host if request.client else None,
            request.headers,
            trust_proxy_headers=cfg.trust_proxy_headers,
        )

        # Authenticate principal
        principal = auth_mgr.authenticate_headers_and_cookies(
            authorization=request.headers.get("authorization"),
            x_token=request.headers.get("x-reconforge-token"),
            session_cookie=request.cookies.get(SESSION_COOKIE_NAME),
        )
        request.state.principal = principal

        # In local_loopback mode, still reject non-loopback network peers (direct or proxied)!
        if not auth_mgr.auth_required:
            if not is_loopback_client(client_host):
                return _finish(
                    JSONResponse(
                        status_code=403,
                        content={
                            "error": {
                                "code": "NON_LOOPBACK_CLIENT_REJECTED",
                                "message": "Unauthenticated access from non-loopback network address is denied.",
                                "request_id": req_id,
                            }
                        },
                    )
                )
        else:
            # In token auth mode, enforce authentication & role authorization on all protected routes
            req_path = request.url.path
            if not is_public_unauthenticated_http_route(request.method, req_path):
                if principal is None:
                    return _finish(
                        JSONResponse(
                            status_code=401,
                            headers={"WWW-Authenticate": "Bearer"},
                            content={
                                "error": {
                                    "code": "UNAUTHORIZED",
                                    "message": "Authentication required. Provide a valid Bearer token or sign in via /api/auth/login.",
                                    "request_id": req_id,
                                }
                            },
                        )
                    )
                if not is_authorized_for_role(request.method, req_path, principal.role):
                    return _finish(
                        JSONResponse(
                            status_code=403,
                            content={
                                "error": {
                                    "code": "FORBIDDEN",
                                    "message": f"Role {principal.role!r} is not authorized for {request.method} {req_path}.",
                                    "request_id": req_id,
                                }
                            },
                        )
                    )

        response = await call_next(request)
        return _finish(response)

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
                    "details": jsonable_encoder(exc.errors()),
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
    async def handle_unexpected_error(request: Request, exc: Exception):
        req_id = getattr(request.state, "request_id", None)
        logger.exception("Unhandled exception in API (request_id=%s)", req_id)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "Unexpected internal server error. Inspect server logs with request_id.",
                    "request_id": req_id,
                }
            },
        )

    # Register REST routers
    app.include_router(auth.router)
    app.include_router(audit.router)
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

        client_host = resolve_effective_client_ip(
            websocket.client.host if websocket.client else None,
            websocket.headers,
            trust_proxy_headers=cfg.trust_proxy_headers,
        )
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
