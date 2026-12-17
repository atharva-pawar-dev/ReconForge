"""SQLite WAL schema, migrations, state-transition enforcement, and transactional repositories."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

LATEST_SCHEMA_VERSION = 4

RUN_STATES = (
    "QUEUED",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "CANCEL_REQUESTED",
    "CANCELLED",
    "INTERRUPTED",
)

TERMINAL_RUN_STATES = {"SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"}

VALID_STATE_TRANSITIONS = {
    "QUEUED": {"RUNNING", "CANCEL_REQUESTED", "CANCELLED", "FAILED", "INTERRUPTED"},
    "RUNNING": {"SUCCEEDED", "FAILED", "CANCEL_REQUESTED", "CANCELLED", "INTERRUPTED"},
    "CANCEL_REQUESTED": {"CANCELLED", "SUCCEEDED", "FAILED", "INTERRUPTED"},
    "SUCCEEDED": set(),
    "FAILED": set(),
    "CANCELLED": set(),
    "INTERRUPTED": set(),
}


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class MetadataDatabase:
    """Thread-safe SQLite metadata repository (WAL mode; never stores bulk diff rows)."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")
        con.execute("PRAGMA busy_timeout = 10000")
        con.execute("PRAGMA foreign_keys = ON")
        return con

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        con = self._connect()
        try:
            yield con
        finally:
            con.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._write_lock:
            con = self._connect()
            try:
                con.execute("BEGIN IMMEDIATE")
                yield con
                con.commit()
            except Exception:
                con.rollback()
                raise
            finally:
                con.close()

    def _create_pre_migration_backup(self, from_version: int) -> Path:
        bak_path = self.db_path.with_name(f"{self.db_path.name}.pre_v{from_version}_to_v{LATEST_SCHEMA_VERSION}.bak")
        src_con = sqlite3.connect(str(self.db_path), timeout=15.0)
        dst_con = sqlite3.connect(str(bak_path), timeout=15.0)
        try:
            src_con.backup(dst_con)
        finally:
            dst_con.close()
            src_con.close()
        return bak_path

    def initialize(self, *, backup_before_migrate: bool = True) -> int:
        """Apply idempotent non-destructive schema migrations and recover any interrupted runs on startup."""
        with self._write_lock:
            with self.transaction() as pre_con:
                pre_con.execute(
                    "CREATE TABLE IF NOT EXISTS schema_migrations ("
                    "  version INTEGER PRIMARY KEY, "
                    "  applied_at TEXT NOT NULL"
                    ")"
                )
                cur_ver_row = pre_con.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
                cur_ver = int(cur_ver_row[0]) if cur_ver_row else 0

            if backup_before_migrate and 0 < cur_ver < LATEST_SCHEMA_VERSION and self.db_path.is_file():
                self._create_pre_migration_backup(cur_ver)

        with self.transaction() as con:
            cur_ver_row = con.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
            cur_ver = int(cur_ver_row[0]) if cur_ver_row else 0

            if cur_ver < 1:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS runs (
                        run_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        mode TEXT NOT NULL,
                        status TEXT NOT NULL,
                        outcome TEXT,
                        exit_code INTEGER,
                        profile_id TEXT,
                        config_json TEXT NOT NULL,
                        config_fingerprint TEXT NOT NULL,
                        engine_version TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        ended_at TEXT,
                        elapsed_seconds REAL NOT NULL DEFAULT 0,
                        total_pairs INTEGER NOT NULL DEFAULT 0,
                        completed_pairs INTEGER NOT NULL DEFAULT 0,
                        passed_pairs INTEGER NOT NULL DEFAULT 0,
                        failed_pairs INTEGER NOT NULL DEFAULT 0,
                        error_pairs INTEGER NOT NULL DEFAULT 0,
                        unpaired_count INTEGER NOT NULL DEFAULT 0,
                        source_rows INTEGER NOT NULL DEFAULT 0,
                        target_rows INTEGER NOT NULL DEFAULT 0,
                        unique_keys_evaluated INTEGER NOT NULL DEFAULT 0,
                        matched_records INTEGER NOT NULL DEFAULT 0,
                        total_discrepancies INTEGER NOT NULL DEFAULT 0,
                        overall_match_rate_pct REAL NOT NULL DEFAULT 0,
                        output_dir TEXT NOT NULL,
                        summary_json TEXT,
                        error_message TEXT
                    );
                    CREATE INDEX IF NOT EXISTS idx_runs_created_at ON runs(created_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);

                    CREATE TABLE IF NOT EXISTS run_pairs (
                        run_id TEXT NOT NULL,
                        pair_index INTEGER NOT NULL,
                        feed_name TEXT NOT NULL,
                        status TEXT NOT NULL,
                        source_file TEXT NOT NULL,
                        target_file TEXT NOT NULL,
                        keys_json TEXT NOT NULL,
                        source_rows INTEGER NOT NULL DEFAULT 0,
                        target_rows INTEGER NOT NULL DEFAULT 0,
                        unique_keys_evaluated INTEGER NOT NULL DEFAULT 0,
                        matched INTEGER NOT NULL DEFAULT 0,
                        value_mismatch INTEGER NOT NULL DEFAULT 0,
                        only_in_src INTEGER NOT NULL DEFAULT 0,
                        only_in_tgt INTEGER NOT NULL DEFAULT 0,
                        duplicates_src INTEGER NOT NULL DEFAULT 0,
                        duplicates_tgt INTEGER NOT NULL DEFAULT 0,
                        invalid_keys_src INTEGER NOT NULL DEFAULT 0,
                        invalid_keys_tgt INTEGER NOT NULL DEFAULT 0,
                        quarantined_rows INTEGER NOT NULL DEFAULT 0,
                        repaired_rows INTEGER NOT NULL DEFAULT 0,
                        total_discrepancies INTEGER NOT NULL DEFAULT 0,
                        key_match_rate_pct REAL NOT NULL DEFAULT 0,
                        overall_match_rate_pct REAL NOT NULL DEFAULT 0,
                        schema_drift_count INTEGER NOT NULL DEFAULT 0,
                        elapsed_seconds REAL NOT NULL DEFAULT 0,
                        diff_db_path TEXT,
                        detail_json TEXT NOT NULL,
                        PRIMARY KEY (run_id, pair_index),
                        FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS run_artifacts (
                        artifact_id TEXT PRIMARY KEY,
                        run_id TEXT NOT NULL,
                        pair_index INTEGER,
                        feed_name TEXT,
                        kind TEXT NOT NULL,
                        file_name TEXT NOT NULL,
                        rel_path TEXT NOT NULL,
                        media_type TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                    );
                    CREATE INDEX IF NOT EXISTS idx_artifacts_run ON run_artifacts(run_id);

                    CREATE TABLE IF NOT EXISTS run_events (
                        run_id TEXT NOT NULL,
                        seq INTEGER NOT NULL,
                        schema_version TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        timestamp TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        PRIMARY KEY (run_id, seq),
                        FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE
                    );

                    CREATE TABLE IF NOT EXISTS profiles (
                        profile_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        description TEXT NOT NULL DEFAULT '',
                        version INTEGER NOT NULL DEFAULT 1,
                        schema_version TEXT NOT NULL DEFAULT '2.0',
                        rules_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    """
                )
                con.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (1, ?)",
                    (utc_now_iso(),),
                )

            if cur_ver < 2:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS revoked_sessions (
                        jti TEXT PRIMARY KEY,
                        exp INTEGER NOT NULL,
                        revoked_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_revoked_exp ON revoked_sessions(exp);

                    CREATE TABLE IF NOT EXISTS audit_events (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        category TEXT NOT NULL,
                        action TEXT NOT NULL,
                        outcome TEXT NOT NULL,
                        actor_role TEXT NOT NULL,
                        client_ip TEXT NOT NULL,
                        request_id TEXT,
                        resource_id TEXT,
                        detail_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_events(timestamp DESC);
                    """
                )
                con.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (2, ?)",
                    (utc_now_iso(),),
                )

            if cur_ver < 3:
                con.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS authorized_locations (
                        grant_id TEXT PRIMARY KEY,
                        path TEXT NOT NULL UNIQUE,
                        kind TEXT NOT NULL,
                        source TEXT NOT NULL,
                        label TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        last_used_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_auth_loc_kind ON authorized_locations(kind);
                    CREATE INDEX IF NOT EXISTS idx_auth_loc_last_used ON authorized_locations(last_used_at DESC);
                    """
                )
                con.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (3, ?)",
                    (utc_now_iso(),),
                )

            if cur_ver < 4:
                existing_cols = {
                    str(r["name"]).lower()
                    for r in con.execute("PRAGMA table_info(runs)").fetchall()
                }
                if "rerun_of_run_id" not in existing_cols:
                    con.execute("ALTER TABLE runs ADD COLUMN rerun_of_run_id TEXT")
                if "idempotency_key" not in existing_cols:
                    con.execute("ALTER TABLE runs ADD COLUMN idempotency_key TEXT")
                if "input_manifest_json" not in existing_cols:
                    con.execute("ALTER TABLE runs ADD COLUMN input_manifest_json TEXT")
                con.executescript(
                    """
                    CREATE INDEX IF NOT EXISTS idx_runs_rerun_of ON runs(rerun_of_run_id);
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_runs_idempotency
                        ON runs(idempotency_key) WHERE idempotency_key IS NOT NULL;
                    """
                )
                con.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (4, ?)",
                    (utc_now_iso(),),
                )

        return self.recover_interrupted_runs()

    def get_schema_version(self) -> int:
        with self.connection() as con:
            row = con.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()
            return int(row[0]) if row else 0

    def revoke_session_jti(self, jti: str, exp: int) -> None:
        if not jti:
            return
        now_epoch = int(time.time())
        now_iso = utc_now_iso()
        with self.transaction() as con:
            con.execute("DELETE FROM revoked_sessions WHERE exp < ?", (now_epoch,))
            con.execute(
                "INSERT OR REPLACE INTO revoked_sessions (jti, exp, revoked_at) VALUES (?, ?, ?)",
                (jti, int(exp), now_iso),
            )

    def is_session_jti_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        with self.connection() as con:
            row = con.execute("SELECT 1 FROM revoked_sessions WHERE jti = ?", (jti,)).fetchone()
            return row is not None

    def record_audit_event(
        self,
        *,
        category: str,
        action: str,
        outcome: str,
        actor_role: str,
        client_ip: str,
        request_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        detail: Optional[Dict[str, Any]] = None,
    ) -> None:
        now_iso = utc_now_iso()
        with self.transaction() as con:
            con.execute(
                """
                INSERT INTO audit_events (
                    timestamp, category, action, outcome, actor_role, client_ip,
                    request_id, resource_id, detail_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_iso,
                    category,
                    action,
                    outcome,
                    actor_role,
                    client_ip or "unknown",
                    request_id,
                    resource_id,
                    json.dumps(detail or {}, default=str),
                ),
            )

    def list_audit_events(self, *, limit: int = 100, category: Optional[str] = None) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 500))
        with self.connection() as con:
            if category:
                rows = con.execute(
                    "SELECT * FROM audit_events WHERE category = ? ORDER BY event_id DESC LIMIT ?",
                    (category, safe_limit),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM audit_events ORDER BY event_id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["detail"] = json.loads(d.pop("detail_json"))
                out.append(d)
            return out

    def recover_interrupted_runs(self) -> int:
        """Mark any runs left non-terminal across a process restart as INTERRUPTED."""
        now = utc_now_iso()
        msg = "Application restarted while run was active; marked INTERRUPTED for audit integrity."
        with self.transaction() as con:
            stale = con.execute(
                "SELECT run_id FROM runs WHERE status IN ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED')"
            ).fetchall()
            if not stale:
                return 0
            for row in stale:
                rid = row["run_id"]
                con.execute(
                    "UPDATE runs SET status = 'INTERRUPTED', outcome = 'INTERRUPTED', "
                    "ended_at = ?, error_message = COALESCE(error_message, ?) WHERE run_id = ?",
                    (now, msg, rid),
                )
                seq_row = con.execute(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM run_events WHERE run_id = ?", (rid,)
                ).fetchone()
                next_seq = int(seq_row[0])
                payload = {
                    "run_id": rid,
                    "status": "INTERRUPTED",
                    "phase": "INTERRUPTED",
                    "percent": 100.0,
                    "note": msg,
                }
                con.execute(
                    "INSERT INTO run_events (run_id, seq, schema_version, event_type, timestamp, payload_json) "
                    "VALUES (?, ?, '2.0', 'RUN_INTERRUPTED', ?, ?)",
                    (rid, next_seq, now, json.dumps(payload)),
                )
            return len(stale)

    def check_ready(self) -> bool:
        with self.connection() as con:
            row = con.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
            return bool(row and int(row[0]) >= 1)

    # ------------------------------------------------------------------
    # RUNS & EVENTS
    # ------------------------------------------------------------------
    def create_run(
        self,
        *,
        run_id: str,
        name: str,
        mode: str,
        profile_id: Optional[str],
        config_snapshot: Dict[str, Any],
        config_fingerprint: str,
        engine_version: str,
        total_pairs: int,
        output_dir: str,
        rerun_of_run_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        input_manifest: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as con:
            con.execute(
                """
                INSERT INTO runs (
                    run_id, name, mode, status, outcome, profile_id,
                    config_json, config_fingerprint, engine_version,
                    created_at, total_pairs, output_dir,
                    rerun_of_run_id, idempotency_key, input_manifest_json
                ) VALUES (?, ?, ?, 'QUEUED', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    name,
                    mode,
                    profile_id,
                    json.dumps(config_snapshot),
                    config_fingerprint,
                    engine_version,
                    now,
                    total_pairs,
                    output_dir,
                    rerun_of_run_id,
                    idempotency_key,
                    json.dumps(input_manifest, default=str) if input_manifest is not None else None,
                ),
            )
        return self.get_run(run_id)  # type: ignore[return-value]

    def get_run_by_idempotency_key(self, idempotency_key: str) -> Optional[Dict[str, Any]]:
        clean = (idempotency_key or "").strip()
        if not clean:
            return None
        with self.connection() as con:
            row = con.execute(
                "SELECT run_id FROM runs WHERE idempotency_key = ?",
                (clean,),
            ).fetchone()
            if not row:
                return None
            return self.get_run(row["run_id"], include_details=True)

    def count_active_runs(self) -> int:
        with self.connection() as con:
            row = con.execute(
                "SELECT COUNT(*) FROM runs WHERE status IN ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED')"
            ).fetchone()
            return int(row[0]) if row else 0

    def transition_run_state(
        self,
        run_id: str,
        new_status: str,
        *,
        outcome: Optional[str] = None,
        exit_code: Optional[int] = None,
        error_message: Optional[str] = None,
        elapsed_seconds: Optional[float] = None,
        metrics_update: Optional[Dict[str, Any]] = None,
        summary_dict: Optional[Dict[str, Any]] = None,
        input_manifest_update: Optional[Dict[str, Any]] = None,
    ) -> str:
        now = utc_now_iso()
        with self.transaction() as con:
            row = con.execute("SELECT status, started_at FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                raise KeyError(f"Run {run_id!r} not found.")
            cur_status = row["status"]
            if cur_status == new_status:
                return cur_status
            if new_status not in VALID_STATE_TRANSITIONS.get(cur_status, set()):
                # If already terminal, keep terminal status safely
                if cur_status in TERMINAL_RUN_STATES:
                    return cur_status
                raise ValueError(f"Invalid run state transition for {run_id}: {cur_status} -> {new_status}")

            fields = ["status = ?"]
            params: List[Any] = [new_status]

            if new_status == "RUNNING" and not row["started_at"]:
                fields.append("started_at = ?")
                params.append(now)
            if new_status in TERMINAL_RUN_STATES:
                fields.append("ended_at = ?")
                params.append(now)
            if outcome is not None:
                fields.append("outcome = ?")
                params.append(outcome)
            if exit_code is not None:
                fields.append("exit_code = ?")
                params.append(int(exit_code))
            if error_message is not None:
                fields.append("error_message = ?")
                params.append(error_message)
            if elapsed_seconds is not None:
                fields.append("elapsed_seconds = ?")
                params.append(float(elapsed_seconds))
            if summary_dict is not None:
                fields.append("summary_json = ?")
                params.append(json.dumps(summary_dict, default=str))
            if input_manifest_update is not None:
                fields.append("input_manifest_json = ?")
                params.append(json.dumps(input_manifest_update, default=str))

            if metrics_update:
                allowed_metric_cols = {
                    "total_pairs", "completed_pairs", "passed_pairs", "failed_pairs",
                    "error_pairs", "unpaired_count", "source_rows", "target_rows",
                    "unique_keys_evaluated", "matched_records", "total_discrepancies",
                    "overall_match_rate_pct",
                }
                for k, v in metrics_update.items():
                    if k in allowed_metric_cols:
                        fields.append(f"{k} = ?")
                        params.append(v)

            params.append(run_id)
            con.execute(f"UPDATE runs SET {', '.join(fields)} WHERE run_id = ?", params)
            return new_status

    def append_run_event(
        self,
        run_id: str,
        event_type: str,
        payload: Dict[str, Any],
        *,
        max_events_per_run: int = 500,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as con:
            seq_row = con.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1, COUNT(*) FROM run_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            seq = int(seq_row[0])
            cnt = int(seq_row[1])
            envelope = {
                "schema_version": "2.0",
                "run_id": run_id,
                "seq": seq,
                "event_type": event_type,
                "timestamp": now,
                "payload": payload,
            }
            con.execute(
                "INSERT INTO run_events (run_id, seq, schema_version, event_type, timestamp, payload_json) "
                "VALUES (?, ?, '2.0', ?, ?, ?)",
                (run_id, seq, event_type, now, json.dumps(payload, default=str)),
            )
            if cnt >= max_events_per_run:
                # Prune oldest non-initial events beyond bounded cap
                cutoff_seq = seq - max_events_per_run + 2
                con.execute(
                    "DELETE FROM run_events WHERE run_id = ? AND seq > 1 AND seq < ?",
                    (run_id, cutoff_seq),
                )
            return envelope

    def list_run_events(self, run_id: str, after_seq: int = 0) -> List[Dict[str, Any]]:
        with self.connection() as con:
            rows = con.execute(
                "SELECT seq, schema_version, event_type, timestamp, payload_json "
                "FROM run_events WHERE run_id = ? AND seq > ? ORDER BY seq ASC",
                (run_id, int(after_seq)),
            ).fetchall()
            return [
                {
                    "schema_version": r["schema_version"],
                    "run_id": run_id,
                    "seq": r["seq"],
                    "event_type": r["event_type"],
                    "timestamp": r["timestamp"],
                    "payload": json.loads(r["payload_json"]),
                }
                for r in rows
            ]

    def save_run_pairs_and_artifacts(
        self,
        run_id: str,
        pairs: List[Dict[str, Any]],
        artifacts: List[Dict[str, Any]],
    ) -> None:
        now = utc_now_iso()
        with self.transaction() as con:
            for p in pairs:
                con.execute(
                    """
                    INSERT OR REPLACE INTO run_pairs (
                        run_id, pair_index, feed_name, status, source_file, target_file,
                        keys_json, source_rows, target_rows, unique_keys_evaluated,
                        matched, value_mismatch, only_in_src, only_in_tgt,
                        duplicates_src, duplicates_tgt, invalid_keys_src, invalid_keys_tgt,
                        quarantined_rows, repaired_rows, total_discrepancies,
                        key_match_rate_pct, overall_match_rate_pct, schema_drift_count,
                        elapsed_seconds, diff_db_path, detail_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        int(p["index"]),
                        p["feed_name"],
                        p["status"],
                        p["source_file"],
                        p["target_file"],
                        json.dumps(p.get("keys", [])),
                        int(p.get("source_rows", 0)),
                        int(p.get("target_rows", 0)),
                        int(p.get("unique_keys_evaluated", 0)),
                        int(p.get("matched", 0)),
                        int(p.get("value_mismatch", 0)),
                        int(p.get("only_in_src", 0)),
                        int(p.get("only_in_tgt", 0)),
                        int(p.get("duplicates_src", 0)),
                        int(p.get("duplicates_tgt", 0)),
                        int(p.get("invalid_keys_src", 0)),
                        int(p.get("invalid_keys_tgt", 0)),
                        int(p.get("quarantined_src", 0)) + int(p.get("quarantined_tgt", 0)),
                        int(p.get("repaired_rows_src", 0)) + int(p.get("repaired_rows_tgt", 0)),
                        int(p.get("total_discrepancies", 0)),
                        float(p.get("key_match_rate_pct", 0.0)),
                        float(p.get("overall_match_rate_pct", 0.0)),
                        int(p.get("schema_drift_count", 0)),
                        float(p.get("elapsed_seconds", 0.0)),
                        p.get("diff_db_path") or "",
                        json.dumps(p, default=str),
                    ),
                )
            for art in artifacts:
                con.execute(
                    """
                    INSERT OR REPLACE INTO run_artifacts (
                        artifact_id, run_id, pair_index, feed_name, kind,
                        file_name, rel_path, media_type, size_bytes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        art["artifact_id"],
                        run_id,
                        art.get("pair_index"),
                        art.get("feed_name"),
                        art["kind"],
                        art["file_name"],
                        art["rel_path"],
                        art["media_type"],
                        int(art["size_bytes"]),
                        now,
                    ),
                )

    def get_run(
        self,
        run_id: str,
        include_details: bool = True,
        sanitize_manifest_paths: bool = False,
    ) -> Optional[Dict[str, Any]]:
        with self.connection() as con:
            r = con.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if not r:
                return None
            out = dict(r)
            out["config"] = json.loads(out.pop("config_json"))
            raw_sum = out.pop("summary_json", None)
            out["summary"] = json.loads(raw_sum) if raw_sum else None
            raw_im = out.pop("input_manifest_json", None)
            if raw_im:
                im = json.loads(raw_im)
                enriched_files = []
                for f in im.get("files", []):
                    fc = dict(f)
                    pk = fc.get("path_key")
                    fc["currently_available"] = bool(pk and os.path.isfile(pk))
                    if "file_format" not in fc:
                        fc["file_format"] = Path(fc.get("name", "")).suffix.lstrip(".").upper() or "FILE"
                    if sanitize_manifest_paths:
                        fc.pop("path_key", None)
                    enriched_files.append(fc)
                im["files"] = enriched_files
                if sanitize_manifest_paths:
                    # Also strip path_key inside legacy config fields if present? No, config is echoed intentionally cleanly,
                    # just strip raw path_key on manifest entries.
                    pass
                out["input_manifest"] = im
            else:
                out["input_manifest"] = None

            if include_details:
                child_rows = con.execute(
                    "SELECT run_id, name, status, outcome, created_at FROM runs "
                    "WHERE rerun_of_run_id = ? ORDER BY created_at DESC LIMIT 20",
                    (run_id,),
                ).fetchall()
                out["child_reruns"] = [dict(cr) for cr in child_rows]

            if include_details:
                pair_rows = con.execute(
                    "SELECT detail_json FROM run_pairs WHERE run_id = ? ORDER BY pair_index ASC",
                    (run_id,),
                ).fetchall()
                pairs_out = []
                for pr in pair_rows:
                    d = json.loads(pr["detail_json"])
                    # Strip local absolute filesystem paths from public API payloads where only basenames are needed
                    d["source_file_name"] = Path(d.get("source_file", "")).name if d.get("source_file") else ""
                    d["target_file_name"] = Path(d.get("target_file", "")).name if d.get("target_file") else ""
                    for priv_k in ("excel_report", "summary_json", "log_path", "diff_db_path", "audit_html_path", "full_diffs_path", "ingestion_issues_path"):
                        d.pop(priv_k, None)
                    pairs_out.append(d)
                out["pairs"] = pairs_out
                out["artifacts"] = self.list_run_artifacts(run_id)
            out.pop("output_dir", None)
            return out

    def get_pair_diff_db_path(self, run_id: str, pair_index: int) -> Optional[str]:
        with self.connection() as con:
            row = con.execute(
                "SELECT diff_db_path FROM run_pairs WHERE run_id = ? AND pair_index = ?",
                (run_id, int(pair_index)),
            ).fetchone()
            return row["diff_db_path"] if row and row["diff_db_path"] else None

    def get_run_pair_source_paths(self, run_id: str) -> List[Dict[str, Any]]:
        """Internal backend helper returning pair source/target paths for rerun preflight."""
        with self.connection() as con:
            rows = con.execute(
                "SELECT pair_index, feed_name, source_file, target_file, keys_json "
                "FROM run_pairs WHERE run_id = ? ORDER BY pair_index ASC",
                (run_id,),
            ).fetchall()
            return [
                {
                    "pair_index": int(r["pair_index"]),
                    "feed_name": r["feed_name"],
                    "source_file": r["source_file"],
                    "target_file": r["target_file"],
                    "keys": json.loads(r["keys_json"]),
                }
                for r in rows
            ]

    def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: Optional[str] = None,
        outcome: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: str = "created_at",
        sort_dir: str = "desc",
    ) -> Tuple[int, List[Dict[str, Any]]]:
        allowed_sorts = {"created_at", "overall_match_rate_pct", "total_discrepancies", "elapsed_seconds", "name"}
        s_col = sort_by if sort_by in allowed_sorts else "created_at"
        s_dir = "ASC" if str(sort_dir).lower() == "asc" else "DESC"

        clauses: List[str] = []
        params: List[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status.strip().upper())
        if outcome:
            clauses.append("outcome = ?")
            params.append(outcome.strip().upper())
        if search and search.strip():
            clauses.append("(name LIKE ? OR run_id LIKE ?)")
            q = f"%{search.strip()}%"
            params.extend([q, q])

        where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.connection() as con:
            total = int(con.execute(f"SELECT COUNT(*) FROM runs{where_sql}", params).fetchone()[0])
            rows = con.execute(
                f"SELECT * FROM runs{where_sql} ORDER BY {s_col} {s_dir} LIMIT ? OFFSET ?",
                params + [int(limit), int(offset)],
            ).fetchall()
            items = []
            for r in rows:
                d = dict(r)
                d["config"] = json.loads(d.pop("config_json"))
                d.pop("summary_json", None)
                d.pop("input_manifest_json", None)
                d.pop("output_dir", None)
                items.append(d)
            return total, items

    def list_run_artifacts(self, run_id: str) -> List[Dict[str, Any]]:
        with self.connection() as con:
            rows = con.execute(
                "SELECT artifact_id, run_id, pair_index, feed_name, kind, file_name, media_type, size_bytes, created_at "
                "FROM run_artifacts WHERE run_id = ? ORDER BY COALESCE(pair_index, 0) ASC, kind ASC",
                (run_id,),
            ).fetchall()
            return [
                {
                    **dict(r),
                    "download_url": f"/api/runs/{run_id}/artifacts/{r['artifact_id']}",
                }
                for r in rows
            ]

    def get_artifact_record(self, run_id: str, artifact_id: str) -> Optional[Dict[str, Any]]:
        with self.connection() as con:
            row = con.execute(
                "SELECT * FROM run_artifacts WHERE run_id = ? AND artifact_id = ?",
                (run_id, artifact_id),
            ).fetchone()
            return dict(row) if row else None

    # ------------------------------------------------------------------
    # PROFILES
    # ------------------------------------------------------------------
    def list_profiles(self) -> List[Dict[str, Any]]:
        with self.connection() as con:
            rows = con.execute("SELECT * FROM profiles ORDER BY updated_at DESC").fetchall()
            return [self._decode_profile(r) for r in rows]

    def get_profile(self, profile_id: str) -> Optional[Dict[str, Any]]:
        with self.connection() as con:
            r = con.execute("SELECT * FROM profiles WHERE profile_id = ?", (profile_id,)).fetchone()
            return self._decode_profile(r) if r else None

    def upsert_profile(
        self,
        *,
        profile_id: str,
        name: str,
        description: str,
        rules: Dict[str, Any],
        is_update: bool = False,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as con:
            existing = con.execute("SELECT version, created_at FROM profiles WHERE profile_id = ?", (profile_id,)).fetchone()
            if is_update and not existing:
                raise KeyError(f"Profile {profile_id!r} not found.")
            version = (int(existing["version"]) + 1) if existing else 1
            created_at = existing["created_at"] if existing else now
            con.execute(
                """
                INSERT OR REPLACE INTO profiles (
                    profile_id, name, description, version, schema_version, rules_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, '2.0', ?, ?, ?)
                """,
                (profile_id, name, description, version, json.dumps(rules), created_at, now),
            )
        return self.get_profile(profile_id)  # type: ignore[return-value]

    def delete_profile(self, profile_id: str) -> bool:
        with self.transaction() as con:
            cur = con.execute("DELETE FROM profiles WHERE profile_id = ?", (profile_id,))
            return cur.rowcount > 0

    @staticmethod
    def _decode_profile(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["rules"] = json.loads(d.pop("rules_json"))
        return d

    # ------------------------------------------------------------------
    # USER-AUTHORISED INPUT LOCATIONS (SCOPED FILESYSTEM GRANTS)
    # ------------------------------------------------------------------
    def list_authorized_locations(self) -> List[Dict[str, Any]]:
        with self.connection() as con:
            rows = con.execute(
                "SELECT grant_id, path, kind, source, label, created_at, last_used_at "
                "FROM authorized_locations ORDER BY last_used_at DESC, created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_authorized_location(
        self,
        *,
        path: str,
        kind: str,
        source: str = "native_picker",
        label: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_path = str(path)
        clean_kind = "directory" if kind == "directory" else "file"
        clean_label = (label or Path(clean_path).name or clean_path)[:160]
        now = utc_now_iso()
        with self.transaction() as con:
            existing = con.execute(
                "SELECT grant_id, created_at FROM authorized_locations WHERE lower(path) = lower(?)",
                (clean_path,),
            ).fetchone()
            if existing:
                grant_id = str(existing["grant_id"])
                con.execute(
                    "UPDATE authorized_locations SET path = ?, kind = ?, source = ?, label = ?, last_used_at = ? "
                    "WHERE grant_id = ?",
                    (clean_path, clean_kind, source, clean_label, now, grant_id),
                )
            else:
                grant_id = f"grant_{uuid.uuid4().hex[:12]}"
                con.execute(
                    """
                    INSERT INTO authorized_locations (
                        grant_id, path, kind, source, label, created_at, last_used_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (grant_id, clean_path, clean_kind, source, clean_label, now, now),
                )
            row = con.execute(
                "SELECT grant_id, path, kind, source, label, created_at, last_used_at "
                "FROM authorized_locations WHERE grant_id = ?",
                (grant_id,),
            ).fetchone()
            return dict(row)  # type: ignore[arg-type]

    def touch_authorized_location(self, grant_id: str) -> None:
        if not grant_id:
            return
        with self.transaction() as con:
            con.execute(
                "UPDATE authorized_locations SET last_used_at = ? WHERE grant_id = ?",
                (utc_now_iso(), grant_id),
            )

    def revoke_authorized_location(self, grant_id: str) -> bool:
        with self.transaction() as con:
            cur = con.execute("DELETE FROM authorized_locations WHERE grant_id = ?", (grant_id,))
            return cur.rowcount > 0
