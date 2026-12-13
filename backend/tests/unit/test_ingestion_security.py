"""Adversarial ingestion security tests: size caps, XLSX ZIP bombs, magic headers, column limits, input immutability."""
from __future__ import annotations

import gzip
import hashlib
import zipfile
from pathlib import Path

import pytest

from backend.recon_engine import Config, ConfigurationError, inspect_file_or_shards, run


def test_oversized_input_and_excessive_columns_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "src.csv"
    tgt = tmp_path / "tgt.csv"
    src.write_text("ID,A,B\n1,10,20\n" + ("2,10,20\n" * 200), encoding="utf-8")
    tgt.write_text("ID,A,B\n1,10,20\n", encoding="utf-8")

    # 1. File size limit cap
    monkeypatch.setenv("RECONFORGE_MAX_INPUT_BYTES", "1200")
    with pytest.raises(ConfigurationError, match="exceeds maximum allowed limit"):
        inspect_file_or_shards(str(src))
    monkeypatch.delenv("RECONFORGE_MAX_INPUT_BYTES", raising=False)

    # 2. Excessive column count cap
    wide_src = tmp_path / "wide.csv"
    headers = ",".join(f"COL_{i}" for i in range(30))
    vals = ",".join("1" for _ in range(30))
    wide_src.write_text(f"{headers}\n{vals}\n", encoding="utf-8")
    monkeypatch.setenv("RECONFORGE_MAX_COLUMNS", "15")
    with pytest.raises(ConfigurationError, match="column count"):
        inspect_file_or_shards(str(wide_src))


def test_xlsx_zip_bomb_zip_slip_and_bad_magic_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. XLSX ZIP-bomb (2 MB compressible zeros compressed into a tiny .xlsx zip)
    bomb_xlsx = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(bomb_xlsx, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (2 * 1024 * 1024))
    with pytest.raises(ConfigurationError, match="ZIP compression ratio|ZIP/XML bomb|exceeds limit"):
        inspect_file_or_shards(str(bomb_xlsx))

    # 2. XLSX ZIP-slip traversal entry
    slip_xlsx = tmp_path / "slip.xlsx"
    with zipfile.ZipFile(slip_xlsx, "w") as zf:
        zf.writestr("../../outside.xml", b"<x/>")
    with pytest.raises(ConfigurationError, match="Unsafe archive path"):
        inspect_file_or_shards(str(slip_xlsx))

    # 3. Spoofed Parquet & Gzip headers
    bad_pq = tmp_path / "fake.parquet"
    bad_pq.write_text("NOT_A_PARQUET_FILE", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Invalid Parquet magic header"):
        inspect_file_or_shards(str(bad_pq))

    bad_gz = tmp_path / "fake.csv.gz"
    bad_gz.write_text("NOT_GZIP", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="Invalid gzip header"):
        inspect_file_or_shards(str(bad_gz))

    # 4. Decompressed gzip stream exceeding RECONFORGE_MAX_DECOMPRESSED_BYTES
    big_gz = tmp_path / "big.csv.gz"
    with gzip.open(big_gz, "wb") as gf:
        gf.write(b"ID,VAL\n" + (b"1,AAAAAAAAAA\n" * 5000))
    monkeypatch.setenv("RECONFORGE_MAX_DECOMPRESSED_BYTES", "2048")
    with pytest.raises(ConfigurationError, match="Decompressed stream"):
        inspect_file_or_shards(str(big_gz))


def test_source_inputs_never_modified_on_malformed_or_failed_run(tmp_path: Path) -> None:
    src = tmp_path / "src_malformed.csv"
    tgt = tmp_path / "tgt_clean.csv"
    # Intentionally contains short row + unquoted extra delimiter + formula cell
    src.write_text('ID,NAME,AMT\n1,Alice,10.00\n2,Bob,Jr,20.00\n3,=cmd|evil,30.00\n', encoding="utf-8")
    tgt.write_text('ID,NAME,AMT\n1,Alice,10.00\n2,"Bob,Jr",20.00\n3,=cmd|evil,30.00\n', encoding="utf-8")

    src_sha_before = hashlib.sha256(src.read_bytes()).hexdigest()
    tgt_sha_before = hashlib.sha256(tgt.read_bytes()).hexdigest()

    cfg = Config(
        path_a=str(src),
        path_b=str(tgt),
        output_dir=str(tmp_path / "out"),
        key_columns=["ID"],
        short_row_policy="error",
    )
    # strict policy causes exit code 1/2 without modifying input files
    run(cfg)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == src_sha_before
    assert hashlib.sha256(tgt.read_bytes()).hexdigest() == tgt_sha_before
