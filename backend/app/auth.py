"""Fail-closed authentication, signed HttpOnly sessions, RBAC scopes, and rate-limited login."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Deque, Dict, Literal, Mapping, Optional, Set, Tuple

if TYPE_CHECKING:
    from .db import MetadataDatabase

from backend.recon_engine import ConfigurationError

from .settings import AppSettings

MIN_TOKEN_LENGTH = 24
SESSION_COOKIE_NAME = "reconforge_session"
LOOPBACK_CLIENT_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}

RoleType = Literal["operator", "viewer"]


@dataclass(frozen=True)
class AuthPrincipal:
    role: RoleType
    method: str
    jti: Optional[str] = None
    exp: Optional[int] = None


def _sha256_bytes(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode((data + pad).encode("ascii"))


def is_loopback_client(client_host: Optional[str]) -> bool:
    if not client_host:
        return False
    cleaned = client_host.strip().lower()
    if cleaned in LOOPBACK_CLIENT_HOSTS:
        return True
    if cleaned.startswith("::ffff:"):
        return cleaned[7:] == "127.0.0.1"
    return False


def resolve_effective_client_ip(
    direct_host: Optional[str],
    headers: Mapping[str, str],
    *,
    trust_proxy_headers: bool,
) -> str:
    """
    Determine client IP safely:
    - Never trust X-Forwarded-For / X-Real-IP unless trust_proxy_headers=True AND the direct TCP peer is loopback.
    - When trusted proxy forwards remote client IPs, extract the client hop so loopback restrictions & rate limits apply cleanly.
    """
    direct = (direct_host or "unknown").strip()
    if trust_proxy_headers and is_loopback_client(direct):
        xff = (headers.get("x-forwarded-for") or "").strip()
        if xff:
            first_hop = xff.split(",", 1)[0].strip()
            if first_hop:
                return first_hop
        xri = (headers.get("x-real-ip") or "").strip()
        if xri:
            return xri
    return direct or "unknown"


class AuthManager:
    """
    Central security boundary for ReconForge HTTP & WebSocket endpoints.
    - Enforces fail-closed startup when binding non-loopback or running in `token` mode without credentials.
    - Protects filesystem, artifact, profile, inspection, demo, and reconciliation routes uniformly.
    - Differentiates `operator` (full) vs optional `viewer` (read-only) roles.
    """

    def __init__(self, settings: AppSettings):
        self.settings = settings
        self.auth_required: bool = settings.auth_required
        self._operator_digest: Optional[bytes] = None
        self._viewer_digest: Optional[bytes] = None
        self._signing_key: bytes = b""
        self._lock = threading.Lock()
        self._revoked_jtis: Set[str] = set()
        self._db: Optional["MetadataDatabase"] = None
        self._ws_tickets: Dict[str, Tuple[RoleType, float]] = {}
        self._failed_attempts: Dict[str, Deque[float]] = {}

        if self.auth_required:
            op_token = self._resolve_operator_token(settings)
            self._operator_digest = _sha256_bytes(op_token)
            self._signing_key = hashlib.sha256(
                op_token.encode("utf-8") + b":reconforge-session-signing-v1"
            ).digest()

            if settings.readonly_token:
                ro = settings.readonly_token.strip()
                if len(ro) < MIN_TOKEN_LENGTH:
                    raise ConfigurationError(
                        f"RECONFORGE_READONLY_TOKEN must be at least {MIN_TOKEN_LENGTH} characters."
                    )
                ro_digest = _sha256_bytes(ro)
                if hmac.compare_digest(ro_digest, self._operator_digest):
                    raise ConfigurationError(
                        "RECONFORGE_READONLY_TOKEN must be distinct from RECONFORGE_AUTH_TOKEN."
                    )
                self._viewer_digest = ro_digest

    def bind_db(self, db: "MetadataDatabase") -> None:
        self._db = db

    def _resolve_operator_token(self, settings: AppSettings) -> str:
        if settings.auth_token is not None:
            tok = settings.auth_token.strip()
            if len(tok) < MIN_TOKEN_LENGTH:
                raise ConfigurationError(
                    f"RECONFORGE_AUTH_TOKEN must be at least {MIN_TOKEN_LENGTH} characters."
                )
            return tok

        if settings.auth_token_file is not None:
            tf: Path = settings.auth_token_file
            if tf.is_file():
                tok = tf.read_text(encoding="utf-8").strip()
                if len(tok) < MIN_TOKEN_LENGTH:
                    raise ConfigurationError(
                        f"Token file {tf.name!r} contains a token shorter than {MIN_TOKEN_LENGTH} characters."
                    )
                return tok
            if settings.auth_auto_init:
                tf.parent.mkdir(parents=True, exist_ok=True)
                generated = secrets.token_urlsafe(32)
                tmp = tf.with_suffix(".tmp")
                tmp.write_text(generated + "\n", encoding="utf-8")
                try:
                    os.chmod(tmp, 0o600)
                except OSError:
                    pass
                os.replace(tmp, tf)
                try:
                    os.chmod(tf, 0o600)
                except OSError:
                    pass
                return generated

        raise ConfigurationError(
            "Refusing to start ReconForge without API authentication credentials. "
            f"Set RECONFORGE_AUTH_TOKEN (minimum {MIN_TOKEN_LENGTH} characters) or bind strictly to 127.0.0.1."
        )

    def verify_raw_token(self, candidate: Optional[str]) -> Optional[RoleType]:
        if not self.auth_required or not candidate:
            return None
        cand_digest = _sha256_bytes(candidate.strip())
        if self._operator_digest and hmac.compare_digest(cand_digest, self._operator_digest):
            return "operator"
        if self._viewer_digest and hmac.compare_digest(cand_digest, self._viewer_digest):
            return "viewer"
        return None

    def create_session_cookie(self, role: RoleType) -> str:
        exp = int(time.time()) + self.settings.session_ttl_seconds
        jti = secrets.token_hex(12)
        payload = {"role": role, "exp": exp, "jti": jti}
        payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        sig = hmac.new(self._signing_key, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return f"{payload_b64}.{_b64url_encode(sig)}"

    def verify_session_cookie(self, token_val: Optional[str]) -> Optional[AuthPrincipal]:
        if not self.auth_required or not token_val or "." not in token_val:
            return None
        try:
            payload_b64, sig_b64 = token_val.split(".", 1)
            expected_sig = hmac.new(self._signing_key, payload_b64.encode("ascii"), hashlib.sha256).digest()
            provided_sig = _b64url_decode(sig_b64)
            if not hmac.compare_digest(expected_sig, provided_sig):
                return None
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            role = payload.get("role")
            exp = int(payload.get("exp", 0))
            jti = str(payload.get("jti") or "")
            if role not in ("operator", "viewer"):
                return None
            if exp < int(time.time()):
                return None
            with self._lock:
                if jti in self._revoked_jtis:
                    return None
            if self._db is not None and jti and self._db.is_session_jti_revoked(jti):
                return None
            return AuthPrincipal(role=role, method="session_cookie", jti=jti, exp=exp)
        except Exception:
            return None

    def revoke_session(self, principal: Optional[AuthPrincipal]) -> None:
        if principal and principal.jti:
            with self._lock:
                if len(self._revoked_jtis) > 4096:
                    self._revoked_jtis.clear()
                self._revoked_jtis.add(principal.jti)
            if self._db is not None:
                exp = principal.exp or (int(time.time()) + self.settings.session_ttl_seconds)
                try:
                    self._db.revoke_session_jti(principal.jti, exp)
                except Exception:
                    pass

    def issue_ws_ticket(self, role: RoleType) -> str:
        ticket = secrets.token_urlsafe(24)
        expires = time.time() + 30.0
        with self._lock:
            now = time.time()
            expired_keys = [k for k, (_, exp) in self._ws_tickets.items() if exp < now]
            for k in expired_keys:
                self._ws_tickets.pop(k, None)
            self._ws_tickets[ticket] = (role, expires)
        return ticket

    def consume_ws_ticket(self, ticket: Optional[str]) -> Optional[AuthPrincipal]:
        if not ticket:
            return None
        with self._lock:
            entry = self._ws_tickets.pop(ticket, None)
        if not entry:
            return None
        role, exp = entry
        if exp < time.time():
            return None
        return AuthPrincipal(role=role, method="ws_ticket")

    def authenticate_headers_and_cookies(
        self,
        *,
        authorization: Optional[str],
        x_token: Optional[str],
        session_cookie: Optional[str],
        ws_ticket: Optional[str] = None,
    ) -> Optional[AuthPrincipal]:
        if not self.auth_required:
            return AuthPrincipal(role="operator", method="local_loopback")

        if authorization:
            parts = authorization.strip().split(" ", 1)
            if len(parts) == 2 and parts[0].lower() == "bearer":
                role = self.verify_raw_token(parts[1])
                if role:
                    return AuthPrincipal(role=role, method="bearer_token")

        if x_token:
            role = self.verify_raw_token(x_token)
            if role:
                return AuthPrincipal(role=role, method="header_token")

        if ws_ticket:
            p = self.consume_ws_ticket(ws_ticket)
            if p:
                return p

        if session_cookie:
            p = self.verify_session_cookie(session_cookie)
            if p:
                return p

        return None

    def check_login_rate_limit(self, client_ip: str) -> bool:
        """Return True if login attempt is permitted, False if rate-limited (>10 failures in 60s)."""
        now = time.time()
        key = client_ip or "unknown"
        with self._lock:
            q = self._failed_attempts.get(key)
            if not q:
                return True
            while q and (now - q[0]) > 60.0:
                q.popleft()
            return len(q) < 10

    def record_login_failure(self, client_ip: str) -> None:
        now = time.time()
        key = client_ip or "unknown"
        with self._lock:
            q = self._failed_attempts.setdefault(key, deque())
            while q and (now - q[0]) > 60.0:
                q.popleft()
            q.append(now)

    def clear_login_failures(self, client_ip: str) -> None:
        with self._lock:
            self._failed_attempts.pop(client_ip or "unknown", None)


def is_public_unauthenticated_http_route(method: str, path: str) -> bool:
    """
    Routes reachable without credentials in `token` mode:
    - Minimal liveness/health/session probes (which redact sensitive metadata until authenticated)
    - Auth login/logout
    - Static SPA shell (`/` and `/assets/*`) so browser users can enter credentials
    """
    m = method.upper()
    if m == "OPTIONS":
        return True
    if m == "GET" and path in ("/api/ready", "/api/health", "/api/auth/session"):
        return True
    if m == "POST" and path in ("/api/auth/login", "/api/auth/logout"):
        return True
    # Non-API routes (SPA HTML & static assets)
    if m == "GET" and not path.startswith(("/api/", "/ws/", "/docs", "/redoc", "/openapi.json")):
        return True
    return False


def is_authorized_for_role(method: str, path: str, role: RoleType) -> bool:
    """
    Enforce RBAC authorization across filesystem, artifact, profile, and reconciliation routes.
    `operator` has full access; `viewer` is strictly read-only on persisted runs/diffs/artifacts/profiles
    and cannot browse local filesystems, trigger runs, generate demos, or mutate profiles.
    """
    if role == "operator":
        return True

    m = method.upper()
    if m == "POST" and path in ("/api/auth/ws-ticket", "/api/system/refresh-cache"):
        return True
    if m != "GET":
        return False

    # Viewer read-only allowlist (excludes /api/fs/*)
    if path in ("/api/health", "/api/ready", "/api/auth/session", "/api/runs", "/api/runs/compare", "/api/profiles"):
        return True
    if path.startswith("/api/runs/") or path.startswith("/api/profiles/"):
        return True
    return False
