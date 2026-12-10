"""Local-first runtime, storage, resource, and security settings for ReconForge API."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List


def _default_workspace_root() -> Path:
    return Path(__file__).resolve().parents[2]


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

        # Always allow the actual configured port (e.g. non-default ports for tests / side-by-side instances)
        scheme = "http"
        for h in ("127.0.0.1", "localhost"):
            origin = f"{scheme}://{h}:{self.port}"
            if origin not in self.allowed_origins:
                self.allowed_origins.append(origin)
            host_port = f"{h}:{self.port}"
            if host_port not in self.allowed_hosts:
                self.allowed_hosts.append(host_port)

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
        return self.host.strip().lower() in ("127.0.0.1", "localhost", "::1")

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
