"""Core correctness tests for normalization, tolerances, PK discovery, duplicate/null-key semantics, and diff store."""
from __future__ import annotations

import csv
import os
import py_compile
from pathlib import Path

import duckdb
import pytest

from backend.recon_engine import (
    Config,
    ConfigurationError,
    DuplicateKeyError,
    KeyReviewRequiredError,
    build_norm_expr,
    discover_primary_keys,
    execute_single_pair,
    query_pair_diffs,
    reconcile_duckdb,
    validate_and_plan_column_mapping,
)


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)
    return str(path)


def test_all_python_modules_compile() -> None:
    root = Path(__file__).resolve().parents[3]
    targets = [root / "cli.py", root / "file_comp_optimized.py"]
    targets.extend((root / "backend" / "recon_engine").glob("*.py"))
    for p in targets:
        py_compile.compile(str(p), doraise=True)


def test_decimal_exactness_and_leading_zeros() -> None:
    con = duckdb.connect(":memory:")
    cfg = Config()
    con.execute(
        "CREATE TABLE t (v VARCHAR); "
        "INSERT INTO t VALUES "
        "('1.00000000001'), ('1.00000000002'), ('-1e-12'), ('0'), ('-0.000'), "
        "('-1e-30'), ('00123'), ('123'), ('+00123'), ('NAN'), ('null'), ('')"
    )
    expr = build_norm_expr("v", is_key=False, cfg=cfg)
    rows = con.execute(f"SELECT v, {expr} AS norm FROM t").fetchall()
    norm_map = {r[0]: r[1] for r in rows}

    # Exact 11-decimal distinction (no IEEE-754 collapse)
    assert norm_map["1.00000000001"] == "1.00000000001"
    assert norm_map["1.00000000002"] == "1.00000000002"
    assert norm_map["1.00000000001"] != norm_map["1.00000000002"]

    # -1e-12 and -1e-30 remain distinct from 0; -0.000 canonicalizes to '0'
    assert norm_map["0"] == "0"
    assert norm_map["-0.000"] == "0"
    assert norm_map["-1e-12"] == "-0.000000000001"
    assert norm_map["-1e-12"] != norm_map["0"]
    assert norm_map["-1e-30"] != norm_map["0"]

    # Unsigned leading-zero code preserved; signed +00123 follows numeric literal rule
    assert norm_map["00123"] == "00123"
    assert norm_map["123"] == "123"
    assert norm_map["00123"] != norm_map["123"]
    assert norm_map["+00123"] == "123"

    # Declared NULL policy (treat_nan_as_null=True default)
    assert norm_map["NAN"] is None
    assert norm_map["null"] is None
    assert norm_map[""] is None

    # Disabling treat_nan_as_null preserves 'NAN' as string
    cfg_keep_nan = Config(treat_nan_as_null=False)
    expr2 = build_norm_expr("v", is_key=False, cfg=cfg_keep_nan)
    nan_val = con.execute(f"SELECT {expr2} FROM t WHERE v = 'NAN'").fetchone()[0]
    assert nan_val == "nan"
    con.close()


def test_decimal_safe_tolerances_and_leading_zero_protection(tmp_path: Path) -> None:
    # 1000000000.00000001 vs 1000000000.00000005 loses difference in IEEE-754 DOUBLE (diff=4e-8)
    src = _write_csv(
        tmp_path / "src.csv",
        ["ID", "HIGH_PREC_AMT", "CODE", "PER_COL_AMT"],
        [
            ["1", "1000000000.00000001", "00123", "100.00"],
            ["2", "-1e-12", "ABC", "200.00"],
        ],
    )
    tgt = _write_csv(
        tmp_path / "tgt.csv",
        ["ID", "HIGH_PREC_AMT", "CODE", "PER_COL_AMT"],
        [
            ["1", "1000000000.00000005", "123", "100.40"],
            ["2", "0", "ABC", "200.40"],
        ],
    )

    # Under abs_tol=1e-8 (< 4e-8), row 1 HIGH_PREC_AMT must FAIL (DOUBLE would have falsely passed it!)
    res_tight = execute_single_pair(
        Config(
            path_a=src,
            path_b=tgt,
            output_dir=str(tmp_path / "out1"),
            key_columns=["ID"],
            abs_tol=1e-8,
            col_tolerances={"PER_COL_AMT": {"abs_tol": 0.5, "rel_tol": 0.0}},
        ),
        quiet_console=True,
    )
    assert res_tight.status == "FAIL"
    assert res_tight.column_mismatches["HIGH_PREC_AMT"] == 1  # Row 1 differs by 4e-8 > 1e-8; Row 2 differs by 1e-12 <= 1e-8!
    assert res_tight.column_mismatches["CODE"] == 1           # '00123' != '123' despite numeric tolerance!
    assert "PER_COL_AMT" not in res_tight.column_mismatches   # 0.40 <= 0.50 per-column override

    # Under abs_tol=1e-7 (> 4e-8), HIGH_PREC_AMT passes, while CODE '00123' vs '123' STILL fails!
    res_wide = execute_single_pair(
        Config(
            path_a=src,
            path_b=tgt,
            output_dir=str(tmp_path / "out2"),
            key_columns=["ID"],
            abs_tol=1e-7,
            col_tolerances={"PER_COL_AMT": {"abs_tol": 0.5, "rel_tol": 0.0}},
        ),
        quiet_console=True,
    )
    assert "HIGH_PREC_AMT" not in res_wide.column_mismatches
    assert res_wide.column_mismatches == {"CODE": 1}

    # Negative tolerance rejected immediately
    with pytest.raises(ConfigurationError):
        Config(abs_tol=-0.01)
    with pytest.raises(ConfigurationError):
        Config(rel_tol=-1e-5)


