#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
file_comp_optimized.py - Backward-Compatible Entrypoint & Public API Adapter for ReconForge v2.0.

All reconciliation, ingestion, normalization, Auto-PK, diagnostic, and reporting logic lives in
`backend.recon_engine` and `cli.py` so CLI, Python callers, and FastAPI share one verified engine.
The legacy implementation snapshot is archived in `legacy/file_comp_optimized_original.py` with workstation paths redacted.
"""
from __future__ import annotations

import sys
from typing import Any, Dict, List, Optional, Sequence

from backend.recon_engine import (
    COL_COMPARE_BATCH,
    COMPRESSION_EXTS,
    DEFAULT_IGNORE_COLUMNS,
    DEFAULT_KEY_COLUMNS,
    DEFAULT_KNOWN_PREFIXES,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_PATH_A,
    DEFAULT_PATH_B,
    MATCHED_SAMPLE_ROWS,
    MAX_EXCEL_SAMPLE_ROWS,
    PK_CANDIDATE_POOL,
    PK_MAX_COMBO,
    STATUS_ORDER,
    SUPPORTED_DATA_EXTS,
    BatchRunResult,
    Config,
    ConfigurationError,
    DuplicateKeyError,
    KeyReviewRequiredError,
    ManifestValidationError,
    PairRunResult,
    ReconStats,
    build_configs_from_dict_list,
    execute_single_pair,
    get_next_version_dir,
    load_manifest_jobs,
    pair_directory_files,
    propose_directory_pairs,
    qident,
    qlit,
    resolve_input_path,
    run,
    run_bulk_batch,
    write_excel_report,
    write_json_file,
    write_master_batch_excel,
)
from cli import main as _cli_main

# Mutable module-level batch list preserved for legacy programmatic callers
DEFAULT_BATCH_JOBS: List[Dict[str, Any]] = []


def main(argv: Optional[Sequence[str]] = None) -> int:
    return _cli_main(
        argv,
        default_batch_jobs=DEFAULT_BATCH_JOBS,
        default_path_a=DEFAULT_PATH_A,
        default_path_b=DEFAULT_PATH_B,
        default_output_dir=DEFAULT_OUTPUT_DIR,
    )


__all__ = [
    "DEFAULT_PATH_A",
    "DEFAULT_PATH_B",
    "DEFAULT_OUTPUT_DIR",
    "DEFAULT_BATCH_JOBS",
    "DEFAULT_KEY_COLUMNS",
    "DEFAULT_IGNORE_COLUMNS",
    "MAX_EXCEL_SAMPLE_ROWS",
    "MATCHED_SAMPLE_ROWS",
    "PK_CANDIDATE_POOL",
    "PK_MAX_COMBO",
    "COL_COMPARE_BATCH",
    "STATUS_ORDER",
    "SUPPORTED_DATA_EXTS",
    "COMPRESSION_EXTS",
    "DEFAULT_KNOWN_PREFIXES",
    "Config",
    "PairRunResult",
    "BatchRunResult",
    "ReconStats",
    "DuplicateKeyError",
    "ConfigurationError",
    "ManifestValidationError",
    "KeyReviewRequiredError",
    "qident",
    "qlit",
    "get_next_version_dir",
    "resolve_input_path",
    "pair_directory_files",
    "propose_directory_pairs",
    "load_manifest_jobs",
    "build_configs_from_dict_list",
    "execute_single_pair",
    "run_bulk_batch",
    "run",
    "write_excel_report",
    "write_master_batch_excel",
    "write_json_file",
    "main",
]


if __name__ == "__main__":
    sys.exit(main())
