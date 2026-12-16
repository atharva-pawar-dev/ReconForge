"""Dataset, folder-batch, shard, and manifest inspection service with Auto-PK preview."""
from __future__ import annotations

import tempfile
from typing import Any, Dict, List

import duckdb

from backend.recon_engine import (
    Config,
    create_input_view,
    discover_directory_pairs_detailed,
    discover_primary_keys,
    inspect_file_or_shards,
    load_manifest_jobs,
)
from backend.recon_engine.reconcile import materialize_normalized_from_view

from ..schemas import InspectRequest
from ..settings import AppSettings
from .filesystem_service import FilesystemService


class InspectService:
    def __init__(self, settings: AppSettings, fs: FilesystemService):
        self._settings = settings
        self._fs = fs

    def _preview_pk_candidates(
        self,
        src_path: str,
        tgt_path: str,
        merge_shards: bool,
        req: InspectRequest,
    ) -> Dict[str, Any]:
        """Run bounded-sample Auto-PK evaluation for UI Rule Studio without starting a full run."""
        cfg = Config(
            path_a=src_path,
            path_b=tgt_path,
            merge_shards=merge_shards,
            header_override_src=req.header_override_src,
            header_override_tgt=req.header_override_tgt,
            delimiter_override_src=req.delimiter_override_src,
            delimiter_override_tgt=req.delimiter_override_tgt,
            require_reliable_pk=False,
            pk_large_table_threshold=100_000,
            pk_sample_size=50_000,
        )
        with tempfile.TemporaryDirectory(prefix="recon_inspect_") as tmp_dir:
            con = duckdb.connect(":memory:")
            try:
                con.execute("SET memory_limit = '512MB'")
                con.execute("SET threads = 2")
                s_ing = create_input_view(con, src_path, "s_v", "source", cfg, tmp_dir, compute_hashes=False)
                t_ing = create_input_view(con, tgt_path, "t_v", "target", cfg, tmp_dir, compute_hashes=False)

                # Bound inspection PK scan to 50,000 rows max so `/api/inspect` stays interactive
                is_full = (s_ing.loaded_row_count <= 50_000 and t_ing.loaded_row_count <= 50_000)
                con.execute("CREATE VIEW s_v_cap AS SELECT * FROM s_v LIMIT 50000")
                con.execute("CREATE VIEW t_v_cap AS SELECT * FROM t_v LIMIT 50000")
                h_a = materialize_normalized_from_view(con, "s_v_cap", "s_n", s_ing.canonical_headers, {}, cfg)
                h_b = materialize_normalized_from_view(con, "t_v_cap", "t_n", t_ing.canonical_headers, {}, cfg)

                na = int(con.execute("SELECT COUNT(*) FROM s_n").fetchone()[0])
                nb = int(con.execute("SELECT COUNT(*) FROM t_n").fetchone()[0])
                common = [c for c in h_a if c in set(h_b)]
                only_a = [c for c in h_a if c not in set(h_b)]
                only_b = [c for c in h_b if c not in set(h_a)]

                pk_cands: List[Dict[str, Any]] = []
                review_required = False
                review_reason = ""
                if common and req.suggest_keys:
                    _, _, cands = discover_primary_keys(con, "s_n", "t_n", common, na, nb, cfg)
                    for c in cands:
                        cd = c.to_dict()
                        if not is_full:
                            cd["verified_full_data"] = False
                            cd["sampled_ranking_used"] = True
                        pk_cands.append(cd)
                    if not pk_cands or (na > 0 and nb > 0 and pk_cands[0]["overlap_count"] == 0) or min(pk_cands[0]["uniqueness_rate_src"], pk_cands[0]["uniqueness_rate_tgt"]) < 0.50:
                        review_required = True
                        review_reason = "No high-confidence unique overlapping key detected; manual key review required."
                elif not common:
                    review_required = True
                    review_reason = "Zero common column names between Source and Target; configure a Column Map first."

                return {
                    "common_columns": common,
                    "only_in_source": only_a,
                    "only_in_target": only_b,
                    "pk_candidates": pk_cands,
                    "pk_review_required": review_required,
                    "pk_review_reason": review_reason,
                }
            finally:
                con.close()

    def inspect(self, req: InspectRequest) -> Dict[str, Any]:
        if req.mode in ("single", "shards"):
            if not req.source_path or not req.target_path:
                raise ValueError("Both source_path and target_path are required for single/shards inspection.")
            is_shards = req.mode == "shards"
            s_clean = self._fs.validate_input_spec(req.source_path, allow_shards=is_shards)
            t_clean = self._fs.validate_input_spec(req.target_path, allow_shards=is_shards)

            s_meta = inspect_file_or_shards(
                s_clean,
                merge_shards=is_shards,
                header_override=req.header_override_src,
                delimiter_override=req.delimiter_override_src,
            )
            t_meta = inspect_file_or_shards(
                t_clean,
                merge_shards=is_shards,
                header_override=req.header_override_tgt,
                delimiter_override=req.delimiter_override_tgt,
            )
            alignment_preview = self._preview_pk_candidates(s_clean, t_clean, is_shards, req)
            return {
                "mode": req.mode,
                "source": s_meta.to_dict(),
                "target": t_meta.to_dict(),
                **alignment_preview,
            }

        if req.mode == "folder":
            if not req.source_path or not req.target_path:
                raise ValueError("Both source_path and target_path directories are required for folder inspection.")
            s_dir = str(self._fs.validate_allowed_path(req.source_path, allow_glob=False))
            t_dir = str(self._fs.validate_allowed_path(req.target_path, allow_glob=False))

            details = discover_directory_pairs_detailed(
                s_dir,
                t_dir,
                req.pair_prefixes,
                req.environment_aliases,
            )
            source_files: List[Dict[str, Any]] = details["source_files"]
            target_files: List[Dict[str, Any]] = details["target_files"]
            for fitem in source_files:
                self._fs.validate_allowed_path(fitem["path"], allow_glob=False)
            for fitem in target_files:
                self._fs.validate_allowed_path(fitem["path"], allow_glob=False)

            proposals = details["proposals"]
            orphan_s = details["orphan_src"]
            orphan_t = details["orphan_tgt"]

            enriched_proposals = []
            for p in proposals:
                self._fs.validate_allowed_path(p.source_path, allow_glob=False)
                self._fs.validate_allowed_path(p.target_path, allow_glob=False)
                pd = p.to_dict()
                try:
                    si = inspect_file_or_shards(p.source_path, preview_limit=3)
                    ti = inspect_file_or_shards(p.target_path, preview_limit=3)
                    pd["source_columns"] = [c["canonical_name"] for c in si.columns]
                    pd["target_columns"] = [c["canonical_name"] for c in ti.columns]
                    pd["source_row_estimate"] = si.row_count_exact if si.row_count_exact is not None else si.row_count_estimate
                    pd["target_row_estimate"] = ti.row_count_exact if ti.row_count_exact is not None else ti.row_count_estimate
                except Exception as exc:
                    pd["inspect_warning"] = str(exc)
                enriched_proposals.append(pd)

            auto_count = sum(1 for p in proposals if p.status == "AUTO_PAIRED")
            review_count = sum(1 for p in proposals if p.status == "NEEDS_REVIEW")
            ambiguous_count = sum(
                1 for p in proposals if p.status == "NEEDS_REVIEW" and p.rule == "AMBIGUOUS_STEM_COLLISION"
            )
            n_src = len(source_files)
            n_tgt = len(target_files)
            if not source_files and not target_files:
                diag = "Neither the Source nor Target folder contains supported data files (.csv, .tsv, .psv, .xlsx, .parquet, .jsonl)."
            elif not source_files or not target_files:
                diag = (
                    f"{n_src} source file(s) and {n_tgt} target file(s) discovered. "
                    "Both directories need supported data files to form pairs."
                )
            elif auto_count > 0 and review_count == 0 and not orphan_s and not orphan_t:
                diag = (
                    f"{n_src} source files and {n_tgt} target files discovered. "
                    f"All {auto_count} pairs matched successfully."
                )
            elif auto_count > 0:
                tail = (
                    f". {review_count} pair(s) need your review."
                    if review_count
                    else f"; {len(orphan_s)} source / {len(orphan_t)} target file(s) unmatched."
                )
                diag = (
                    f"{n_src} source files and {n_tgt} target files discovered. "
                    f"{auto_count} pair(s) matched automatically{tail}"
                )
            elif review_count > 0:
                diag = (
                    f"{n_src} source files and {n_tgt} target files discovered. "
                    f"0 matched automatically and {review_count} pair(s) need your review — confirm suggestions or adjust Target mappings in the manual 1-to-1 selector."
                )
            else:
                diag = (
                    f"{n_src} source files and {n_tgt} target files discovered, but no reliable matches were found. "
                    "Use the manual 1-to-1 selector below or review filename differences, prefixes, and environment aliases."
                )

            return {
                "mode": "folder",
                "source_dir": s_dir,
                "target_dir": t_dir,
                "proposals": enriched_proposals,
                "source_files": source_files,
                "target_files": target_files,
                "unpaired_source": orphan_s,
                "unpaired_target": orphan_t,
                "unsupported_source": details["unsupported_source"],
                "unsupported_target": details["unsupported_target"],
                "unmatched_reasons": details["unmatched_reasons"],
                "effective_normalization": details["effective_normalization"],
                "auto_paired_count": auto_count,
                "needs_review_count": review_count,
                "ambiguous_count": ambiguous_count,
                "diagnostic_summary": diag,
            }

        if req.mode == "manifest":
            if not req.manifest_path:
                raise ValueError("manifest_path is required for manifest inspection.")
            m_path = str(self._fs.validate_allowed_path(req.manifest_path, allow_glob=False))
            jobs = load_manifest_jobs(m_path, Config())
            job_previews = []
            for idx, j in enumerate(jobs, 1):
                # Validate resolved paths inside manifest against filesystem allowlist too!
                self._fs.validate_input_spec(j.path_a, allow_shards=j.merge_shards)
                self._fs.validate_input_spec(j.path_b, allow_shards=j.merge_shards)
                job_previews.append({
                    "index": idx,
                    "feed_name": j.feed_name,
                    "source_path": j.path_a,
                    "target_path": j.path_b,
                    "key_columns": j.key_columns,
                    "dup_mode": j.dup_mode,
                    "abs_tol": j.abs_tol,
                    "rel_tol": j.rel_tol,
                })
            return {
                "mode": "manifest",
                "manifest_path": m_path,
                "job_count": len(job_previews),
                "jobs": job_previews,
            }

        raise ValueError(f"Unsupported inspection mode: {req.mode}")