def test_date_policies_timestamps_booleans_case_and_trim(tmp_path: Path) -> None:
    src = _write_csv(
        tmp_path / "src.csv",
        ["ID", "EVENT_DT", "EVENT_TS", "FLAG", "LABEL"],
        [
            ["1", "05/06/2026", "2026-05-06T10:00:00Z", "Y", "  Alpha "],
            ["2", "2026/10/25", "2026-10-25", "false", "Beta"],
        ],
    )
    tgt = _write_csv(
        tmp_path / "tgt.csv",
        ["ID", "EVENT_DT", "EVENT_TS", "FLAG", "LABEL"],
        [
            ["1", "2026-05-06", "2026-05-06", "true", "alpha"],
            ["2", "25-10-2026", "2026-10-25", "N", "Beta"],
        ],
    )

    # Under MDY date_order + normalize_booleans:
    # - Row 1 EVENT_DT: '05/06/2026' (MDY -> 2026-05-06) matches '2026-05-06'
    # - Row 2 EVENT_DT: '2026/10/25' matches unambiguous '25-10-2026'
    # - Row 1 EVENT_TS: timezone-aware timestamp '2026-05-06T10:00:00Z' stays DISTINCT from pure date '2026-05-06'!
    res_mdy = execute_single_pair(
        Config(
            path_a=src,
            path_b=tgt,
            output_dir=str(tmp_path / "out_mdy"),
            key_columns=["ID"],
            normalize_dates=True,
            date_order="MDY",
            normalize_booleans=True,
        ),
        quiet_console=True,
    )
    assert res_mdy.column_mismatches == {"EVENT_TS": 1}

    # Under DMY date_order, ambiguous '05/06/2026' becomes June 5 (2026-06-05) != '2026-05-06'!
    res_dmy = execute_single_pair(
        Config(
            path_a=src,
            path_b=tgt,
            output_dir=str(tmp_path / "out_dmy"),
            key_columns=["ID"],
            normalize_dates=True,
            date_order="DMY",
            normalize_booleans=True,
            case_sensitive=True,
            no_trim=True,
        ),
        quiet_console=True,
    )
    assert res_dmy.column_mismatches["EVENT_DT"] == 1
    assert res_dmy.column_mismatches["LABEL"] == 1


def test_column_mapping_validation_collisions_and_cycles() -> None:
    # Missing source column fails before mutation
    with pytest.raises(ConfigurationError, match="missing Source column"):
        validate_and_plan_column_mapping(["ID", "AMT"], ["ID", "AMOUNT"], {"NON_EXISTENT": "AMOUNT"})

    # Missing target column fails before mutation
    with pytest.raises(ConfigurationError, match="absent from Target"):
        validate_and_plan_column_mapping(["ID", "AMT"], ["ID", "AMOUNT"], {"AMT": "WRONG_TGT"})

    # Collision with existing unmapped column fails before mutation
    with pytest.raises(ConfigurationError, match="collision"):
        validate_and_plan_column_mapping(["ID", "A", "B"], ["ID", "B"], {"A": "B"})

    # Swap cycle A->B, B->A succeeds cleanly without collision
    mapped, renames = validate_and_plan_column_mapping(["ID", "A", "B"], ["ID", "A", "B"], {"A": "B", "B": "A"})
    assert mapped == ["ID", "B", "A"]
    assert renames == {"A": "B", "B": "A"}


