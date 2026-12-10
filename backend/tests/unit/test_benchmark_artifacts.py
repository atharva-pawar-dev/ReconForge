from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks import chaos_benchmark


def test_artifact_tags_reject_path_separators() -> None:
    assert (
        chaos_benchmark._validate_artifact_tag("release-closure-20261211")
        == "release-closure-20261211"
    )
    with pytest.raises(ValueError, match="Artifact tag"):
        chaos_benchmark._validate_artifact_tag("../outside")


def test_benchmark_refuses_to_overwrite_existing_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results_dir = tmp_path / "benchmarks" / "results"
    results_dir.mkdir(parents=True)
    existing_report = results_dir / "benchmark_250000_seed42_reserved.json"
    existing_report.write_text("preserve existing report", encoding="utf-8")
    monkeypatch.setattr(chaos_benchmark, "ROOT", tmp_path)

    with pytest.raises(FileExistsError, match="choose a new --tag"):
        chaos_benchmark.run_benchmark(
            rows=250_000,
            seed=42,
            memory_limit="2GB",
            threads=0,
            keep_files=False,
            artifact_tag="reserved",
        )

    assert existing_report.read_text(encoding="utf-8") == "preserve existing report"
