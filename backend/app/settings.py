"""Local-first runtime, storage, resource, authentication, and network-boundary settings."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from backend.recon_engine import ConfigurationError

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _default_workspace_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _parse_csv_env(name: str) -> List[str]:
    raw = os.environ.get(name, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass
class AppSettings:
    host: str = field(default_factory=lambda: os.environ.get("RECONFORGE_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(os.environ.get("RECONFORGE_PORT", "8000")))
    workspace_root: Path = field(default_factory=_default_workspace_root)
    data_root: Path = field(default_factory=lambda: Path(os.environ.get("RECONFORGE_DATA_ROOT", str(_default_workspace_root() / "data"))))
    runs_root: Path = field(default_factory=lambda: Path(os.environ.get("RECONFORGE_RUNS_ROOT", str(_default_workspace_root() / "runs"))))
    extra_input_roots: List[Path] = field(default_factory=list)
    max_concurrent_runs: int = field(default_factory=lambda: max(1, int(os.environ.get("RECONFORGE_MAX_CONCURRENT_RUNS", "2"))))
    default_worker_memory: str = field(default_factory=lambda: os.environ.get("RECONFORGE_WORKER_MEMORY", "2GB"))

    # Authentication & network exposure settings
    auth_mode: Optional[str] = field(default_factory=lambda: os.environ.get("RECONFORGE_AUTH_MODE") or None)
    auth_token: Optional[str] = field(default_factory=lambda: os.environ.get("RECONFORGE_AUTH_TOKEN") or None)
    readonly_token: Optional[str] = field(default_factory=lambda: os.environ.get("RECONFORGE_READONLY_TOKEN") or None)
    auth_token_file: Optional[Path] = field(
        default_factory=lambda: Path(os.environ["RECONFORGE_AUTH_TOKEN_FILE"])
        if os.environ.get("RECONFORGE_AUTH_TOKEN_FILE")
        else None
    )
    auth_auto_init: bool = field(default_factory=lambda: os.environ.get("RECONFORGE_AUTH_AUTO_INIT", "0") == "1")
    session_ttl_seconds: int = field(default_factory=lambda: max(300, int(os.environ.get("RECONFORGE_SESSION_TTL_SECONDS", "28800"))))
    trust_proxy_headers: bool = field(default_factory=lambda: os.environ.get("RECONFORGE_TRUST_PROXY_HEADERS", "0") == "1")
    max_request_bytes: int = field(default_factory=lambda: max(4096, int(os.environ.get("RECONFORGE_MAX_REQUEST_BYTES", str(2 * 1024 * 1024)))))
    min_free_disk_mb: int = field(default_factory=lambda: max(0, int(os.environ.get("RECONFORGE_MIN_FREE_DISK_MB", "100"))))
    log_format: str = field(default_factory=lambda: os.environ.get("RECONFORGE_LOG_FORMAT", "text").strip().lower())

    allowed_origins: List[str] = field(default_factory=lambda: [
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
    ])
    allowed_hosts: List[str] = field(default_factory=lambda: [
        "127.0.0.1",
        "localhost",
        "127.0.0.1:8000",
        "localhost:8000",
        "127.0.0.1:5173",
        "localhost:5173",
        "testserver",
    ])

    def __post_init__(self) -> None:
        self.workspace_root = Path(self.workspace_root).resolve()
        self.data_root = Path(self.data_root).resolve()
        self.runs_root = Path(self.runs_root).resolve()
        if self.auth_token_file is not None:
            self.auth_token_file = Path(self.auth_token_file).resolve()

        # Always allow the actual configured local port for local/test usage
        scheme = "http"
        for h in ("127.0.0.1", "localhost"):
            origin = f"{scheme}://{h}:{self.port}"
            if origin not in self.allowed_origins:
                self.allowed_origins.append(origin)
            host_port = f"{h}:{self.port}"
            if host_port not in self.allowed_hosts:
                self.allowed_hosts.append(host_port)

        # Operator-configured hosts/origins for authenticated TLS reverse-proxy deployments
        for extra_host in _parse_csv_env("RECONFORGE_ALLOWED_HOSTS"):
            if extra_host not in self.allowed_hosts:
                self.allowed_hosts.append(extra_host)
        for extra_origin in _parse_csv_env("RECONFORGE_ALLOWED_ORIGINS"):
            if extra_origin not in self.allowed_origins:
                self.allowed_origins.append(extra_origin)

        # Normalize and enforce fail-closed authentication mode
        raw_mode = (self.auth_mode or "").strip().lower()
        has_token_cfg = bool(
            (self.auth_token and self.auth_token.strip())
            or (self.readonly_token and self.readonly_token.strip())
            or self.auth_token_file is not None
        )
        if not raw_mode:
            if not self.is_loopback_only or has_token_cfg:
                self.auth_mode = "token"
            else:
                self.auth_mode = "local_loopback"
        elif raw_mode in ("token", "local_loopback"):
            self.auth_mode = raw_mode
        else:
            raise ConfigurationError(
                f"Invalid RECONFORGE_AUTH_MODE={self.auth_mode!r}; expected 'token' or 'local_loopback'."
            )

        if not self.is_loopback_only and self.auth_mode != "token":
            raise ConfigurationError(
                f"Refusing to run in {self.auth_mode!r} mode on non-loopback host {self.host!r}. "
                "Non-loopback listeners must use RECONFORGE_AUTH_MODE=token with a strong RECONFORGE_AUTH_TOKEN."
            )

        env_roots = os.environ.get("RECONFORGE_ALLOWED_ROOTS", "")
        parsed_extra: List[Path] = [Path(p).resolve() for p in self.extra_input_roots]
        if env_roots.strip():
            for raw in env_roots.split(os.pathsep):
                if raw.strip():
                    parsed_extra.append(Path(raw.strip()).resolve())
        self.extra_input_roots = parsed_extra

    @property
    def sqlite_path(self) -> Path:
        return self.data_root / "reconforge.sqlite3"

    @property
    def profiles_dir(self) -> Path:
        return self.data_root / "profiles"

    @property
    def demo_dir(self) -> Path:
        return self.data_root / "demo_8feed"

    @property
    def frontend_dist_dir(self) -> Path:
        return self.workspace_root / "frontend" / "dist"

    @property
    def is_loopback_only(self) -> bool:
        return self.host.strip().lower() in LOOPBACK_HOSTS

    @property
    def auth_required(self) -> bool:
        return self.auth_mode == "token"

    def allowed_filesystem_roots(self) -> List[Path]:
        """Explicit allowlist of browsable/inspectable local roots (resolved, deduplicated)."""
        candidates = [self.workspace_root, self.data_root, self.runs_root] + list(self.extra_input_roots)
        unique: List[Path] = []
        seen = set()
        for c in candidates:
            rc = c.resolve()
            key = os.path.normcase(str(rc))
            if key not in seen:
                seen.add(key)
                unique.append(rc)
        return unique

    def ensure_directories(self) -> None:
        self.data_root.mkdir(parents=True, exist_ok=True)
        self.runs_root.mkdir(parents=True, exist_ok=True)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
