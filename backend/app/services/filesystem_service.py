"""Scoped local filesystem browser, user-authorised input grants, and path-boundary enforcement."""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from backend.recon_engine import is_candidate_data_file

from ..settings import AppSettings

if TYPE_CHECKING:
    from ..db import MetadataDatabase


class PathAccessDeniedError(PermissionError):
    """Raised when a requested path escapes ReconForge allowed roots and active user grants."""


class FilesystemService:
    def __init__(self, settings: AppSettings, db: Optional["MetadataDatabase"] = None):
        self._settings = settings
        self._db = db

    def bind_db(self, db: "MetadataDatabase") -> None:
        self._db = db

    @staticmethod
    def _is_blocked_system_root(resolved: Path) -> bool:
        """Reject bare OS root directories (`/`, Windows `SystemDrive` root like `C:\\`)."""
        norm = os.path.normcase(str(resolved))
        if norm in ("/", "\\"):
            return True
        if os.name == "nt":
            sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/") + "\\"
            if norm == os.path.normcase(sys_drive):
                return True
        return False

    def _is_within_root(self, candidate: Path, root: Path) -> bool:
        try:
            cand_norm = Path(os.path.normcase(str(candidate)))
            root_norm = Path(os.path.normcase(str(root)))
            cand_norm.relative_to(root_norm)
            return True
        except ValueError:
            return False

    def _active_grants(self) -> List[Dict[str, Any]]:
        if self._db is None:
            return []
        try:
            return self._db.list_authorized_locations()
        except Exception:
            return []

    def _find_matching_grant(
        self, resolved: Path, grants: Optional[List[Dict[str, Any]]] = None
    ) -> Optional[Dict[str, Any]]:
        items = grants if grants is not None else self._active_grants()
        resolved_norm = os.path.normcase(str(resolved))
        # Prefer explicit exact file or directory matches cleanly
        for g in items:
            gp = Path(g["path"]).resolve(strict=False)
            if g.get("kind") == "directory":
                if self._is_within_root(resolved, gp):
                    return g
            else:
                if resolved_norm == os.path.normcase(str(gp)):
                    return g
        return None

    def authorize_path(
        self,
        raw_path: str,
        *,
        kind: Optional[str] = None,
        source: str = "native_picker",
    ) -> Dict[str, Any]:
        """
        Validate canonical local path existence and type, reject bare OS roots and traversal,
        and record an explicitly user-authorised file or directory subtree grant.
        """
        if not raw_path or not str(raw_path).strip():
            raise ValueError("Selected path must not be empty.")
        if self._db is None:
            raise RuntimeError("Metadata database is not attached to FilesystemService.")

        p = Path(str(raw_path).strip())
        if not p.is_absolute():
            raise PathAccessDeniedError("Only absolute canonical paths may be authorised.")

        resolved = p.resolve(strict=True)
        if resolved.is_dir():
            resolved_kind = "directory"
        elif resolved.is_file():
            resolved_kind = "file"
        else:
            raise ValueError("Selected path must be a regular local file or directory.")

        if kind and kind in ("file", "directory") and resolved_kind != kind:
            raise ValueError(f"Expected {kind}, but selected path is a {resolved_kind}.")

        if resolved_kind == "directory" and self._is_blocked_system_root(resolved):
            raise PathAccessDeniedError(
                "Authorising the operating system drive root is not permitted. "
                "Select a specific folder or subfolder instead."
            )

        label = resolved.name or str(resolved)
        return self._db.upsert_authorized_location(
            path=str(resolved),
            kind=resolved_kind,
            source=source,
            label=label,
        )

    def list_grants(self) -> Dict[str, Any]:
        user_grants: List[Dict[str, Any]] = []
        for g in self._active_grants():
            p = Path(g["path"])
            exists = False
            try:
                exists = p.exists()
            except OSError:
                exists = False
            user_grants.append(
                {
                    **g,
                    "exists": exists,
                }
            )

        configured_roots: List[Dict[str, Any]] = []
        for r in self._settings.allowed_filesystem_roots():
            rc = r.resolve(strict=False)
            configured_roots.append(
                {
                    "label": rc.name or str(rc),
                    "path": str(rc),
                    "exists": rc.exists(),
                }
            )
        return {
            "grants": user_grants,
            "configured_roots": configured_roots,
        }

    def revoke_grant(self, grant_id: str) -> bool:
        if self._db is None:
            return False
        return self._db.revoke_authorized_location(grant_id)

    def validate_allowed_path(
        self,
        raw_path: str,
        *,
        allow_glob: bool = False,
        touch_grant: bool = False,
    ) -> Path:
        """
        Resolve symlinks and relative segments and verify the target resides strictly inside
        a configured allowed root OR an active user-authorised file/directory grant.
        Rejects traversal (`..` escaping scope) and symlink escapes.
        """
        if not raw_path or not str(raw_path).strip():
            raise ValueError("Path must not be empty.")

        cleaned = str(raw_path).strip()
        if allow_glob and any(ch in cleaned for ch in ("*", "?")):
            # Validate parent directory of glob pattern (requires directory-level grant/root)
            parent_str = os.path.dirname(cleaned) or str(self._settings.workspace_root)
            allowed_parent = self.validate_allowed_path(
                parent_str, allow_glob=False, touch_grant=touch_grant
            )
            return allowed_parent / os.path.basename(cleaned)

        p = Path(cleaned)
        if not p.is_absolute():
            p = self._settings.workspace_root / p

        # Resolve symlinks strictly on existing prefix/path
        resolved = p.resolve(strict=False)
        for root in self._settings.allowed_filesystem_roots():
            if self._is_within_root(resolved, root.resolve(strict=False)):
                return resolved

        grant = self._find_matching_grant(resolved)
        if grant is not None:
            if touch_grant and self._db is not None:
                try:
                    self._db.touch_authorized_location(grant["grant_id"])
                except Exception:
                    pass
            return resolved

        raise PathAccessDeniedError(
            "Access denied: requested path is outside ReconForge authorised locations. "
            "Use Browse (native Windows Explorer) to authorise this file or folder, "
            "or set RECONFORGE_ALLOWED_ROOTS for headless/server paths."
        )

    def validate_input_spec(self, raw_spec: str, *, allow_shards: bool = False) -> str:
        """
        Validate single-file, directory, or multi-shard specifications (`dir`, `glob*`, or `;`/`,` lists)
        so neither wildcard globs nor symlinks inside allowed directories can escape configured/authorised scopes.
        """
        cleaned = str(raw_spec or "").strip()
        if not cleaned:
            raise ValueError("Input path specification must not be empty.")

        if not allow_shards:
            return str(self.validate_allowed_path(cleaned, allow_glob=False, touch_grant=True))

        # Split explicit semicolon/comma lists when the combined literal path doesn't exist
        p_whole = Path(cleaned)
        if not p_whole.is_absolute():
            p_whole_resolved = self._settings.workspace_root / p_whole
        else:
            p_whole_resolved = p_whole
        if (";" in cleaned or "," in cleaned) and not p_whole_resolved.exists():
            parts = [p.strip() for p in re.split(r"[;,]", cleaned) if p.strip()]
            validated_parts = [self.validate_input_spec(part, allow_shards=True) for part in parts]
            return ";".join(validated_parts)

        if any(ch in cleaned for ch in ("*", "?")):
            glob_base = self.validate_allowed_path(cleaned, allow_glob=True, touch_grant=True)
            for hit in glob.glob(str(glob_base)):
                self.validate_allowed_path(hit, allow_glob=False)
            return str(glob_base)

        resolved = self.validate_allowed_path(cleaned, allow_glob=False, touch_grant=True)
        if resolved.is_dir():
            for child in resolved.iterdir():
                if child.is_file() or child.is_symlink():
                    self.validate_allowed_path(str(child), allow_glob=False)
        return str(resolved)

    def browse(self, raw_path: Optional[str] = None) -> Dict[str, Any]:
        """List directories and supported data/manifest files inside allowlisted roots and authorised folders."""
        roots = self._settings.allowed_filesystem_roots()
        grants = self._active_grants()

        roots_info: List[Dict[str, str]] = []
        seen_roots = set()
        for r in roots:
            rc = r.resolve(strict=False)
            k = os.path.normcase(str(rc))
            if rc.exists() and k not in seen_roots:
                seen_roots.add(k)
                roots_info.append({"label": rc.name or str(rc), "path": str(rc), "source": "workspace"})

        authorized_files: List[Dict[str, Any]] = []
        manifest_exts = {".yaml", ".yml", ".json", ".csv"}

        for g in grants:
            gp = Path(g["path"]).resolve(strict=False)
            if not gp.exists():
                continue
            if g.get("kind") == "directory" and gp.is_dir():
                k = os.path.normcase(str(gp))
                if k not in seen_roots:
                    seen_roots.add(k)
                    roots_info.append(
                        {
                            "label": f"{g.get('label') or gp.name or str(gp)} ({gp.drive})"
                            if getattr(gp, "drive", "")
                            else str(g.get("label") or gp.name or gp),
                            "path": str(gp),
                            "source": "authorized",
                        }
                    )
            elif g.get("kind") == "file" and gp.is_file():
                ext = gp.suffix.lower()
                if is_candidate_data_file(str(gp)) or ext in manifest_exts:
                    authorized_files.append(
                        {
                            "name": gp.name,
                            "path": str(gp),
                            "kind": "file",
                            "extension": ext,
                            "size_bytes": gp.stat().st_size,
                            "grant_id": g.get("grant_id"),
                        }
                    )

        if not raw_path or not str(raw_path).strip():
            target = (
                self._settings.data_root
                if self._settings.data_root.exists()
                else self._settings.workspace_root
            )
        else:
            target = self.validate_allowed_path(raw_path, allow_glob=False)

        if not target.exists():
            raise FileNotFoundError(f"Directory does not exist: {target.name}")
        if not target.is_dir():
            # Strictly require parent folder authorisation before listing parent directory contents!
            target = self.validate_allowed_path(str(target.parent), allow_glob=False)

        # Check if parent is also inside an allowed root or directory grant
        parent_path: Optional[str] = None
        if target.parent != target:
            try:
                valid_parent = self.validate_allowed_path(str(target.parent), allow_glob=False)
                parent_path = str(valid_parent)
            except PathAccessDeniedError:
                parent_path = None

        entries: List[Dict[str, Any]] = []
        hidden_dirs = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}

        for child in sorted(target.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
            if child.name.startswith(".") or child.name in hidden_dirs:
                continue
            # Reject symlinks that resolve outside allowed roots / active grants
            try:
                resolved_child = self.validate_allowed_path(str(child), allow_glob=False)
            except PathAccessDeniedError:
                continue

            if resolved_child.is_dir():
                entries.append(
                    {
                        "name": child.name,
                        "path": str(resolved_child),
                        "kind": "directory",
                        "size_bytes": 0,
                    }
                )
            elif resolved_child.is_file():
                ext = resolved_child.suffix.lower()
                if is_candidate_data_file(str(resolved_child)) or ext in manifest_exts:
                    entries.append(
                        {
                            "name": child.name,
                            "path": str(resolved_child),
                            "kind": "file",
                            "extension": ext,
                            "size_bytes": resolved_child.stat().st_size,
                        }
                    )

        return {
            "current_path": str(target),
            "parent_path": parent_path,
            "allowed_roots": roots_info,
            "authorized_files": authorized_files,
            "entries": entries[:500],
        }
