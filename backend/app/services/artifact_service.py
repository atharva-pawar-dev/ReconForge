"""Allowlisted artifact registry and validated download path resolution."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.recon_engine import PairRunResult

from ..db import MetadataDatabase
from ..settings import AppSettings
from .filesystem_service import PathAccessDeniedError

MEDIA_TYPES = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".json": "application/json",
    ".html": "text/html; charset=utf-8",
    ".parquet": "application/octet-stream",
    ".gz": "application/gzip",
    ".log": "text/plain; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
}


class ArtifactService:
    def __init__(self, settings: AppSettings, db: MetadataDatabase):
        self._settings = settings
        self._db = db

    def build_artifact_entry(
        self,
        *,
        run_id: str,
        abs_file_path: str,
        kind: str,
        pair_index: Optional[int] = None,
        feed_name: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if not abs_file_path or not os.path.isfile(abs_file_path):
            return None
        resolved = Path(abs_file_path).resolve()
        runs_root = self._settings.runs_root.resolve()
        try:
            rel_path = resolved.relative_to(runs_root).as_posix()
        except ValueError:
            return None

        ext = ".gz" if resolved.name.lower().endswith(".csv.gz") else resolved.suffix.lower()
        return {
            "artifact_id": f"art_{uuid.uuid4().hex[:14]}",
            "run_id": run_id,
            "pair_index": pair_index,
            "feed_name": feed_name,
            "kind": kind,
            "file_name": resolved.name,
            "rel_path": rel_path,
            "media_type": MEDIA_TYPES.get(ext, "application/octet-stream"),
            "size_bytes": resolved.stat().st_size,
        }

    def collect_pair_artifacts(self, run_id: str, pair: PairRunResult) -> List[Dict[str, Any]]:
        candidates = [
            ("pair_excel", pair.excel_report),
            ("summary_json", pair.summary_json),
            ("audit_html", pair.audit_html_path),
            ("full_diffs_parquet", pair.full_diffs_path),
            ("ingestion_issues", pair.ingestion_issues_path),
            ("execution_log", pair.log_path),
        ]
        # Also generate a .csv.gz full diff sibling if full_diffs_path is parquet so both Parquet and CSV.GZ are downloadable!
        if pair.full_diffs_path and os.path.isfile(pair.full_diffs_path) and pair.full_diffs_path.lower().endswith(".parquet"):
            csvgz_path = pair.full_diffs_path[: -len(".parquet")] + ".csv.gz"
            if not os.path.exists(csvgz_path):
                try:
                    import duckdb
                    from backend.recon_engine import qlit
                    con = duckdb.connect(":memory:")
                    try:
                        con.execute(
                            f"COPY (SELECT * FROM read_parquet({qlit(pair.full_diffs_path)})) "
                            f"TO {qlit(csvgz_path)} (FORMAT CSV, HEADER TRUE, COMPRESSION GZIP)"
                        )
                    finally:
                        con.close()
                except Exception:
                    pass
            if os.path.isfile(csvgz_path):
                candidates.append(("full_diffs_csv_gz", csvgz_path))

        entries: List[Dict[str, Any]] = []
        for kind, fpath in candidates:
            entry = self.build_artifact_entry(
                run_id=run_id,
                abs_file_path=fpath,
                kind=kind,
                pair_index=pair.index,
                feed_name=pair.feed_name,
            )
            if entry:
                entries.append(entry)
        return entries

    def list_artifacts(self, run_id: str) -> List[Dict[str, Any]]:
        run = self._db.get_run(run_id, include_details=False)
        if not run:
            raise KeyError(f"Run {run_id!r} not found.")
        return self._db.list_run_artifacts(run_id)

    def resolve_download(self, run_id: str, artifact_id: str) -> Tuple[Path, str, str]:
        """
        Validate `artifact_id` belongs to `run_id` in the allowlisted manifest and resolves
        to a regular non-symlink file strictly beneath `settings.runs_root`.
        """
        rec = self._db.get_artifact_record(run_id, artifact_id)
        if not rec:
            raise KeyError(f"Artifact {artifact_id!r} not found for run {run_id!r}.")

        runs_root = self._settings.runs_root.resolve()
        candidate = (runs_root / rec["rel_path"]).resolve()

        try:
            Path(os.path.normcase(str(candidate))).relative_to(Path(os.path.normcase(str(runs_root))))
        except ValueError as exc:
            raise PathAccessDeniedError("Artifact path escaped configured runs root.") from exc

        raw_unres = runs_root / rec["rel_path"]
        if raw_unres.is_symlink():
            raise PathAccessDeniedError("Symlinked artifacts are disallowed.")
        if not candidate.is_file():
            raise FileNotFoundError(f"Artifact file is missing on disk: {rec['file_name']}")

        return candidate, rec["file_name"], rec["media_type"]