def test_null_keys_duplicates_and_no_primary_key_index_on_mismatch_table(tmp_path: Path) -> None:
    src = _write_csv(
        tmp_path / "src.csv",
        ["K1", "K2", "VAL"],
        [
            ["A", "1", "10"],
            ["A", "1", "20"],   # Duplicate key (A, 1)
            ["B", "", "30"],    # Null composite key part K2 -> INVALID_KEY_IN_SOURCE_A
            ["", "", "40"],     # Full null key -> INVALID_KEY_IN_SOURCE_A
            ["C", "1", "50"],
        ],
    )
    tgt = _write_csv(
        tmp_path / "tgt.csv",
        ["K1", "K2", "VAL"],
        [
            ["A", "1", "20"],
            ["A", "1", "10"],   # Duplicate key (A, 1) in reverse order!
            ["B", "", "30"],    # Null composite key part K2 -> MUST NOT match Source's ("B", "")!
            ["", "", "40"],     # Full null key -> MUST NOT match Source's ("", "")!
            ["C", "1", "99"],   # Value mismatch on (C, 1)
        ],
    )

    # 1. dup_mode='first': first (A,1)=10 vs first (A,1)=20 -> mismatch, 1 dup each, 2 invalid keys each!
    res_first = execute_single_pair(
        Config(path_a=src, path_b=tgt, output_dir=str(tmp_path / "first"), key_columns=["K1", "K2"], dup_mode="first"),
        quiet_console=True,
    )
    assert res_first.status == "FAIL"
    assert res_first.exit_code == 2
    assert res_first.invalid_keys_src == 2
    assert res_first.invalid_keys_tgt == 2
    assert res_first.duplicates_src == 1
    assert res_first.duplicates_tgt == 1
    assert res_first.value_mismatch == 2  # (A,1) 10!=20 and (C,1) 50!=99
    assert res_first.matched == 0

    # 2. dup_mode='multiset': pairs duplicate occurrences deterministically by value (10<->10, 20<->20) -> 2 matched!
    res_multi = execute_single_pair(
        Config(path_a=src, path_b=tgt, output_dir=str(tmp_path / "multi"), key_columns=["K1", "K2"], dup_mode="multiset"),
        quiet_console=True,
    )
    assert res_multi.matched == 2         # Both (A,1) occurrences matched 1-to-1 without many-to-many multiplication!
    assert res_multi.value_mismatch == 1  # Only (C,1) mismatched
    assert res_multi.duplicates_src == 0
    assert res_multi.duplicates_tgt == 0
    assert res_multi.invalid_keys_src == 2
    assert res_multi.invalid_keys_tgt == 2

    # 3. dup_mode='error': halts before comparison with exit_code=2 and exact duplicate counts
    res_err = execute_single_pair(
        Config(path_a=src, path_b=tgt, output_dir=str(tmp_path / "err"), key_columns=["K1", "K2"], dup_mode="error"),
        quiet_console=True,
    )
    assert res_err.status == "FAIL"
    assert res_err.exit_code == 2
    assert res_err.duplicates_src == 1
    assert res_err.duplicates_tgt == 1
    assert "DuplicateKeyError" == res_err.error_class

    # 4. Verify DuckDB mismatch_pairs table and persistent pair_diffs.duckdb have ZERO PRIMARY KEY / ART indexes
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE s (__row_id BIGINT, K VARCHAR, V VARCHAR); INSERT INTO s VALUES (1, '1', 'a')")
    con.execute("CREATE TABLE t (__row_id BIGINT, K VARCHAR, V VARCHAR); INSERT INTO t VALUES (1, '1', 'b')")
    reconcile_duckdb(con, "s", "t", ["K"], ["V"], 1, 1, Config())
    idx_count = con.execute("SELECT COUNT(*) FROM duckdb_indexes() WHERE table_name = 'mismatch_pairs'").fetchone()[0]
    assert idx_count == 0
    con.close()

    diff_con = duckdb.connect(res_first.diff_db_path, read_only=True)
    diff_idx_count = diff_con.execute("SELECT COUNT(*) FROM duckdb_indexes()").fetchone()[0]
    diff_con.close()
    assert diff_idx_count == 0


