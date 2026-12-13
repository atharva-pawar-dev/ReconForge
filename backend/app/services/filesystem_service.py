"""Allowlisted local filesystem browser and path-boundary enforcement."""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.recon_engine import is_candidate_data_file

from ..settings import AppSettings


class PathAccessDeniedError(PermissionError):
    """Raised when a requested path escapes the configured local allowlist roots."""


class FilesystemService:
    def __init__(self, settings: AppSettings):
        self._settings = settings

    def _is_within_root(self, candidate: Path, root: Path) -> bool:
        try:
            cand_norm = Path(os.path.normcase(str(candidate)))
            root_norm = Path(os.path.normcase(str(root)))
            cand_norm.relative_to(root_norm)
            return True
        except ValueError:
            return False

    def validate_allowed_path(self, raw_path: str, *, allow_glob: bool = False) -> Path:
        """
        Resolve symlinks and relative segments and verify the target resides strictly inside
        an explicitly allowed root. Rejects traversal (`..` escaping root) and symlink escapes.
        """
        if not raw_path or not str(raw_path).strip():
            raise ValueError("Path must not be empty.")

        cleaned = str(raw_path).strip()
        if allow_glob and any(ch in cleaned for ch in ("*", "?")):
            # Validate parent directory of glob pattern
            parent_str = os.path.dirname(cleaned) or str(self._settings.workspace_root)
            allowed_parent = self.validate_allowed_path(parent_str, allow_glob=False)
            return allowed_parent / os.path.basename(cleaned)

        p = Path(cleaned)
        if not p.is_absolute():
            p = self._settings.workspace_root / p

        # Resolve symlinks strictly on existing prefix/path
        resolved = p.resolve(strict=False)
        for root in self._settings.allowed_filesystem_roots():
            if self._is_within_root(resolved, root.resolve(strict=False)):
                return resolved

        raise PathAccessDeniedError(
            "Access denied: requested path is outside configured ReconForge allowed roots."
        )

    def validate_input_spec(self, raw_spec: str, *, allow_shards: bool = False) -> str:
        """
        Validate single-file, directory, or multi-shard specifications (`dir`, `glob*`, or `;`/`,` lists)
        so neither wildcard globs nor symlinks inside allowed directories can escape configured roots.
        """
        cleaned = str(raw_spec or "").strip()
        if not cleaned:
            raise ValueError("Input path specification must not be empty.")

        if not allow_shards:
            return str(self.validate_allowed_path(cleaned, allow_glob=False))

        # Split explicit semicolon/comma lists when the combined literal path doesn't exist
        p_whole = Path(cleaned)
        if not p_whole.is_absolute():
            p_whole_resolved = (self._settings.workspace_root / p_whole)
        else:
            p_whole_resolved = p_whole
        if (";" in cleaned or "," in cleaned) and not p_whole_resolved.exists():
            parts = [p.strip() for p in re.split(r"[;,]", cleaned) if p.strip()]
            validated_parts = [self.validate_input_spec(part, allow_shards=True) for part in parts]
            return ";".join(validated_parts)

        if any(ch in cleaned for ch in ("*", "?")):
            glob_base = self.validate_allowed_path(cleaned, allow_glob=True)
            for hit in glob.glob(str(glob_base)):
                self.validate_allowed_path(hit, allow_glob=False)
            return str(glob_base)

        resolved = self.validate_allowed_path(cleaned, allow_glob=False)
        if resolved.is_dir():
            for child in resolved.iterdir():
                if child.is_file() or child.is_symlink():
                    self.validate_allowed_path(str(child), allow_glob=False)
        return str(resolved)

    def browse(self, raw_path: Optional[str] = None) -> Dict[str, Any]:
        """List directories and supported data/manifest files inside an allowlisted local directory."""
        roots = self._settings.allowed_filesystem_roots()
        roots_info = [
            {"label": r.name or str(r), "path": str(r)}
            for r in roots
            if r.exists()
        ]

        if not raw_path or not str(raw_path).strip():
            target = self._settings.data_root if self._settings.data_root.exists() else self._settings.workspace_root
        else:
            target = self.validate_allowed_path(raw_path, allow_glob=False)

        if not target.exists():
            raise FileNotFoundError(f"Directory does not exist: {target.name}")
        if not target.is_dir():
            target = target.parent

        # Check if parent is also inside an allowed root
        parent_path: Optional[str] = None
        if target.parent != target:
            try:
                valid_parent = self.validate_allowed_path(str(target.parent), allow_glob=False)
                parent_path = str(valid_parent)
            except PathAccessDeniedError:
                parent_path = None

        entries: List[Dict[str, Any]] = []
        manifest_exts = {".yaml", ".yml", ".json", ".csv"}
        hidden_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}

        for child in sorted(target.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
            if child.name.startswith(".") or child.name in hidden_dirs:
                continue
            # Reject symlinks that resolve outside allowed roots
            try:
                resolved_child = self.validate_allowed_path(str(child), allow_glob=False)
            except PathAccessDeniedError:
                continue

            if resolved_child.is_dir():
                entries.append({
                    "name": child.name,
                    "path": str(resolved_child),
                    "kind": "directory",
                    "size_bytes": 0,
                })
            elif resolved_child.is_file():
                ext = resolved_child.suffix.lower()
                if is_candidate_data_file(str(resolved_child)) or ext in manifest_exts:
                    entries.append({
                        "name": child.name,
                        "path": str(resolved_child),
                        "kind": "file",
                        "extension": ext,
                        "size_bytes": resolved_child.stat().st_size,
                    })

        return {
            "current_path": str(target),
            "parent_path": parent_path,
            "allowed_roots": roots_info,
            "entries": entries[:500],
        }
