"""Local-only native Windows File Explorer picker bridge with scoped user-grant persistence."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..settings import AppSettings
from .filesystem_service import FilesystemService


class NativePickerUnavailableError(PermissionError):
    """Raised when the native Windows picker cannot run in the current runtime/network context."""


_FILTER_PRESETS: Dict[str, List[Tuple[str, str]]] = {
    "data": [
        (
            "ReconForge Supported Datasets",
            "*.csv;*.tsv;*.psv;*.txt;*.dat;*.file;*.parquet;*.pq;*.jsonl;*.ndjson;*.json;*.xlsx;*.xls;*.gz;*.zst;*.zstd",
        ),
        ("Delimited Text & Compressed", "*.csv;*.tsv;*.psv;*.txt;*.dat;*.gz;*.zst;*.zstd"),
        ("Excel Workbooks", "*.xlsx;*.xls"),
        ("Parquet & JSONL", "*.parquet;*.pq;*.jsonl;*.ndjson;*.json"),
        ("All Files", "*.*"),
    ],
    "manifest": [
        ("Batch Manifest Files", "*.yaml;*.yml;*.json;*.csv"),
        ("All Files", "*.*"),
    ],
    "any": [
        ("All Files", "*.*"),
    ],
}

_DIALOG_SUBPROCESS_SCRIPT = """
import json, sys, tkinter as tk
from tkinter import filedialog

req = json.loads(sys.stdin.read())
root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except Exception:
    pass
root.update_idletasks()

kind = req["kind"]
title = req["title"]
initialdir = req.get("initialdir") or None
if kind == "directory":
    selected = filedialog.askdirectory(parent=root, title=title, initialdir=initialdir, mustexist=True)
else:
    filetypes = [tuple(pair) for pair in req.get("filetypes", [("All Files", "*.*")])]
    selected = filedialog.askopenfilename(parent=root, title=title, initialdir=initialdir, filetypes=filetypes)

root.destroy()
print(json.dumps({"path": selected or None}))
"""


def _invoke_windows_tk_dialog(
    *,
    kind: str,
    filter_preset: str,
    initial_dir: Optional[str],
    title: str,
) -> Optional[str]:
    payload = {
        "kind": kind,
        "title": title,
        "initialdir": initial_dir,
        "filetypes": _FILTER_PRESETS.get(filter_preset, _FILTER_PRESETS["any"]),
    }
    proc = subprocess.run(
        [sys.executable, "-c", _DIALOG_SUBPROCESS_SCRIPT],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Native Windows file dialog failed (exit {proc.returncode}): {err or 'unknown error'}")
    out_lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if not out_lines:
        return None
    parsed = json.loads(out_lines[-1])
    raw_path = parsed.get("path")
    return str(raw_path).strip() if raw_path else None


def is_native_picker_supported(settings: AppSettings) -> bool:
    return sys.platform == "win32" and settings.is_loopback_only


def pick_native_path(
    *,
    settings: AppSettings,
    fs: FilesystemService,
    client_is_loopback: bool,
    kind: str,
    filter_preset: str = "data",
    initial_path: Optional[str] = None,
    title: Optional[str] = None,
) -> Dict[str, Any]:
    if not is_native_picker_supported(settings) or not client_is_loopback:
        raise NativePickerUnavailableError(
            "Native Windows file picker is restricted to local Windows loopback sessions. "
            "Use the Workspace File Browser instead."
        )

    safe_initial_dir: Optional[str] = None
    if initial_path and str(initial_path).strip():
        try:
            cand = Path(str(initial_path).strip()).resolve(strict=False)
            cand_dir = cand if cand.is_dir() else cand.parent
            if cand_dir.is_dir():
                safe_initial_dir = str(cand_dir)
        except OSError:
            safe_initial_dir = None

    if safe_initial_dir is None:
        downloads_dir = Path.home() / "Downloads"
        if downloads_dir.is_dir():
            safe_initial_dir = str(downloads_dir)
        else:
            default_dir = settings.data_root if settings.data_root.exists() else settings.workspace_root
            safe_initial_dir = str(default_dir)

    clean_title = (title or ("Select Folder" if kind == "directory" else "Select File")).strip()[:120]
    selected_raw = _invoke_windows_tk_dialog(
        kind=kind,
        filter_preset=filter_preset,
        initial_dir=safe_initial_dir,
        title=clean_title,
    )

    if not selected_raw:
        return {
            "cancelled": True,
            "path": None,
            "name": None,
            "kind": kind,
            "size_bytes": None,
            "grant_id": None,
        }

    # Explicitly authorise the local user-selected file or folder subtree
    # (validates existence, canonical symlink target, kind match, and blocks OS root)
    grant = fs.authorize_path(selected_raw, kind=kind, source="native_picker")
    resolved = Path(grant["path"])
    resolved_kind = "directory" if resolved.is_dir() else "file"
    size_bytes = resolved.stat().st_size if resolved.is_file() else 0
    return {
        "cancelled": False,
        "path": str(resolved),
        "name": resolved.name or str(resolved),
        "kind": resolved_kind,
        "size_bytes": size_bytes,
        "grant_id": grant["grant_id"],
    }