def test_auto_pk_sampled_ranking_catches_out_of_sample_duplicate() -> None:
    """
    Prove that when dataset exceeds pk_large_table_threshold:
    1. Sampled ranking runs on the deterministic sample (`__row_id % stride == 1`).
    2. Candidate 'FAKE_ID' is 100% unique inside the sample, but has a duplicate at row #3 (outside the sample!).
    3. Mandatory exact full-data verification catches the out-of-sample duplicate on 'FAKE_ID' and selects 'TRUE_ID'!
    """
    con = duckdb.connect(":memory:")
    n = 300
    # Configure threshold=100, sample_size=30 -> stride = 300 // 30 = 10 (samples rows 1, 11, 21, ..., 291)
    cfg = Config(pk_large_table_threshold=100, pk_sample_size=30)

    con.execute("CREATE TABLE src_norm (__row_id BIGINT, FAKE_ID VARCHAR, TRUE_ID VARCHAR, PAYLOAD VARCHAR)")
    con.execute("CREATE TABLE tgt_norm (__row_id BIGINT, FAKE_ID VARCHAR, TRUE_ID VARCHAR, PAYLOAD VARCHAR)")

    src_rows = []
    tgt_rows = []
    for i in range(1, n + 1):
        # Row 3 is NOT in sample (3 % 10 != 1); inject duplicate FAKE_ID='F_0001' at row 3!
        fake_id = "F_0001" if i == 3 else f"F_{i:04d}"
        true_id = f"T_{i:04d}"
        src_rows.append((i, fake_id, true_id, "val"))
        tgt_rows.append((i, fake_id, true_id, "val"))

    con.executemany("INSERT INTO src_norm VALUES (?, ?, ?, ?)", src_rows)
    con.executemany("INSERT INTO tgt_norm VALUES (?, ?, ?, ?)", tgt_rows)

    keys, _, candidates = discover_primary_keys(
        con, "src_norm", "tgt_norm", ["FAKE_ID", "TRUE_ID", "PAYLOAD"], n, n, cfg
    )
    assert keys == ["TRUE_ID"]
    fake_cand = next(c for c in candidates if c.columns == ["FAKE_ID"])
    assert fake_cand.sampled_ranking_used is True
    assert fake_cand.verified_full_data is True
    assert fake_cand.is_unique is False
    assert fake_cand.duplicates_src == 1

    # Also verify unreliable key triggers KeyReviewRequiredError rather than selecting all columns
    con.execute("CREATE TABLE weak_s (__row_id BIGINT, C1 VARCHAR, C2 VARCHAR)")
    con.execute("CREATE TABLE weak_t (__row_id BIGINT, C1 VARCHAR, C2 VARCHAR)")
    con.executemany("INSERT INTO weak_s VALUES (?, 'SAME', 'X')", [(i,) for i in range(1, 20)])
    con.executemany("INSERT INTO weak_t VALUES (?, 'OTHER', 'Y')", [(i,) for i in range(1, 20)])
    with pytest.raises(KeyReviewRequiredError):
        discover_primary_keys(con, "weak_s", "weak_t", ["C1", "C2"], 19, 19, Config())
    con.close()


def test_persistent_diff_store_pagination_and_filters(tmp_path: Path) -> None:
    rows_s = [[f"K{i:03d}", f"{i * 10}", "SAME" if i % 2 == 0 else f"SRC_{i}"] for i in range(1, 26)]
    rows_t = [[f"K{i:03d}", f"{i * 10 + (1 if i <= 10 else 0)}", "SAME" if i % 2 == 0 else f"TGT_{i}"] for i in range(1, 24)]
    rows_t.append(["K999", "0", "NEW"])

    src = _write_csv(tmp_path / "s.csv", ["ID", "AMT", "NOTE"], rows_s)
    tgt = _write_csv(tmp_path / "t.csv", ["ID", "AMT", "NOTE"], rows_t)

    res = execute_single_pair(
        Config(path_a=src, path_b=tgt, output_dir=str(tmp_path / "out"), key_columns=["ID"]),
        quiet_console=True,
    )
    assert os.path.isfile(res.diff_db_path)

    # Cursor pagination across all discrepancies
    seen_ids = []
    cursor = 0
    while True:
        page = query_pair_diffs(res.diff_db_path, cursor=cursor, limit=7)
        seen_ids.extend(r["diff_id"] for r in page["rows"])
        if page["next_cursor"] is None:
            break
        cursor = page["next_cursor"]
    assert len(seen_ids) == res.total_discrepancies
    assert seen_ids == sorted(set(seen_ids))

    # Filter by status + column + failing_columns_only
    amt_only = query_pair_diffs(
        res.diff_db_path, status="VALUE_MISMATCH", column="AMT", failing_columns_only=True, limit=50
    )
    assert amt_only["total"] == 10
    for r in amt_only["rows"]:
        assert "AMT" in r["diff_cols"]
        assert list(r["values"].keys()) == ["AMT"]

    # Primary-key search
    pk_hit = query_pair_diffs(res.diff_db_path, pk_search="K999")
    assert pk_hit["total"] == 1
    assert pk_hit["rows"][0]["status"] == "ONLY_IN_TGT"

    # Reject unknown SQL column filter safely
    with pytest.raises(ConfigurationError):
        query_pair_diffs(res.diff_db_path, column="DROP TABLE discrepancies; --")
