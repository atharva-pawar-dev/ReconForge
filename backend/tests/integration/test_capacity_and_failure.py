"""Controlled capacity, wide-schema, constrained-memory spill, concurrency, and cancellation cleanup tests."""
from __future__ import annotations

import csv
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app
from backend.app.settings import AppSettings
from backend.recon_engine import Config, execute_single_pair


def test_wide_schema_duplicate_heavy_mismatch_under_constrained_memory_and_cleanup(tmp_path: Path) -> None:
    """
    Exercise multi-batch (>25 columns) column comparisons, high duplicate + mismatch load,
    and constrained DuckDB 192MB memory_limit while verifying exact totals and spill cleanup.
    """
    src = tmp_path / "wide_src.csv"
    tgt = tmp_path / "wide_tgt.csv"
    n_val_cols = 35
    headers = ["ID"] + [f"COL_{i:02d}" for i in range(n_val_cols)]

    with open(src, "w", encoding="utf-8", newline="") as fs, open(tgt, "w", encoding="utf-8", newline="") as ft:
        ws = csv.writer(fs)
        wt = csv.writer(ft)
        ws.writerow(headers)
        wt.writerow(headers)
        for i in range(1, 3001):
            row_s = [f"K{i:05d}"] + [f"V{i}_{c}" for c in range(n_val_cols)]
            row_t = list(row_s)
            if i % 3 == 0:
                # Mutate column in batch #2 (>25 columns) to verify multi-batch mismatch capture
                row_t[-1] = f"DRIFT_{i}"
            ws.writerow(row_s)
            wt.writerow(row_t)
            if i % 20 == 0:
                # Duplicate key emission
                ws.writerow(row_s)
                wt.writerow(row_t)

    out_dir = tmp_path / "out_wide"
    res = execute_single_pair(
        Config(
            path_a=str(src),
            path_b=str(tgt),
            output_dir=str(out_dir),
            key_columns=["ID"],
            dup_mode="multiset",
            memory_limit="192MB",
            threads=2,
            persist_diff_db=True,
        ),
        quiet_console=True,
    )
    assert res.status == "FAIL"
    # 3000 unique keys + 150 duplicate occurrence rows = 3150 aligned rows
    assert res.source_rows == 3150
    assert res.target_rows == 3150
    # Exactly i % 3 == 0 (1000 keys + 50 duplicate multiples on i % 60 == 0 => 1050)
    assert res.value_mismatch == 1050
    assert res.matched == 2100

    # Verify all transient duckdb_spill_* temp directories were cleaned up cleanly
    leftover_spill = [p for p in out_dir.rglob("duckdb_spill_*")]
    assert leftover_spill == []


def test_concurrent_api_queue_cancellation_and_clean_spill_state(tmp_path: Path) -> None:
    """
    Configure max_concurrent_runs=1, submit multiple concurrent runs via API, cancel one
    while queued/active, and verify terminal states and zero orphaned spill folders.
    """
    ws = tmp_path / "ws_conc"
    data_dir = tmp_path / "data_conc"
    runs_dir = tmp_path / "runs_conc"
    ws.mkdir(parents=True)

    src = ws / "s.csv"
    tgt = ws / "t.csv"
    with open(src, "w", encoding="utf-8", newline="") as fs, open(tgt, "w", encoding="utf-8", newline="") as ft:
        ws_c = csv.writer(fs)
        wt_c = csv.writer(ft)
        ws_c.writerow(["ID", "V1", "V2"])
        wt_c.writerow(["ID", "V1", "V2"])
        for i in range(1, 20001):
            ws_c.writerow([str(i), f"A{i}", f"B{i}"])
            wt_c.writerow([str(i), f"A{i}", f"B{i}" if i % 100 else "DIFF"])

    settings = AppSettings(
        host="127.0.0.1",
        port=8000,
        workspace_root=ws,
        data_root=data_dir,
        runs_root=runs_dir,
        auth_mode="local_loopback",
        max_concurrent_runs=1,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        run_ids = []
        for idx in range(3):
            r = client.post(
                "/api/runs",
                json={"name": f"Conc_{idx}", "mode": "single", "source_path": str(src), "target_path": str(tgt), "rules": {"key_columns": ["ID"]}},
            )
            assert r.status_code == 202
            run_ids.append(r.json()["run_id"])

        # Cancel the 3rd queued run immediately
        cancel_resp = client.post(f"/api/runs/{run_ids[2]}/cancel")
        assert cancel_resp.status_code == 200

        terminals = {}
        for _ in range(160):
            for rid in run_ids:
                if rid not in terminals:
                    st = client.get(f"/api/runs/{rid}").json()["status"]
                    if st in ("SUCCEEDED", "FAILED", "CANCELLED", "INTERRUPTED"):
                        terminals[rid] = st
            if len(terminals) == 3:
                break
            time.sleep(0.1)

        assert len(terminals) == 3
        assert terminals[run_ids[0]] == "SUCCEEDED"
        assert terminals[run_ids[1]] == "SUCCEEDED"
        assert terminals[run_ids[2]] in ("CANCELLED", "SUCCEEDED")

        leftover_spill = [p for p in runs_dir.rglob("duckdb_spill_*")]
        assert leftover_spill == []
