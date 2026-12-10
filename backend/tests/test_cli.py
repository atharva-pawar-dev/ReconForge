"""CLI compatibility tests for both legacy `file_comp_optimized.py` and `cli.py`."""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

import file_comp_optimized as legacy_mod
from cli import cleanup_owned_run_dirs

ROOT = Path(__file__).resolve().parents[2]
PYTHON_EXE = sys.executable


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return str(path)


def test_legacy_help_and_unconfigured_error() -> None:
    proc_help = subprocess.run(
        [PYTHON_EXE, str(ROOT / "file_comp_optimized.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_help.returncode == 0
    for flag in ("--src", "--tgt", "--manifest", "--config", "--dup-mode", "--merge-shards", "--parallel-jobs"):
        assert flag in proc_help.stdout

    # Unconfigured invocation returns exit code 1 with actionable message
    env = dict(os.environ)
    env.pop("RECONFORGE_DEFAULT_SRC", None)
    env.pop("RECONFORGE_DEFAULT_TGT", None)
    proc_empty = subprocess.run(
        [PYTHON_EXE, str(ROOT / "file_comp_optimized.py")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc_empty.returncode == 1


def test_legacy_single_pair_exit_codes_config_precedence_and_shards(tmp_path: Path) -> None:
    s1 = _write_csv(tmp_path / "a.csv", ["ID", "AMT"], [["1", "100.00"], ["2", "200.00"]])
    t1_pass = _write_csv(tmp_path / "b_pass.csv", ["ID", "AMT"], [["1", "100.00"], ["2", "200.00"]])
    t1_fail = _write_csv(tmp_path / "b_fail.csv", ["ID", "AMT"], [["1", "100.00"], ["2", "250.00"]])

    # Exact match -> exit code 0
    rc_pass = legacy_mod.main(["--src", s1, "--tgt", t1_pass, "--out", str(tmp_path / "out_pass"), "--keys", "ID"])
    assert rc_pass == 0

    # Discrepancy -> exit code 2
    rc_fail = legacy_mod.main(["--src", s1, "--tgt", t1_fail, "--out", str(tmp_path / "out_fail"), "--keys", "ID"])
    assert rc_fail == 2

    # Config file with abs_tol=1.0 (would fail 50 diff), overridden on CLI with --abs-tol 60.0 -> exit code 0!
    cfg_file = tmp_path / "job.yaml"
    cfg_file.write_text(
        yaml.safe_dump({"src": s1, "tgt": t1_fail, "out": str(tmp_path / "out_cfg"), "keys": ["ID"], "abs_tol": 1.0}),
        encoding="utf-8",
    )
    assert legacy_mod.main(["--config", str(cfg_file)]) == 2
    assert legacy_mod.main(["--config", str(cfg_file), "--abs-tol", "60.0"]) == 0


def test_folder_bulk_ambiguous_orphan_manifests_and_parallel_fault_isolation(tmp_path: Path) -> None:
    src_dir = tmp_path / "bulk_src"
    tgt_dir = tmp_path / "bulk_tgt"

    # Unambiguous pair
    _write_csv(src_dir / "Orders_20261009.csv", ["ID", "V"], [["1", "A"]])
    _write_csv(tgt_dir / "APT_Orders_20261009.csv", ["ID", "V"], [["1", "A"]])
    # Orphan source file
    _write_csv(src_dir / "Unmatched_Orphan.csv", ["ID", "V"], [["1", "X"]])
    # Ambiguous stem collision (2 sources matching 1 target stem!) -> must NOT auto-pair!
    _write_csv(src_dir / "Invoices_20261001.csv", ["ID", "V"], [["1", "10"]])
    _write_csv(src_dir / "Invoices_20261002.csv", ["ID", "V"], [["1", "20"]])
    _write_csv(tgt_dir / "APT_Invoices_20261009.csv", ["ID", "V"], [["1", "10"]])

    rc_folder = legacy_mod.main(["--src", str(src_dir), "--tgt", str(tgt_dir), "--out", str(tmp_path / "out_folder")])
    assert rc_folder == 2  # Clean Orders pair passed, but orphan + ambiguous files yield exit code 2!

    # Multi-row broken manifest reports ALL row errors together and exits 1
    bad_manifest = tmp_path / "bad_manifest.csv"
    _write_csv(
        bad_manifest,
        ["name", "src", "tgt", "abs_tol"],
        [
            ["Bad1", "missing_a.csv", "missing_b.csv", "0"],
            ["Bad2", str(src_dir / "Orders_20261009.csv"), str(tgt_dir / "APT_Orders_20261009.csv"), "-5.0"],
        ],
    )
    assert legacy_mod.main(["--manifest", str(bad_manifest), "--out", str(tmp_path / "out_badm")]) == 1

    # Parallel batch (--parallel-jobs 2) with 1 valid pair and 1 pair with missing PK -> exit code 1,
    # while valid pair artifacts and Master_Batch_Summary.xlsx are still preserved!
    broken_s = _write_csv(tmp_path / "par_broken_s.csv", ["ID", "V"], [["1", "A"]])
    broken_t = _write_csv(tmp_path / "par_broken_t.csv", ["ID", "V"], [["1", "A"]])
    par_manifest = tmp_path / "parallel_manifest.json"
    par_manifest.write_text(
        json.dumps({
            "jobs": [
                {
                    "name": "GoodFeed",
                    "src": str(src_dir / "Orders_20261009.csv"),
                    "tgt": str(tgt_dir / "APT_Orders_20261009.csv"),
                    "keys": ["ID"],
                },
                {
                    "name": "BrokenKeyFeed",
                    "src": broken_s,
                    "tgt": broken_t,
                    "keys": ["NON_EXISTENT_PK"],
                },
            ]
        }),
        encoding="utf-8",
    )
    par_out = tmp_path / "out_parallel"
    proc_par = subprocess.run(
        [
            PYTHON_EXE,
            str(ROOT / "cli.py"),
            "--manifest",
            str(par_manifest),
            "--out",
            str(par_out),
            "--parallel-jobs",
            "2",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_par.returncode == 1
    batch_folder = par_out / "Batch_Reconciliation"
    assert (batch_folder / "Master_Batch_Summary.xlsx").is_file()
    summary_data = json.loads((batch_folder / "batch_summary.json").read_text(encoding="utf-8"))
    assert summary_data["counts"]["passed"] == 1
    assert summary_data["counts"]["errors"] == 1
    assert os.path.isfile(summary_data["pairs"][0]["excel_report"])

    # Retention cleanup removes ONLY ReconForge-owned folders, never arbitrary user directories
    user_keep_dir = par_out / "Important_User_Folder"
    user_keep_dir.mkdir(parents=True)
    (user_keep_dir / "notes.txt").write_text("do not delete", encoding="utf-8")

    cleanup_res = cleanup_owned_run_dirs(str(par_out), older_than_days=0.0)
    assert str(batch_folder) in cleanup_res["deleted_directories"]
    assert user_keep_dir.is_dir()
    assert (user_keep_dir / "notes.txt").is_file()
