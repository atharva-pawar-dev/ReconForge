from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import build_tutorial_video as btv
from scripts import elevenlabs_narrator as el


def test_validate_audio_only_blocks_without_elevenlabs_or_wavs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Confirm missing ElevenLabs credentials / audio tracks block cleanly with zero local TTS fallback."""
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    ffmpeg = btv.resolve_ffmpeg()
    ok, recs, errors = btv.validate_audio_inputs(ffmpeg, tmp_path)
    assert ok is False
    assert recs == []
    assert len(errors) == 18
    assert "01-introduction.wav" in errors[0]

    env = dict(**{k: v for k, v in __import__("os").environ.items() if k != "ELEVENLABS_API_KEY"})
    res = subprocess.run(
        [
            sys.executable,
            str(btv.REPO_ROOT / "scripts" / "build_tutorial_video.py"),
            "--validate-audio-only",
            "--narration-dir",
            str(tmp_path),
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 2
    assert "BLOCKED" in res.stderr


def test_elevenlabs_pronunciation_normalization_and_timestamp_alignment() -> None:
    """Verify technical terms normalize for speech while aligning exact ElevenLabs character timings back cleanly."""
    cues = [
        "ReconForge uses DuckDB and SQLite for CSV, PSV, and Parquet files.",
        "Check ORDER_ID, LINE_NUM and TAX_AMOUNT in the .xlsx workbook.",
    ]
    speech, ranges = el.prepare_tts_speech_and_ranges(cues)
    assert "Duck D B" in speech
    assert "S Q Lite" in speech
    assert "C S V" in speech
    assert "P S V" in speech
    assert "Order ID" in speech
    assert "Line Num" in speech
    assert "Excel workbook" in speech

    n = len(speech)
    starts = [round(i * 0.05, 3) for i in range(n)]
    ends = [round((i + 1) * 0.05, 3) for i in range(n)]
    aligned = el.align_cues_from_timestamps(
        cues=cues,
        ranges=ranges,
        alignment={"character_start_times_seconds": starts, "character_end_times_seconds": ends},
        fallback_duration_sec=10.0,
    )
    assert len(aligned) == 2
    assert aligned[0]["text"] == cues[0]
    assert aligned[1]["text"] == cues[1]
    assert aligned[1]["start"] > aligned[0]["end"]


def test_elevenlabs_voice_discovery_excludes_legacy_and_caches_chapters(tmp_path: Path) -> None:
    """Verify legacy Default voices are excluded, Infinity American male architect voice wins,
    and per-chapter SHA-256 caching prevents duplicate API calls."""
    ffmpeg = btv.resolve_ffmpeg()

    # Build a small valid audio sample bytes payload cleanly encoded via FFmpeg
    sample_mp3 = tmp_path / "sample.mp3"
    subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220:duration=4.2,volume=0.25",
            "-ar",
            "44100",
            "-c:a",
            "libmp3lame",
            str(sample_mp3),
        ],
        capture_output=True,
    )
    if not sample_mp3.is_file() or sample_mp3.stat().st_size < 100:
        # Fallback to uncompressed wav bytes with mp3/pcm stubbed when libmp3lame absent in ffmpeg build
        sample_pcm = tmp_path / "sample.pcm"
        subprocess.run(
            [
                str(ffmpeg),
                "-y",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=220:duration=4.2,volume=0.25",
                "-ar",
                "44100",
                "-ac",
                "1",
                "-f",
                "s16le",
                str(sample_pcm),
            ],
            check=True,
            capture_output=True,
        )
        sample_b64 = base64.b64encode(sample_pcm.read_bytes()).decode("ascii")
        tier = "pro"
    else:
        sample_b64 = base64.b64encode(sample_mp3.read_bytes()).decode("ascii")
        tier = "starter"

    calls: list[str] = []

    class MockClient(el.ElevenLabsClient):
        def __init__(self) -> None:
            super().__init__("mock-key-never-printed")

        def _request_json(self, method: str, path: str, payload=None, max_retries: int = 3):
            calls.append(f"{method} {path}")
            if path == "/v1/user/subscription":
                return {"tier": tier, "character_count": 100, "character_limit": 50000}
            if path == "/v1/models":
                return [
                    {"model_id": "eleven_multilingual_v2", "name": "Multilingual v2", "can_do_text_to_speech": True}
                ]
            if path.startswith("/v2/voices"):
                return {
                    "voices": [
                        {
                            "voice_id": "CwhRBWXzGAHq8TQ4Fs17",  # Legacy Roger -> MUST be excluded!
                            "name": "Roger (Legacy Default)",
                            "category": "premade",
                            "labels": {"gender": "male", "accent": "american", "age": "middle_aged", "use_case": "narration"},
                        },
                        {
                            "voice_id": "gOupLcAkjEnguROwi4oS",
                            "name": "Darian - Warm Grounded Storyteller",
                            "category": "professional",
                            "description": "Infinity warm medium-low clear American male technology narrator",
                            "labels": {"gender": "male", "accent": "american", "age": "middle_aged", "use_case": "narration"},
                        },
                    ]
                }
            if path.startswith("/v1/shared-voices"):
                return {"voices": []}
            if "/with-timestamps" in path:
                t = payload["text"]
                return {
                    "audio_base64": sample_b64,
                    "alignment": {
                        "character_start_times_seconds": [i * 0.02 for i in range(len(t))],
                        "character_end_times_seconds": [(i + 1) * 0.02 for i in range(len(t))],
                    },
                }
            raise AssertionError(f"Unexpected path: {path}")

    mock = MockClient()
    chapters_subset = btv.CHAPTER_SPECS[:2]
    narration_dir = tmp_path / "narration"

    profile = el.generate_all_chapters_with_cache(mock, ffmpeg, chapters_subset, narration_dir)
    assert profile["voice"]["voice_id"] == "gOupLcAkjEnguROwi4oS"  # Never legacy Roger!
    assert profile["model"]["model_id"] == "eleven_multilingual_v2"
    assert (narration_dir / "01-introduction.wav").is_file()
    assert (narration_dir / "02-overview.wav").is_file()

    # Second run on unchanged scripts MUST hit cache with 0 TTS API calls
    tts_calls_before = sum(1 for c in calls if "/with-timestamps" in c)
    profile_2 = el.generate_all_chapters_with_cache(mock, ffmpeg, chapters_subset, narration_dir)
    tts_calls_after = sum(1 for c in calls if "/with-timestamps" in c)
    assert tts_calls_before == 2
    assert tts_calls_after == 2
    assert profile_2["characters_spent_this_run"] == 0


def test_ffmpeg_1x_30fps_assembly_and_ffprobe_verification(tmp_path: Path) -> None:
    """Verify full 18-chapter FFmpeg 30fps + 48kHz AAC assembly and VTT alignment into isolated temp dir."""
    ffmpeg = btv.resolve_ffmpeg()

    # Create valid 48kHz test WAVs across all 18 chapters strictly inside tmp_path
    src_wav = tmp_path / "tone_src.wav"
    subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=240:duration=4.2,volume=0.25",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s24le",
            str(src_wav),
        ],
        check=True,
        capture_output=True,
    )
    narration_dir = tmp_path / "narration"
    narration_dir.mkdir(parents=True, exist_ok=True)
    for spec in btv.CHAPTER_SPECS:
        (narration_dir / spec["filename"]).write_bytes(src_wav.read_bytes())

    ok, recs, errors = btv.validate_audio_inputs(ffmpeg, narration_dir, min_duration_sec=3.0)
    assert ok is True, f"Unexpected errors: {errors}"
    assert len(recs) == 18

    clip_mp4 = tmp_path / "clip.mp4"
    subprocess.run(
        [
            str(ffmpeg),
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x14532d:s=1280x720:r=30:d=4",
            "-c:v",
            "h264_mf",
            "-pix_fmt",
            "yuv420p",
            str(clip_mp4),
        ],
        check=True,
        capture_output=True,
    )
    clips_map = {spec["id"]: str(clip_mp4) for spec in btv.CHAPTER_SPECS}
    out_dir = tmp_path / "out_tutorials"
    chapters_json = btv.assemble_chapter_segments_with_ffmpeg(
        ffmpeg,
        tmp_path / "work",
        recs,
        clips_map,
        out_dir,
        width=1280,
        height=720,
        narrator_label="ElevenLabs — Darian (Mock)",
    )

    out_mp4 = out_dir / "reconforge-getting-started.mp4"
    probe = btv.probe_media_info(ffmpeg, out_mp4)
    assert probe["fps"] >= 29.5
    assert probe["sample_rate"] == 48000
    assert probe["width"] == 1280
    assert probe["height"] == 720
    assert len(chapters_json["chapters"]) == 18
    assert (out_dir / "reconforge-getting-started.vtt").read_text(encoding="utf-8").startswith("WEBVTT")

    ts_out = tmp_path / "tutorialData.ts"
    btv.sync_fallback_chapters_ts(chapters_json, ts_out)
    ts_txt = ts_out.read_text(encoding="utf-8")
    assert "export const FALLBACK_CHAPTERS: TutorialChapter[]" in ts_txt
    assert '"best-practices-and-conclusion"' in ts_txt


def test_masked_runner_never_leaks_key_and_clears_env(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Ensure run_tutorial_with_elevenlabs passes API key only in child env dictionary and clears it afterward."""
    from scripts import run_tutorial_with_elevenlabs as runner

    fake_secret = "sk-test-never-print-this-secret"
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(runner, "load_api_credentials", lambda _root: {"api_key": None, "voice_id": None, "model_id": None})
    monkeypatch.setattr(runner.sys.stdin, "isatty", lambda: True)

    seen_envs: list[dict[str, str]] = []

    def fake_child(cmd: list[str], cwd: Path, child_env: dict[str, str]) -> int:
        assert fake_secret not in " ".join(cmd)
        assert child_env.get("ELEVENLABS_API_KEY") == fake_secret
        seen_envs.append(child_env)
        return 0

    monkeypatch.setattr(runner, "run_child_checked", fake_child)
    rc = runner.main(["--check-only"], prompt_fn=lambda _prompt: fake_secret)
    captured = capsys.readouterr()

    assert rc == 0
    assert fake_secret not in captured.out
    assert fake_secret not in captured.err
    assert len(seen_envs) == 1
    assert "ELEVENLABS_API_KEY" not in seen_envs[0]
    assert "ELEVENLABS_API_KEY" not in __import__("os").environ
