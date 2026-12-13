"""Durable run lifecycle orchestration, background worker execution, cancellation, and run-to-run UAT comparison."""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import os
import re
import threading
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import duckdb

from backend.recon_engine import (
    ENGINE_VERSION,
    Config,
    ConfigurationError,
    PairRunResult,
    execute_single_pair,
    load_manifest_jobs,
    propose_directory_pairs,
    qlit,
    query_pair_diffs,
    run_bulk_batch_detailed,
    validate_one_to_one_pairs,
)

from ..db import MetadataDatabase, TERMINAL_RUN_STATES
from ..schemas import CreateRunRequest, RuleSettingsModel, validate_safe_feed_name
from ..settings import AppSettings
from ..ws import RunEventHub
from .artifact_service import ArtifactService
from .filesystem_service import FilesystemService


class RunService:
    def __init__(
        self,
        settings: AppSettings,
        db: MetadataDatabase,
        hub: RunEventHub,
        fs: FilesystemService,
        artifacts: ArtifactService,
    ):
        self._settings = settings
        self._db = db
        self._hub = hub
        self._fs = fs
        self._artifacts = artifacts
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=settings.max_concurrent_runs,
            thread_name_prefix="recon_run_worker",
        )
        self._cancel_flags: Dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._cancel_flags.values():
                ev.set()
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _build_base_config(self, req: CreateRunRequest, run_out_dir: Path) -> Config:
        r: RuleSettingsModel = req.rules
        return Config(
            path_a=req.source_path or "",
            path_b=req.target_path or "",
            output_dir=str(run_out_dir),
            manifest_path=req.manifest_path,
            merge_shards=(req.mode == "shards"),
            key_columns=list(r.key_columns),
            ignore_columns=list(r.ignore_columns),
            ignore_patterns=list(r.ignore_patterns),
            include_columns=list(r.include_columns),
            col_map=dict(r.col_map),
            abs_tol=r.abs_tol,
            rel_tol=r.rel_tol,
            col_tolerances=dict(r.col_tolerances),
            normalize_dates=r.normalize_dates,
            date_order=r.date_order,
            normalize_booleans=r.normalize_booleans,
            bool_allow_tf=r.bool_allow_tf,
            bool_allow_numeric=r.bool_allow_numeric,
            case_sensitive=r.case_sensitive,
            no_trim=r.no_trim,
            treat_nan_as_null=r.treat_nan_as_null,
            dup_mode=r.dup_mode,
            short_row_policy=r.short_row_policy,
            max_mismatch_pct=r.max_mismatch_pct,
            max_sample_rows=r.max_sample_rows,
            matched_sample_rows=r.matched_sample_rows,
            memory_limit=r.memory_limit,
            threads=r.threads,
            parallel_jobs=r.parallel_jobs,
            pair_prefixes=list(r.pair_prefixes),
            pii_mask_enabled=r.pii_mask_enabled,
            pii_mask_columns=list(r.pii_mask_columns),
            header_override_src=r.header_override_src,
            header_override_tgt=r.header_override_tgt,
            delimiter_override_src=r.delimiter_override_src,
            delimiter_override_tgt=r.delimiter_override_tgt,
            persist_diff_db=True,
            generate_html_certificate=True,
        )

    def _prepare_execution_plan(
        self, req: CreateRunRequest, base_cfg: Config
    ) -> Tuple[List[Config], List[str], List[str], List[Dict[str, Any]], str]:
        """
        Validate all paths and one-to-one pair constraints BEFORE creating the run record.
        Returns (jobs, unpaired_src, unpaired_tgt, ambiguous_candidates, default_run_name).
        """
        if req.mode in ("single", "shards"):
            if not req.source_path or not req.target_path:
                raise ConfigurationError("Both source_path and target_path are required.")
            is_shards = req.mode == "shards"
            sa = self._fs.validate_input_spec(req.source_path, allow_shards=is_shards)
            tb = self._fs.validate_input_spec(req.target_path, allow_shards=is_shards)
            raw_feed = Path(sa.split(";")[0].rstrip("\\/*")).stem or "Dataset"
            try:
                feed = validate_safe_feed_name(raw_feed)
            except ValueError:
                feed = "Dataset"
            job = replace(
                base_cfg,
                path_a=sa,
                path_b=tb,
                feed_name=feed,
                export_diffs=str(Path(base_cfg.output_dir) / f"{feed}_full_diffs.parquet"),
            )
            return [job], [], [], [], req.name or f"{feed} Validation"

        if req.mode == "manifest":
            if not req.manifest_path:
                raise ConfigurationError("manifest_path is required for manifest mode.")
            mp = str(self._fs.validate_allowed_path(req.manifest_path, allow_glob=False))
            jobs = load_manifest_jobs(mp, base_cfg)
            for j in jobs:
                self._fs.validate_input_spec(j.path_a, allow_shards=j.merge_shards)
                self._fs.validate_input_spec(j.path_b, allow_shards=j.merge_shards)
            return jobs, [], [], [], req.name or f"Manifest Batch ({Path(mp).name})"

        if req.mode == "folder":
            if req.pair_overrides is not None:
                active = [p for p in req.pair_overrides if p.included]
                if not active:
                    raise ConfigurationError("At least one file pair must be included to start a folder batch run.")
                jobs = []
                for p in active:
                    sa = str(self._fs.validate_allowed_path(p.source_path, allow_glob=False))
                    tb = str(self._fs.validate_allowed_path(p.target_path, allow_glob=False))
                    keys = [k.strip().upper() for k in p.key_override if k.strip()] or list(base_cfg.key_columns)
                    jobs.append(replace(base_cfg, path_a=sa, path_b=tb, feed_name=p.feed_name, key_columns=keys))
                validate_one_to_one_pairs(jobs)
                # Compute remaining unpaired files if source_path and target_path folders were also supplied
                orphan_s: List[str] = []
                orphan_t: List[str] = []
                if req.source_path and req.target_path:
                    s_dir = self._fs.validate_allowed_path(req.source_path, allow_glob=False)
                    t_dir = self._fs.validate_allowed_path(req.target_path, allow_glob=False)
                    if s_dir.is_dir() and t_dir.is_dir():
                        claimed_s = {os.path.normcase(j.path_a) for j in jobs}
                        claimed_t = {os.path.normcase(j.path_b) for j in jobs}
                        _, all_os, all_ot = propose_directory_pairs(str(s_dir), str(t_dir), base_cfg.pair_prefixes)
                        orphan_s = [f for f in all_os if os.path.normcase(f) not in claimed_s]
                        orphan_t = [f for f in all_ot if os.path.normcase(f) not in claimed_t]
                return jobs, orphan_s, orphan_t, [], req.name or f"Folder Batch ({len(jobs)} feeds)"

            if not req.source_path or not req.target_path:
                raise ConfigurationError("source_path and target_path directories are required for folder mode.")
            s_dir = str(self._fs.validate_allowed_path(req.source_path, allow_glob=False))
            t_dir = str(self._fs.validate_allowed_path(req.target_path, allow_glob=False))
            proposals, orphan_s, orphan_t = propose_directory_pairs(s_dir, t_dir, base_cfg.pair_prefixes)
            for p in proposals:
                if p.included:
                    self._fs.validate_allowed_path(p.source_path, allow_glob=False)
                    self._fs.validate_allowed_path(p.target_path, allow_glob=False)
            auto_jobs = [
                replace(base_cfg, path_a=p.source_path, path_b=p.target_path, feed_name=p.feed_name)
                for p in proposals
                if p.status == "AUTO_PAIRED" and p.included
            ]
            if not auto_jobs:
                raise ConfigurationError("Zero unambiguous file pairs were found across Source and Target directories.")
            validate_one_to_one_pairs(auto_jobs)
            amb = [p.to_dict() for p in proposals if p.status == "NEEDS_REVIEW"]
            return auto_jobs, orphan_s, orphan_t, amb, req.name or f"Folder Batch ({len(auto_jobs)} feeds)"

        raise ConfigurationError(f"Unsupported run mode: {req.mode}")

    def create_and_enqueue_run(self, req: CreateRunRequest) -> Dict[str, Any]:
        ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        run_id = f"run_{ts}_{uuid.uuid4().hex[:6]}"
        run_out_dir = (self._settings.runs_root / run_id).resolve()

        base_cfg = self._build_base_config(req, run_out_dir)
        jobs, orphan_s, orphan_t, amb, run_name = self._prepare_execution_plan(req, base_cfg)

        run_out_dir.mkdir(parents=True, exist_ok=True)
        # Write ownership marker so retention cleanup recognizes this directory
        (run_out_dir / "_reconforge_run.json").write_text(f'{{"run_id": "{run_id}"}}', encoding="utf-8")

        snapshot = {
            "mode": req.mode,
            "source_path": req.source_path,
            "target_path": req.target_path,
            "manifest_path": req.manifest_path,
            "rules": req.rules.model_dump(),
            "job_count": len(jobs),
        }
        record = self._db.create_run(
            run_id=run_id,
            name=run_name,
            mode=req.mode,
            profile_id=req.profile_id,
            config_snapshot=snapshot,
            config_fingerprint=base_cfg.fingerprint(),
            engine_version=ENGINE_VERSION,
            total_pairs=len(jobs),
            output_dir=str(run_out_dir),
        )

        cancel_ev = threading.Event()
        with self._lock:
            self._cancel_flags[run_id] = cancel_ev

        self._hub.emit_from_worker(
            run_id,
            "RUN_QUEUED",
            {
                "status": "QUEUED",
                "phase": "QUEUED",
                "percent": 0.0,
                "total_pairs": len(jobs),
                "note": f"Queued {len(jobs)} pair(s) for reconciliation",
            },
        )

        self._executor.submit(
            self._execute_run_worker,
            run_id,
            req.mode,
            base_cfg,
            jobs,
            orphan_s,
            orphan_t,
            amb,
            run_out_dir,
            cancel_ev,
        )
        return record

    def _execute_run_worker(
        self,
        run_id: str,
        mode: str,
        base_cfg: Config,
        jobs: List[Config],
        orphan_s: List[str],
        orphan_t: List[str],
        amb: List[Dict[str, Any]],
        run_out_dir: Path,
        cancel_ev: threading.Event,
    ) -> None:
        try:
            if cancel_ev.is_set():
                self._db.transition_run_state(run_id, "CANCELLED", outcome="CANCELLED", error_message="Cancelled while queued.")
                self._hub.emit_from_worker(run_id, "RUN_CANCELLED", {"status": "CANCELLED", "phase": "CANCELLED", "percent": 100.0})
                return

            self._db.transition_run_state(run_id, "RUNNING")
            self._hub.emit_from_worker(
                run_id,
                "RUN_STARTED",
                {"status": "RUNNING", "phase": "STARTING", "percent": 1.0, "total_pairs": len(jobs)},
            )

            def _progress(evt: Dict[str, Any]) -> None:
                self._hub.emit_from_worker(
                    run_id,
                    "PROGRESS",
                    {"status": "CANCEL_REQUESTED" if cancel_ev.is_set() else "RUNNING", **evt},
                )

            def _is_cancelled() -> bool:
                return cancel_ev.is_set()

            if mode in ("single", "shards") and len(jobs) == 1:
                pair_dir = run_out_dir / "01_Single_Pair"
                res: PairRunResult = execute_single_pair(
                    jobs[0],
                    pair_index=1,
                    total_pairs=1,
                    run_id=run_id,
                    explicit_out_dir=str(pair_dir),
                    quiet_console=True,
                    progress_cb=_progress,
                    cancel_check=_is_cancelled,
                )
                if cancel_ev.is_set():
                    self._db.transition_run_state(
                        run_id, "CANCELLED", outcome="CANCELLED", error_message="Run cancelled by operator."
                    )
                    self._hub.emit_from_worker(
                        run_id, "RUN_CANCELLED", {"status": "CANCELLED", "phase": "CANCELLED", "percent": 100.0}
                    )
                    return

                arts = self._artifacts.collect_pair_artifacts(run_id, res)
                self._db.save_run_pairs_and_artifacts(run_id, [res.to_dict()], arts)

                is_runtime_err = res.status == "ERROR"
                final_state = "FAILED" if is_runtime_err else "SUCCEEDED"
                metrics = {
                    "total_pairs": 1,
                    "completed_pairs": 1,
                    "passed_pairs": 1 if res.status == "PASS" else 0,
                    "failed_pairs": 1 if res.status == "FAIL" else 0,
                    "error_pairs": 1 if res.status == "ERROR" else 0,
                    "unpaired_count": 0,
                    "source_rows": res.source_rows,
                    "target_rows": res.target_rows,
                    "unique_keys_evaluated": res.unique_keys_evaluated,
                    "matched_records": res.matched,
                    "total_discrepancies": res.total_discrepancies,
                    "overall_match_rate_pct": res.overall_match_rate_pct,
                }
                self._db.transition_run_state(
                    run_id,
                    final_state,
                    outcome=res.status,
                    exit_code=res.exit_code,
                    elapsed_seconds=res.elapsed_seconds,
                    error_message=res.error_message or None,
                    metrics_update=metrics,
                    summary_dict={"mode": mode, "outcome": res.status},
                )
                self._hub.emit_from_worker(
                    run_id,
                    "RUN_FAILED" if is_runtime_err else "RUN_SUCCEEDED",
                    {
                        "status": final_state,
                        "outcome": res.status,
                        "phase": "COMPLETED",
                        "percent": 100.0,
                        "overall_match_rate_pct": res.overall_match_rate_pct,
                        "total_discrepancies": res.total_discrepancies,
                    },
                )
            else:
                batch_res = run_bulk_batch_detailed(
                    base_cfg,
                    jobs,
                    unpaired_src=orphan_s,
                    unpaired_tgt=orphan_t,
                    ambiguous_candidates=amb,
                    source_desc=base_cfg.path_a or (base_cfg.manifest_path or "Batch"),
                    target_desc=base_cfg.path_b or "Batch",
                    run_id=run_id,
                    explicit_batch_dir=str(run_out_dir),
                    quiet_console=True,
                    progress_cb=_progress,
                    cancel_check=_is_cancelled,
                )
                if cancel_ev.is_set():
                    self._db.transition_run_state(
                        run_id, "CANCELLED", outcome="CANCELLED", error_message="Batch run cancelled by operator."
                    )
                    self._hub.emit_from_worker(
                        run_id, "RUN_CANCELLED", {"status": "CANCELLED", "phase": "CANCELLED", "percent": 100.0}
                    )
                    return

                all_arts: List[Dict[str, Any]] = []
                for kind, fp in (
                    ("master_excel", batch_res.master_excel),
                    ("batch_json", batch_res.batch_json),
                    ("execution_log", batch_res.batch_log),
                ):
                    ent = self._artifacts.build_artifact_entry(run_id=run_id, abs_file_path=fp, kind=kind)
                    if ent:
                        all_arts.append(ent)

                for pr in batch_res.pairs:
                    all_arts.extend(self._artifacts.collect_pair_artifacts(run_id, pr))

                self._db.save_run_pairs_and_artifacts(
                    run_id, [p.to_dict() for p in batch_res.pairs], all_arts
                )

                tot_eval = sum(p.unique_keys_evaluated for p in batch_res.pairs)
                tot_matched = sum(p.matched for p in batch_res.pairs)
                tot_disc = sum(p.total_discrepancies for p in batch_res.pairs)
                agg_match_pct = (tot_matched / tot_eval * 100.0) if tot_eval > 0 else (100.0 if tot_disc == 0 else 0.0)
                n_err = sum(1 for p in batch_res.pairs if p.status == "ERROR")

                final_state = "FAILED" if n_err > 0 else "SUCCEEDED"
                metrics = {
                    "total_pairs": len(batch_res.pairs),
                    "completed_pairs": len(batch_res.pairs),
                    "passed_pairs": sum(1 for p in batch_res.pairs if p.status == "PASS"),
                    "failed_pairs": sum(1 for p in batch_res.pairs if p.status == "FAIL"),
                    "error_pairs": n_err,
                    "unpaired_count": len(orphan_s) + len(orphan_t),
                    "source_rows": sum(p.source_rows for p in batch_res.pairs),
                    "target_rows": sum(p.target_rows for p in batch_res.pairs),
                    "unique_keys_evaluated": tot_eval,
                    "matched_records": tot_matched,
                    "total_discrepancies": tot_disc,
                    "overall_match_rate_pct": round(agg_match_pct, 4),
                }
                self._db.transition_run_state(
                    run_id,
                    final_state,
                    outcome=batch_res.batch_status,
                    exit_code=batch_res.exit_code,
                    elapsed_seconds=batch_res.elapsed_seconds,
                    metrics_update=metrics,
                    summary_dict={
                        "mode": mode,
                        "outcome": batch_res.batch_status,
                        "unpaired_source": [Path(p).name for p in orphan_s],
                        "unpaired_target": [Path(p).name for p in orphan_t],
                        "ambiguous_candidates_count": len(amb),
                    },
                )
                self._hub.emit_from_worker(
                    run_id,
                    "RUN_FAILED" if n_err > 0 else "RUN_SUCCEEDED",
                    {
                        "status": final_state,
                        "outcome": batch_res.batch_status,
                        "phase": "COMPLETED",
                        "percent": 100.0,
                        "overall_match_rate_pct": round(agg_match_pct, 4),
                        "total_discrepancies": tot_disc,
                    },
                )
        except Exception as exc:
            if cancel_ev.is_set():
                self._db.transition_run_state(
                    run_id, "CANCELLED", outcome="CANCELLED", error_message="Run cancelled by operator."
                )
                self._hub.emit_from_worker(
                    run_id, "RUN_CANCELLED", {"status": "CANCELLED", "phase": "CANCELLED", "percent": 100.0}
                )
            else:
                safe_msg = f"{type(exc).__name__}: {exc}"
                self._db.transition_run_state(
                    run_id, "FAILED", outcome="ERROR", exit_code=1, error_message=safe_msg
                )
                self._hub.emit_from_worker(
                    run_id, "RUN_FAILED", {"status": "FAILED", "outcome": "ERROR", "phase": "ERROR", "percent": 100.0, "note": safe_msg}
                )
        finally:
            with self._lock:
                self._cancel_flags.pop(run_id, None)

    def cancel_run(self, run_id: str) -> Dict[str, Any]:
        rec = self._db.get_run(run_id, include_details=False)
        if not rec:
            raise KeyError(f"Run {run_id!r} not found.")
        if rec["status"] in TERMINAL_RUN_STATES:
            return rec

        with self._lock:
            ev = self._cancel_flags.get(run_id)
            if ev:
                ev.set()

        if rec["status"] == "QUEUED":
            self._db.transition_run_state(run_id, "CANCELLED", outcome="CANCELLED", error_message="Cancelled before execution.")
            self._hub.emit_from_worker(run_id, "RUN_CANCELLED", {"status": "CANCELLED", "phase": "CANCELLED", "percent": 100.0})
        else:
            self._db.transition_run_state(run_id, "CANCEL_REQUESTED")
            self._hub.emit_from_worker(run_id, "RUN_CANCEL_REQUESTED", {"status": "CANCEL_REQUESTED", "note": "Cancellation requested"})

        return self._db.get_run(run_id, include_details=False)  # type: ignore[return-value]

    def query_diffs(
        self,
        run_id: str,
        pair_index: int,
        *,
        cursor: int = 0,
        limit: int = 100,
        status: Optional[str] = None,
        column: Optional[str] = None,
        pk_search: Optional[str] = None,
        failing_columns_only: bool = False,
    ) -> Dict[str, Any]:
        run_rec = self._db.get_run(run_id, include_details=False)
        if not run_rec:
            raise KeyError(f"Run {run_id!r} not found.")
        diff_db = self._db.get_pair_diff_db_path(run_id, pair_index)
        if not diff_db or not os.path.isfile(diff_db):
            raise FileNotFoundError(f"Diff database not available for run {run_id!r} pair #{pair_index}.")
        # Validate diff_db resides strictly within runs_root
        resolved = Path(diff_db).resolve()
        Path(os.path.normcase(str(resolved))).relative_to(Path(os.path.normcase(str(self._settings.runs_root.resolve()))))
        return query_pair_diffs(
            str(resolved),
            cursor=cursor,
            limit=limit,
            status=status,
            column=column,
            pk_search=pk_search,
            failing_columns_only=failing_columns_only,
        )

    def compare_runs(self, baseline_run_id: str, candidate_run_id: str) -> Dict[str, Any]:
        """
        Compare two persisted runs on aligned primary keys and comparable columns across their
        persisted `pair_diffs.duckdb` databases to compute exact resolved, remaining, and newly
        regressed discrepancy keys per feed.
        """
        base_run = self._db.get_run(baseline_run_id, include_details=True)
        cand_run = self._db.get_run(candidate_run_id, include_details=True)
        if not base_run:
            raise KeyError(f"Baseline run {baseline_run_id!r} not found.")
        if not cand_run:
            raise KeyError(f"Candidate run {candidate_run_id!r} not found.")

        base_pairs = {p["feed_name"].lower(): p for p in base_run.get("pairs", [])}
        cand_pairs = {p["feed_name"].lower(): p for p in cand_run.get("pairs", [])}
        all_feed_keys = sorted(set(base_pairs.keys()) | set(cand_pairs.keys()))

        feed_comparisons: List[Dict[str, Any]] = []
        tot_resolved = 0
        tot_remaining = 0
        tot_regressed = 0

        for fk in all_feed_keys:
            bp = base_pairs.get(fk)
            cp = cand_pairs.get(fk)
            if not bp or not cp:
                feed_comparisons.append({
                    "feed_name": (cp or bp)["feed_name"],
                    "comparable": False,
                    "reason": "Feed present in only one of the two runs",
                    "baseline_match_rate_pct": bp["overall_match_rate_pct"] if bp else None,
                    "candidate_match_rate_pct": cp["overall_match_rate_pct"] if cp else None,
                    "resolved_keys": 0,
                    "remaining_keys": 0,
                    "regressed_keys": 0,
                    "comparable_columns": [],
                    "column_deltas": {},
                })
                continue

            if bp.get("keys") != cp.get("keys"):
                feed_comparisons.append({
                    "feed_name": cp["feed_name"],
                    "comparable": False,
                    "reason": f"Primary keys changed ({bp.get('keys')} vs {cp.get('keys')}); key-aligned diff comparison skipped",
                    "baseline_match_rate_pct": bp["overall_match_rate_pct"],
                    "candidate_match_rate_pct": cp["overall_match_rate_pct"],
                    "resolved_keys": 0,
                    "remaining_keys": 0,
                    "regressed_keys": 0,
                    "comparable_columns": [],
                    "column_deltas": {},
                })
                continue

            b_db = self._db.get_pair_diff_db_path(baseline_run_id, bp["index"])
            c_db = self._db.get_pair_diff_db_path(candidate_run_id, cp["index"])
            common_cols = sorted(set(bp.get("compared_columns", [])) & set(cp.get("compared_columns", [])))

            col_deltas: Dict[str, Dict[str, int]] = {}
            b_cm = bp.get("column_mismatches", {})
            c_cm = cp.get("column_mismatches", {})
            for col in common_cols:
                bv = int(b_cm.get(col, 0))
                cv = int(c_cm.get(col, 0))
                if bv > 0 or cv > 0:
                    col_deltas[col] = {"baseline": bv, "candidate": cv, "delta": cv - bv}

            resolved_k = 0
            remaining_k = 0
            regressed_k = 0
            if b_db and c_db and os.path.isfile(b_db) and os.path.isfile(c_db):
                con = duckdb.connect(":memory:")
                try:
                    con.execute(f"ATTACH {qlit(b_db)} AS b_store (READ_ONLY)")
                    con.execute(f"ATTACH {qlit(c_db)} AS c_store (READ_ONLY)")
                    counts_row = con.execute(
                        """
                        WITH b_keys AS (SELECT DISTINCT __pk_text FROM b_store.discrepancies WHERE __pk_text IS NOT NULL),
                             c_keys AS (SELECT DISTINCT __pk_text FROM c_store.discrepancies WHERE __pk_text IS NOT NULL)
                        SELECT
                            COUNT(*) FILTER (WHERE b.__pk_text IS NOT NULL AND c.__pk_text IS NULL) AS resolved_cnt,
                            COUNT(*) FILTER (WHERE b.__pk_text IS NOT NULL AND c.__pk_text IS NOT NULL) AS remaining_cnt,
                            COUNT(*) FILTER (WHERE b.__pk_text IS NULL AND c.__pk_text IS NOT NULL) AS regressed_cnt
                        FROM b_keys b FULL OUTER JOIN c_keys c ON b.__pk_text = c.__pk_text
                        """
                    ).fetchone()
                    resolved_k = int(counts_row[0])
                    remaining_k = int(counts_row[1])
                    regressed_k = int(counts_row[2])
                finally:
                    con.close()

            tot_resolved += resolved_k
            tot_remaining += remaining_k
            tot_regressed += regressed_k

            feed_comparisons.append({
                "feed_name": cp["feed_name"],
                "comparable": True,
                "keys": cp.get("keys", []),
                "comparable_columns": common_cols,
                "baseline_status": bp["status"],
                "candidate_status": cp["status"],
                "baseline_match_rate_pct": bp["overall_match_rate_pct"],
                "candidate_match_rate_pct": cp["overall_match_rate_pct"],
                "match_rate_delta_pct": round(cp["overall_match_rate_pct"] - bp["overall_match_rate_pct"], 4),
                "resolved_keys": resolved_k,
                "remaining_keys": remaining_k,
                "regressed_keys": regressed_k,
                "column_deltas": col_deltas,
            })

        return {
            "baseline_run": {
                "run_id": base_run["run_id"],
                "name": base_run["name"],
                "created_at": base_run["created_at"],
                "overall_match_rate_pct": base_run["overall_match_rate_pct"],
                "total_discrepancies": base_run["total_discrepancies"],
            },
            "candidate_run": {
                "run_id": cand_run["run_id"],
                "name": cand_run["name"],
                "created_at": cand_run["created_at"],
                "overall_match_rate_pct": cand_run["overall_match_rate_pct"],
                "total_discrepancies": cand_run["total_discrepancies"],
            },
            "totals": {
                "resolved_keys": tot_resolved,
                "remaining_keys": tot_remaining,
                "regressed_keys": tot_regressed,
                "match_rate_delta_pct": round(
                    cand_run["overall_match_rate_pct"] - base_run["overall_match_rate_pct"], 4
                ),
            },
            "feeds": feed_comparisons,
        }
