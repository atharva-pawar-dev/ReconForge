"""Build ReconForge's ElevenLabs-narrated, 1x real-time 30fps tutorial video, WebVTT captions, and chapters.json.

STRICT REALISTIC NARRATOR POLICY:
  - Windows SAPI / WinRT (`Microsoft Mark`), local TTS, synthetic chord beds, and
    artificially time-stretched speech are strictly disallowed and absent.
  - Primary narrator pipeline uses ElevenLabs API (`/v1/voices`, `/v2/voices`, `/v1/shared-voices`,
    `/v1/models`, `/v1/user/subscription`, `/v1/text-to-speech/{voice_id}/with-timestamps`)
    via `scripts/elevenlabs_narrator.py`, or pre-generated WAV tracks already present in
    `assets/tutorial/narration/`.

Supports:
  --elevenlabs             Discover/use ElevenLabs narrator & generate cached 48 kHz chapter WAVs.
  --check-elevenlabs       Inspect ElevenLabs account subscription/quota/selected voice & estimate cost.
  --validate-audio-only    Validate presence and acoustic quality of all 18 WAVs without rendering.
  --narration-dir DIR      Override directory containing the 18 chapter WAV files.
  --resolution 720p|1080p  Video resolution target (default 720p = 1280x720, optional 1080p = 1920x1080).
  --output-dir DIR         Override final output directory (default: frontend/public/tutorials).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.elevenlabs_narrator import (  # noqa: E402
    DEFAULT_VOICE_SETTINGS,
    ElevenLabsClient,
    align_cues_from_timestamps,
    generate_all_chapters_with_cache,
    load_api_credentials,
    prepare_tts_speech_and_ranges,
)

FRONTEND_DIR = REPO_ROOT / "frontend"
DEFAULT_TUTORIALS_DIR = FRONTEND_DIR / "public" / "tutorials"
DEFAULT_NARRATION_DIR = REPO_ROOT / "assets" / "tutorial" / "narration"
NODE_BIN_DIR = REPO_ROOT / ".release-tools" / "node-v24.24.0-win-x64"
_LOCAL_APP_DATA = Path(os.environ.get("LOCALAPPDATA") or ".")
DEFAULT_FFMPEG = _LOCAL_APP_DATA / "CapCut" / "Apps" / "4.0.0.1539" / "ffmpeg.exe"
ALT_PLAYWRIGHT_FFMPEG = _LOCAL_APP_DATA / "ms-playwright" / "ffmpeg-1013" / "ffmpeg-win64.exe"

FPS = 30
FRAME_SEC = 1.0 / FPS
AUDIO_SAMPLE_RATE = 48000
PORT = 8017

# Authoritative 18-chapter structure matching exact Section 3 filenames & Help/E2E chapter links
CHAPTER_SPECS: list[dict[str, Any]] = [
    {
        "index": 1,
        "id": "introduction",
        "filename": "01-introduction.wav",
        "title": "Introduction & Why Reconciliation Matters",
        "summary": "Why row counts aren't enough during migrations and how local DuckDB and SQLite verification works.",
        "cues": [
            "Welcome to ReconForge. Over the next several minutes, we will walk through the application together from your very first validation all the way to reviewing discrepancies and exporting reports.",
            "Whenever engineering teams migrate data between relational databases or cloud platforms like BigQuery, simple row counts aren't enough. Two files can have identical row counts and still hide rounding drift, missing records, or swapped values underneath.",
            "ReconForge catches those exact cell-level differences directly on your workstation. Nothing leaves your machine — everything runs locally with DuckDB and SQLite.",
            "Let's dismiss this welcome dialog and explore the main workspace.",
        ],
    },
    {
        "index": 2,
        "id": "overview",
        "filename": "02-overview.wav",
        "title": "Overview Dashboard, Activity & Appearance",
        "summary": "Overview KPI cards, organized four-group sidebar navigation, and Light, Dark, and System themes.",
        "cues": [
            "Here is the main Overview dashboard. Across the top, these cards summarize actual validation activity stored in your local SQLite database — total runs, succeeded jobs, failed validations, and anything currently active.",
            "Down the left sidebar, navigation is organized into four clear sections: Workspace, Configuration, Analytics, and System.",
            "You can also switch seamlessly between Light mode, Dark mode, or your Windows System theme without interrupting your session.",
            "Next, let's clarify Source and Target data before starting a new validation.",
        ],
    },
    {
        "index": 3,
        "id": "getting-started",
        "filename": "03-getting-started.wav",
        "title": "Getting Started & Source vs Target",
        "summary": "Understanding baseline Source vs migrated Target data and deterministic key alignment.",
        "cues": [
            "In any reconciliation check, you are comparing two sides. Your Source file is the trusted baseline — typically an extract from your legacy database. Your Target file is the newly migrated or transformed dataset you want to certify.",
            "Instead of comparing line one to line one sequentially, ReconForge aligns every record deterministically by its primary key. That way, reordered rows from cloud warehouses never create false alarms.",
            "The engine also normalizes dates, booleans, whitespace, and exact decimals automatically. With that clear, let's open New Validation and walk through the five-step flow.",
        ],
    },
    {
        "index": 4,
        "id": "validation-modes",
        "filename": "04-validation-modes.wav",
        "title": "All Four Validation Modes & 5-Step Flow",
        "summary": "Exploring Single File Pair, Bulk Folder Batch, Manifest File, and Multi-Shard Merge in Step 1.",
        "cues": [
            "Across the top of New Validation, ReconForge guides you cleanly through five steps: choose type, select inputs, inspect and pair, configure rules, and review and start.",
            "Step one lets you pick the validation mode matching your files. Single File Pair compares one Source extract against one Target file. Bulk Folder Batch compares two entire directories of matching tables in one pass.",
            "Manifest File executes a repeatable YAML or JSON feed schedule, while Multi-Shard Merge combines partitioned file chunks cleanly before reconciliation begins.",
            "For our initial run, let's keep Single File Pair selected and proceed to step two.",
        ],
    },
    {
        "index": 5,
        "id": "select-inputs",
        "filename": "05-input-selection.wav",
        "title": "Selecting Inputs & Inspecting Schemas",
        "summary": "Step 2 native Windows Explorer file selection, read-only formats, and Step 3 schema profiling.",
        "cues": [
            "In step two, let's give our validation a descriptive name so we can spot it easily in history later.",
            "To choose files from anywhere on disk, click the native Windows Browse buttons. Selecting a file or directory through Explorer grants scoped access automatically without editing environment variables, and ReconForge reads every CSV, PSV, Excel, Parquet, or JSONL extract strictly read-only.",
            "Once both inputs are in place, clicking Inspect Inputs profiles encoding, delimiter, exact row counts, and any Source-only or Target-only columns right here in step three.",
            "Next, let's see how ReconForge handles folders of files that don't share identical names.",
        ],
    },
    {
        "index": 6,
        "id": "bulk-pairing",
        "filename": "06-file-pairing.wav",
        "title": "Automatic & Manual File Pairing and Normalization",
        "summary": "Bulk Folder Batch stripping boundary prefixes, UUIDs, environment aliases, and 1-to-1 manual mapping.",
        "cues": [
            "Real enterprise extracts rarely have clean, identical names. Source exports might begin with AWS or system prefixes like CMP_, followed by UUID strings and timestamps, while Target extracts carry custom archive prefixes.",
            "Inside Bulk Folder Batch, enter custom prefixes or environment aliases such as McLiveboard_archives, aws, and gcp so ReconForge strips noise cleanly at token boundaries while preserving table names.",
            "High-confidence UUID matches pair automatically, probable pairs appear for quick confirmation, and any uniquely named file can be mapped one-to-one using its Target dropdown.",
            "That ensures every file in your directory batch runs cleanly together.",
        ],
    },
    {
        "index": 7,
        "id": "primary-keys",
        "filename": "07-primary-keys.wav",
        "title": "Primary Keys, Duplicate Detection & Composite Keys",
        "summary": "Full-data Primary Key discovery, duplicate warnings, and multi-column Composite Key configuration.",
        "cues": [
            "Selecting the right primary key is critical to an accurate comparison. Right under schema profiling, ReconForge analyzes uniqueness across your data and recommends candidate keys.",
            "Take an order line-item file as a practical example: because multiple lines share one order header, ORDER_ID repeats across rows. If we check ORDER_ID by itself, ReconForge properly raises duplicate-key warnings instead of making silent assumptions.",
            "In situations like this, configure a Composite Key in step four by entering multiple comma-separated column names — such as ORDER_ID, LINE_NUM.",
            "You can also review the Duplicate Handling setting explicitly so duplicate keys flag clearly rather than being silently ignored.",
        ],
    },
    {
        "index": 8,
        "id": "validation-rules",
        "filename": "08-validation-rules.wav",
        "title": "Validation Rules, Precision & Tolerances",
        "summary": "Step 4 and Validation Rules Studio: fixed-point decimal tolerances and expandable Advanced Rules.",
        "cues": [
            "Both step four and the Validation Rules page let you refine how records are compared.",
            "Core choices — primary keys, duplicate policy, and numeric tolerances — stay prominently at the top. Because ReconForge uses high-precision decimals instead of imprecise floating-point math, an absolute tolerance like zero point zero one cleanly accommodates legitimate rounding.",
            "When you need column remapping for renamed fields, whitespace trimming, case-insensitive text comparisons, or PII column redaction, expand Advanced Rules right below.",
        ],
    },
    {
        "index": 9,
        "id": "review-and-execute",
        "filename": "09-review-and-execute.wav",
        "title": "Step 5 Review, Fresh Isolation & Launch",
        "summary": "Reviewing configuration preflight summary, DuckDB scratch isolation, and dedicated `/validation-runs/<id>` tabs.",
        "cues": [
            "Step five presents a clear pre-flight review before execution — confirming your mode, Source and Target inputs, primary keys, and rules.",
            "Every time you click Start Validation, ReconForge creates a unique run ID, isolated DuckDB working directories, and independent SQLite metadata so prior runs never contaminate fresh results.",
            "Your execution launches straight into its own dedicated browser tab routed to that run's exact URL, allowing concurrent validations without confusion.",
        ],
    },
    {
        "index": 10,
        "id": "run-workspace",
        "filename": "10-run-workspace.wav",
        "title": "Dedicated Run Workspace, Summary & Input Ledger",
        "summary": "Understanding Run Summary KPIs, persisted Input Summary file records, and four investigation tabs.",
        "cues": [
            "Inside the dedicated run browser tab, the Run Summary banner surfaces verified metrics persisted on disk: lifecycle status, execution time, pair tally, overall match rate, and discrepancy total.",
            "Directly beneath it, the Input Summary ledger preserves the exact Source and Target file paths, formats, and sizes audited by this execution.",
            "Below the summary sits your complete four-tab investigation workspace: Excel Preview, Drift Diagnostics, Control Totals, and Schema and Exports.",
        ],
    },
    {
        "index": 11,
        "id": "excel-preview",
        "filename": "11-excel-preview.wav",
        "title": "Pair-Specific Excel Preview & Layout Views",
        "summary": "Comparing Source vs Target cells in Horizontal and Vertical layouts, filtering failures, and inspecting Generated Workbooks.",
        "cues": [
            "Excel Preview displays row-level comparison results strictly scoped to the selected file pair. In batch runs, switching pairs updates this preview immediately with zero stale carryover.",
            "Horizontal layout places Source columns side by side with Target columns aligned by primary key, highlighting every mismatched tax rate or missing orphan record clearly.",
            "When examining wide tables, switch to Vertical layout to stack the Source record right above its Target counterpart. Use Failures Only or search a specific key to focus fast.",
            "Switch to Generated Workbook anytime to inspect formatted sheets like Summary and Diffs, or click Download to save the `.xlsx` file.",
        ],
    },
    {
        "index": 12,
        "id": "drift-diagnostics",
        "filename": "12-drift-diagnostics.wav",
        "title": "Investigating Root Causes with Drift Diagnostics",
        "summary": "Detecting systematic calculation multipliers vs isolated discrepancies in Drift Diagnostics.",
        "cues": [
            "Once you notice failing values, open the Drift Diagnostics tab to understand why differences occurred.",
            "Rather than leaving you to read hundreds of mismatched cells manually, ReconForge scans for systemic patterns — such as identifying that TAX_AMOUNT is consistently five percent higher across a group of records.",
            "And when only one to four rows fail, ReconForge explicitly states Insufficient Evidence rather than fabricating a statistical rule, prompting you to verify those few keys directly in Excel Preview.",
        ],
    },
    {
        "index": 13,
        "id": "control-totals",
        "filename": "13-control-totals.wav",
        "title": "Aggregate Control Totals & Balance Verification",
        "summary": "Checking row counts, nulls, distinct counts, min/max bounds, and total numeric sum variance.",
        "cues": [
            "Financial and QA sign-off usually requires column-wide balance totals alongside row-level results, which is what Control Totals provides.",
            "Across every column, check null counts, distinct keys, minimum and maximum bounds, and exact Source versus Target numeric sums.",
            "Notice how total variance across TAX_AMOUNT or ORDER_AMOUNT stands out immediately in the Difference column with your configured tolerance result right beside it.",
        ],
    },
    {
        "index": 14,
        "id": "schema-and-exports",
        "filename": "14-schema-and-exports.wav",
        "title": "Schema Governance & Export Deliverables",
        "summary": "Comparing Source-only and Target-only schema diffs alongside downloadable `.xlsx`, Parquet, HTML, and JSON reports.",
        "cues": [
            "Next to Control Totals, open Schema and Exports to review structural changes and download shareable reports.",
            "Source-only and Target-only column differences are listed side by side, ensuring no unmapped field slips into production unnoticed.",
            "Below schema details, export your formatted `.xlsx` workbook, complete Parquet or compressed CSV discrepancies, interactive HTML audit summary, or structured JSON report.",
        ],
    },
    {
        "index": 15,
        "id": "redo-validation",
        "filename": "15-redo-validation.wav",
        "title": "Re-Running Safely with Redo Validation & Lineage",
        "summary": "Preflight SHA-256 live input checks and immutable parent-to-child fresh reruns.",
        "cues": [
            "Once engineering fixes an extract issue, you want to validate again without overwriting your earlier proof.",
            "Click Redo Validation on any completed run. ReconForge inspects live files on disk using SHA-256 checksums and clearly reports whether inputs stayed identical or changed.",
            "Starting fresh creates an isolated rerun in a new browser tab linked cleanly via Parent Run lineage, keeping both original and remediated results intact.",
        ],
    },
    {
        "index": 16,
        "id": "refresh-cache",
        "filename": "16-refresh-cache.wav",
        "title": "Refresh Cache & Storage Separation",
        "summary": "Safely clearing UI caches and inactive scratch spills while protecting saved profiles and history.",
        "cues": [
            "Whenever directories change outside the browser, click Refresh Cache in the top utility bar to clear stale query state and fetch fresh backend data.",
            "Behind the scenes, Refresh Cache also prunes older orphaned temporary DuckDB spill folders from inactive runs cleanly.",
            "Critically, it never deletes your completed run history, generated reports, saved validation profiles, authorized locations, or appearance preferences.",
        ],
    },
    {
        "index": 17,
        "id": "history-and-reports",
        "filename": "17-history-and-reports.wav",
        "title": "Saved Profiles, History & Trends & Reports Hub",
        "summary": "Reusing validation templates in Saved Profiles, tracking convergence in History, and downloading consolidated exports.",
        "cues": [
            "To standardize ongoing testing, three workspace pages support repeatable governance across sprints.",
            "In Saved Profiles, store approved primary keys and tolerance thresholds as named templates so weekly runs launch with identical criteria.",
            "Use History and Trends to monitor long-term match-rate convergence and reopen any previous run in its dedicated tab, and visit Reports and Exports whenever you need centralized report downloads.",
        ],
    },
    {
        "index": 18,
        "id": "best-practices-and-conclusion",
        "filename": "18-best-practices-and-conclusion.wav",
        "title": "Best Practices, Security & Conclusion",
        "summary": "Help Troubleshooting search, Authorised Input Locations review, loopback safety, and closing guide.",
        "cues": [
            "As a regular habit, verify schemas before executing large files, confirm composite keys whenever duplicates appear, and preserve immutable baselines before using Redo Validation.",
            "Whenever you hit an unfamiliar message, check Troubleshooting inside Help and Learning, or visit Authorised Input Locations under Settings and Appearance to audit or revoke folder access grants.",
            "With loopback-only local architecture and transparent reconciliation diagnostics, you're ready to certify data migrations confidently with ReconForge. Thanks for watching.",
        ],
    },
]


def resolve_ffmpeg(explicit: str | None = None) -> Path:
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if env_val := os.environ.get("FFMPEG_PATH"):
        candidates.append(Path(env_val))
    candidates.extend([DEFAULT_FFMPEG, ALT_PLAYWRIGHT_FFMPEG])
    if which_ff := shutil.which("ffmpeg"):
        candidates.append(Path(which_ff))
    for cand in candidates:
        if cand.is_file():
            return cand
    raise FileNotFoundError("FFmpeg executable not found. Set FFMPEG_PATH or pass --ffmpeg.")


def resolve_ffprobe(ffmpeg_path: Path) -> Path:
    probe_name = "ffprobe.exe" if ffmpeg_path.suffix.lower() == ".exe" else "ffprobe"
    sibling = ffmpeg_path.with_name(probe_name)
    if sibling.is_file():
        return sibling
    if which_fp := shutil.which("ffprobe"):
        return Path(which_fp)
    return ffmpeg_path


def select_h264_video_codec_args(ffmpeg_path: Path) -> list[str]:
    """Select an available H.264 video encoder supported by the host FFmpeg binary (libx264, h264_mf, or libopenh264)."""
    override = os.environ.get("FFMPEG_VCODEC", "").strip().lower()
    res = subprocess.run(
        [str(ffmpeg_path), "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
    )
    encoders_txt = f"{res.stdout}\n{res.stderr}".lower()

    if override == "h264_mf" or (not override and "libx264" not in encoders_txt and "h264_mf" in encoders_txt):
        return [
            "-c:v",
            "h264_mf",
            "-rate_control",
            "quality",
            "-quality",
            "78",
            "-scenario",
            "archive",
            "-pix_fmt",
            "yuv420p",
        ]
    if "libx264" in encoders_txt:
        return [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
        ]
    if "libopenh264" in encoders_txt:
        return [
            "-c:v",
            "libopenh264",
            "-pix_fmt",
            "yuv420p",
        ]
    raise RuntimeError(f"No supported H.264 encoder (libx264, h264_mf, libopenh264) found in {ffmpeg_path}.")


def format_vtt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hh, rem = divmod(ms_total, 3_600_000)
    mm, rem = divmod(rem, 60_000)
    ss = rem // 1000
    ms = rem % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d}.{ms:03d}"


def format_mm_ss(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def probe_media_info(ffmpeg_path: Path, media_path: Path) -> dict[str, Any]:
    """Inspect duration, sample rate, channels, video dimensions/fps via FFprobe or FFmpeg."""
    ffprobe_path = resolve_ffprobe(ffmpeg_path)
    if ffprobe_path.name.lower().startswith("ffprobe"):
        res = subprocess.run(
            [
                str(ffprobe_path),
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(media_path),
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            fmt = data.get("format", {})
            streams = data.get("streams", [])
            audio_st = next((s for s in streams if s.get("codec_type") == "audio"), None)
            video_st = next((s for s in streams if s.get("codec_type") == "video"), None)
            fps_val = 0.0
            if video_st and video_st.get("r_frame_rate") and "/" in video_st["r_frame_rate"]:
                num, den = video_st["r_frame_rate"].split("/", 1)
                if float(den) > 0:
                    fps_val = float(num) / float(den)
            return {
                "duration": float(fmt.get("duration") or (audio_st or video_st or {}).get("duration") or 0.0),
                "sample_rate": int(audio_st["sample_rate"]) if audio_st and audio_st.get("sample_rate") else 0,
                "channels": int(audio_st["channels"]) if audio_st and audio_st.get("channels") else 0,
                "audio_codec": audio_st.get("codec_name") if audio_st else None,
                "width": int(video_st["width"]) if video_st and video_st.get("width") else 0,
                "height": int(video_st["height"]) if video_st and video_st.get("height") else 0,
                "video_codec": video_st.get("codec_name") if video_st else None,
                "fps": round(fps_val, 3),
            }

    res = subprocess.run(
        [str(ffmpeg_path), "-hide_banner", "-i", str(media_path)],
        capture_output=True,
        text=True,
    )
    txt = res.stderr
    dur = 0.0
    if m := re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt):
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    sr, ch, acodec = 0, 0, None
    if ma := re.search(r"Audio:\s*([a-zA-Z0-9_]+).*?,\s*(\d+)\s*Hz,\s*(mono|stereo|\d+\s*channels)", txt):
        acodec = ma.group(1)
        sr = int(ma.group(2))
        ch = 1 if "mono" in ma.group(3) else 2
    w, h, fps_val, vcodec = 0, 0, 0.0, None
    if mv := re.search(r"Video:\s*([a-zA-Z0-9_]+).*?,\s*(\d{3,4})x(\d{3,4}).*?(\d+(?:\.\d+)?)\s*fps", txt):
        vcodec, w, h, fps_val = mv.group(1), int(mv.group(2)), int(mv.group(3)), float(mv.group(4))
    return {
        "duration": dur,
        "sample_rate": sr,
        "channels": ch,
        "audio_codec": acodec,
        "width": w,
        "height": h,
        "video_codec": vcodec,
        "fps": fps_val,
    }


def analyze_audio_quality(ffmpeg_path: Path, wav_path: Path) -> dict[str, Any]:
    """Run volumedetect & silencedetect to check peak clipping and mean loudness."""
    info = probe_media_info(ffmpeg_path, wav_path)
    dur = float(info["duration"])

    res_vol = subprocess.run(
        [str(ffmpeg_path), "-hide_banner", "-i", str(wav_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True,
        text=True,
    )
    mean_db = -99.0
    max_db = -99.0
    if m_mean := re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", res_vol.stderr):
        mean_db = float(m_mean.group(1))
    if m_max := re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", res_vol.stderr):
        max_db = float(m_max.group(1))

    res_sil = subprocess.run(
        [
            str(ffmpeg_path),
            "-hide_banner",
            "-i",
            str(wav_path),
            "-af",
            "silencedetect=noise=-38dB:d=0.35",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in res_sil.stderr.splitlines():
        if ms := re.search(r"silence_start:\s*(\d+(?:\.\d+)?)", line):
            cur_start = float(ms.group(1))
        elif me := re.search(r"silence_end:\s*(\d+(?:\.\d+)?)", line):
            silences.append((cur_start if cur_start is not None else 0.0, float(me.group(1))))
            cur_start = None
    if cur_start is not None and dur > cur_start:
        silences.append((cur_start, dur))

    silent_sec = sum(max(0.0, e - s) for s, e in silences)
    speech_sec = max(0.0, dur - silent_sec)

    speech_segments: list[tuple[float, float]] = []
    cursor = 0.0
    for s_start, s_end in silences:
        if s_start > cursor + 0.15:
            speech_segments.append((cursor, s_start))
        cursor = max(cursor, s_end)
    if dur > cursor + 0.15:
        speech_segments.append((cursor, dur))
    if not speech_segments and dur > 0:
        speech_segments = [(0.0, dur)]

    return {
        "duration": dur,
        "sample_rate": info["sample_rate"],
        "channels": info["channels"],
        "mean_volume_db": mean_db,
        "max_volume_db": max_db,
        "speech_seconds": round(speech_sec, 3),
        "speech_segments": speech_segments,
    }


def validate_audio_inputs(
    ffmpeg_path: Path,
    narration_dir: Path,
    min_duration_sec: float = 4.0,
) -> tuple[bool, list[dict[str, Any]], list[str]]:
    """Verify all 18 narration WAVs exist, pass loudness/clipping checks, and attach alignment if cached."""
    errors: list[str] = []
    records: list[dict[str, Any]] = []
    cache_file = narration_dir / ".cache_manifest.json"
    cache_data: dict[str, Any] = (
        json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    )

    for spec in CHAPTER_SPECS:
        wav_path = narration_dir / spec["filename"]
        if not wav_path.is_file():
            errors.append(f"MISSING chapter {spec['index']:02d} [{spec['id']}]: expected {wav_path}")
            continue
        if wav_path.stat().st_size < 4096:
            errors.append(f"INVALID chapter {spec['index']:02d} [{spec['id']}]: empty/corrupt WAV ({wav_path})")
            continue

        qa = analyze_audio_quality(ffmpeg_path, wav_path)
        if qa["duration"] < min_duration_sec:
            errors.append(
                f"TOO_SHORT chapter {spec['index']:02d} [{spec['id']}]: {qa['duration']:.2f}s < {min_duration_sec:.1f}s"
            )
            continue
        if qa["mean_volume_db"] < -45.0 or qa["speech_seconds"] < min_duration_sec * 0.45:
            errors.append(
                f"SILENT_OR_LOW_LEVEL chapter {spec['index']:02d} [{spec['id']}]: mean={qa['mean_volume_db']:.1f}dB"
            )
            continue

        cached_meta = cache_data.get(spec["id"]) or {}
        records.append(
            {
                **spec,
                "wav_path": wav_path,
                **qa,
                "alignment": cached_meta.get("alignment"),
            }
        )

    return len(errors) == 0, records, errors


def write_synthetic_demo_datasets(datasets_dir: Path) -> dict[str, Path]:
    """Create isolated deterministic demo CSV datasets for normal-1x tutorial capture."""
    single_dir = datasets_dir / "single"
    dup_dir = datasets_dir / "order_lines_duplicates"
    folder_src = datasets_dir / "bulk_source_aws"
    folder_tgt = datasets_dir / "bulk_target_gcp"
    for d in (single_dir, dup_dir, folder_src, folder_tgt):
        d.mkdir(parents=True, exist_ok=True)

    src_csv = single_dir / "aws_orders_baseline.csv"
    tgt_csv = single_dir / "gcp_orders_migrated.csv"
    src_lines = ["ORDER_ID,CUSTOMER_CODE,CURRENCY,ORDER_AMOUNT,TAX_AMOUNT,STATUS"]
    tgt_lines = ["ORDER_ID,CUSTOMER_CODE,CURRENCY,ORDER_AMOUNT,TAX_AMOUNT,STATUS"]
    for idx in range(1, 81):
        oid = f"ORD-2026-{idx:04d}"
        cust = f"CUST-{(idx % 12) + 100}"
        amt = 100.0 + idx * 5.0
        tax = round(amt * 0.10, 2)
        src_lines.append(f"{oid},{cust},USD,{amt:.2f},{tax:.2f},SETTLED")
        if idx == 79:
            continue
        tgt_tax = round(tax * 1.05, 2) if 10 <= idx <= 24 else tax
        tgt_status = "PENDING" if idx == 25 else "SETTLED"
        tgt_lines.append(f"{oid},{cust},USD,{amt:.2f},{tgt_tax:.2f},{tgt_status}")
    tgt_lines.append("ORD-2026-9999,CUST-999,USD,250.00,25.00,SETTLED")
    src_csv.write_text("\n".join(src_lines), encoding="utf-8")
    tgt_csv.write_text("\n".join(tgt_lines), encoding="utf-8")

    dup_src = dup_dir / "order_lines_source.csv"
    dup_tgt = dup_dir / "order_lines_target.csv"
    dup_rows = [
        "ORDER_ID,LINE_NUM,SKU,LINE_AMOUNT",
        "ORD-501,1,SKU-A,120.00",
        "ORD-501,2,SKU-B,45.00",
        "ORD-501,3,SKU-C,19.50",
        "ORD-502,1,SKU-D,300.00",
        "ORD-503,1,SKU-E,85.00",
    ]
    dup_src.write_text("\n".join(dup_rows), encoding="utf-8")
    dup_tgt.write_text("\n".join(dup_rows), encoding="utf-8")

    uuid_src = [
        "AWS_CMP_SLS_YSTD_MTD_aface5e1-d518-4669-b58a-0a349f79ba9b_20261124_090045.csv",
        "AWS_CMP_INV_SNAPSHOT_2f91cc42-8b3d-4c88-a001-19ef210a3310_20261124_090048.csv",
        "AWS_CMP_GL_JOURNAL_4d8120aa-7764-48ba-b122-9f02a3318802_20261124_090052.csv",
        "AWS_CMP_CUST_DIM_89f012bc-4a12-40f9-9c22-4a8e01f23b7c_20261124_090055.csv",
        "legacy_vendor_master_extract.csv",
    ]
    uuid_tgt = [
        "GCP_McLiveboard_archives_CMP_SLS_YSTD_MTD_d5afc944-e229-4ead-ac17-2bc1a0ccdee8_20261124_090127.csv",
        "GCP_McLiveboard_archives_CMP_INV_SNAPSHOT_91ab2211-3192-4810-91a2-cc8877665544_20261124_090131.csv",
        "GCP_McLiveboard_archives_CMP_GL_JOURNAL_3b8701de-512a-4c18-bb90-001122334455_20261124_090134.csv",
        "GCP_McLiveboard_archives_CMP_CUST_DIM_76c440ff-9a01-43ba-a231-6677889900aa_20261124_090139.csv",
        "cloud_erp_supplier_dump.csv",
    ]
    for s_name, t_name in zip(uuid_src, uuid_tgt):
        (folder_src / s_name).write_text("REC_ID,CODE,VALUE\nR1,A,10.00\nR2,B,20.00\n", encoding="utf-8")
        t_val = "25.00" if "SLS" in t_name else "20.00"
        (folder_tgt / t_name).write_text(f"REC_ID,CODE,VALUE\nR1,A,10.00\nR2,B,{t_val}\n", encoding="utf-8")

    return {
        "single_src": src_csv,
        "single_tgt": tgt_csv,
        "dup_src": dup_src,
        "dup_tgt": dup_tgt,
        "folder_src": folder_src,
        "folder_tgt": folder_tgt,
    }


def write_natural_recorder_mjs(
    script_path: Path,
    base_url: str,
    datasets: dict[str, Path],
    video_raw_dir: Path,
    width: int,
    height: int,
    chapter_durations: dict[str, float] | None = None,
) -> None:
    """Emit Playwright recorder capturing genuine 1x smooth pointer interactions across all 18 chapters,
    extending observation dwell gracefully whenever the chapter voiceover needs additional inspection time."""
    cfg = json.dumps(
        {
            "baseUrl": base_url,
            "singleSrc": str(datasets["single_src"]),
            "singleTgt": str(datasets["single_tgt"]),
            "dupSrc": str(datasets["dup_src"]),
            "dupTgt": str(datasets["dup_tgt"]),
            "folderSrc": str(datasets["folder_src"]),
            "folderTgt": str(datasets["folder_tgt"]),
            "videoDir": str(video_raw_dir),
            "width": width,
            "height": height,
            "chapterDurations": chapter_durations or {},
        }
    )
    pw_uri = (FRONTEND_DIR / "node_modules" / "@playwright" / "test" / "index.mjs").as_uri()

    template = r"""
import { chromium } from "__PW_URI__";
import * as fs from "fs";
import * as path from "path";

const CFG = __CFG_JSON__;

async function pause(ms) {
  await new Promise((r) => setTimeout(r, ms));
}

async function installCursorOverlay(page) {
  await page.evaluate(() => {
    if (document.getElementById("rf-demo-cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #rf-demo-cursor {
        position: fixed;
        width: 22px;
        height: 22px;
        margin-left: -4px;
        margin-top: -3px;
        z-index: 2147483647;
        pointer-events: none;
        transition: transform 60ms linear;
      }
      #rf-demo-cursor svg {
        filter: drop-shadow(0 2px 4px rgba(0,0,0,0.35));
      }
      .rf-cursor-ripple {
        position: fixed;
        width: 28px;
        height: 28px;
        margin-left: -14px;
        margin-top: -14px;
        border-radius: 9999px;
        border: 2.5px solid #1B7A43;
        background: rgba(27, 122, 67, 0.16);
        z-index: 2147483646;
        pointer-events: none;
        animation: rfRipple 520ms ease-out forwards;
      }
      @keyframes rfRipple {
        0% { transform: scale(0.45); opacity: 0.95; }
        100% { transform: scale(1.7); opacity: 0; }
      }
    `;
    document.head.appendChild(style);
    const cursor = document.createElement("div");
    cursor.id = "rf-demo-cursor";
    cursor.style.left = "140px";
    cursor.style.top = "140px";
    cursor.innerHTML = `<svg width="22" height="22" viewBox="0 0 24 24" fill="none"><path d="M5 3L19 12L12.5 13.8L9.8 20L5 3Z" fill="#071D11" stroke="#FFFFFF" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
    document.body.appendChild(cursor);
    window.__rfCursorPos = { x: 140, y: 140 };
  });
}

async function moveCursorTo(page, targetX, targetY, durationMs = 580) {
  await installCursorOverlay(page);
  const steps = Math.max(12, Math.round(durationMs / 24));
  const cur = await page.evaluate(() => window.__rfCursorPos || { x: 140, y: 140 });
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    const ease = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    const x = cur.x + (targetX - cur.x) * ease;
    const y = cur.y + (targetY - cur.y) * ease;
    await page.mouse.move(x, y);
    await page.evaluate(
      ([cx, cy]) => {
        const c = document.getElementById("rf-demo-cursor");
        if (c) {
          c.style.left = `${cx}px`;
          c.style.top = `${cy}px`;
        }
        window.__rfCursorPos = { x: cx, y: cy };
      },
      [x, y]
    );
    await pause(Math.round(durationMs / steps));
  }
}

async function moveToLocator(page, locator, durationMs = 580) {
  await locator.scrollIntoViewIfNeeded({ timeout: 5000 });
  const box = await locator.boundingBox();
  if (!box) return null;
  const cx = box.x + Math.min(box.width * 0.5, 160);
  const cy = box.y + box.height * 0.5;
  await moveCursorTo(page, cx, cy, durationMs);
  return { cx, cy };
}

async function showClickRipple(page, x, y) {
  await page.evaluate(
    ([rx, ry]) => {
      const r = document.createElement("div");
      r.className = "rf-cursor-ripple";
      r.style.left = `${rx}px`;
      r.style.top = `${ry}px`;
      document.body.appendChild(r);
      setTimeout(() => r.remove(), 550);
    },
    [x, y]
  );
}

async function naturalClick(page, testIdOrLocator, prePauseMs = 950, postPauseMs = 1100) {
  const loc = typeof testIdOrLocator === "string"
    ? page.getByTestId(testIdOrLocator).first()
    : testIdOrLocator.first();
  await loc.waitFor({ state: "visible", timeout: 20000 });
  const pt = await moveToLocator(page, loc, 600);
  await pause(prePauseMs);
  if (pt) {
    await showClickRipple(page, pt.cx, pt.cy);
  }
  await loc.click();
  await pause(postPauseMs);
}

async function naturalType(page, testId, text, delayMs = 64) {
  const loc = page.getByTestId(testId).first();
  await naturalClick(page, loc, 600, 300);
  await loc.fill("");
  await loc.type(text, { delay: delayMs });
  await pause(700);
}

async function waitForRunReady(page) {
  await page.getByTestId("run-summary-section").waitFor({ state: "visible", timeout: 25000 });
  await page.getByTestId("results-segmented-tabs").waitFor({ state: "visible", timeout: 25000 });
  await page.getByTestId("pair-excel-preview").waitFor({ state: "visible", timeout: 25000 });
  await installCursorOverlay(page);
  await pause(900);
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const savedClips = {};
  const runName = "Q4 Orders Cloud Migration Baseline";
  let primaryRunUrl = "";

  async function recordChapter(chapterId, initState, startPath, fn) {
    const chDir = path.join(CFG.videoDir, chapterId);
    fs.mkdirSync(chDir, { recursive: true });
    const context = await browser.newContext({
      viewport: { width: CFG.width, height: CFG.height },
      recordVideo: { dir: chDir, size: { width: CFG.width, height: CFG.height } },
    });
    if (initState) {
      await context.addInitScript((state) => {
        for (const [k, v] of Object.entries(state)) {
          window.localStorage.setItem(k, v);
        }
      }, initState);
    }
    const page = await context.newPage();
    page.setDefaultTimeout(25000);
    const t0 = Date.now();
    await page.goto(startPath || CFG.baseUrl, { waitUntil: "domcontentloaded" });
    await page.getByTestId("sidebar-nav").waitFor({ state: "visible" });
    await installCursorOverlay(page);
    await pause(800);
    await fn(page, context);

    // Ensure real-time active screen observation lasts until the voiceover segment finishes naturally
    const targetSec = Number(CFG.chapterDurations?.[chapterId] || 0);
    const elapsedSec = (Date.now() - t0) / 1000;
    if (targetSec > elapsedSec + 0.5) {
      await pause(Math.round((targetSec - elapsedSec + 0.4) * 1000));
    } else {
      await pause(900);
    }

    const vid = page.video();
    await context.close();
    const vidPath = await vid.path();
    const dest = path.join(CFG.videoDir, `${chapterId}.webm`);
    fs.copyFileSync(vidPath, dest);
    savedClips[chapterId] = dest;
    console.log(`[REC] Recorded ${chapterId} -> ${dest}`);
  }

  const RETURNING_LIGHT = {
    reconforge_theme_mode: "light",
    reconforge_onboarding_done: "1",
  };

  // 01: Introduction & Welcome
  await recordChapter("introduction", { reconforge_theme_mode: "light" }, CFG.baseUrl, async (page) => {
    await page.getByTestId("onboarding-welcome").waitFor({ state: "visible" });
    await pause(4500);
    await naturalClick(page, "dismiss-onboarding-btn", 1200, 2200);
    await page.getByTestId("overview-page").waitFor({ state: "visible" });
    await moveToLocator(page, page.getByTestId("overview-kpi-total"), 700);
  });

  // 02: Overview Dashboard, Navigation & Themes
  await recordChapter("overview", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await moveToLocator(page, page.getByTestId("overview-kpi-total"), 650);
    await pause(1800);
    await moveToLocator(page, page.getByTestId("overview-kpi-succeeded"), 600);
    await pause(1800);
    await moveToLocator(page, page.getByTestId("nav-rules"), 650);
    await pause(1500);
    await naturalClick(page, "theme-option-dark", 1000, 2600);
    await naturalClick(page, "theme-option-system", 900, 1800);
    await naturalClick(page, "theme-option-light", 900, 2000);
  });

  // 03: Getting Started & Source vs Target
  await recordChapter("getting-started", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-help", 900, 1200);
    await naturalClick(page, "help-nav-module-c", 900, 1600);
    await moveToLocator(page, page.getByTestId("pk-demo-result"), 700);
    await pause(4500);
    await naturalClick(page, "nav-setup", 1000, 1800);
  });

  // 04: Validation Modes & 5-Step Flow
  await recordChapter("validation-modes", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-setup", 800, 1200);
    await moveToLocator(page, page.getByTestId("validation-stepper"), 650);
    await pause(2400);
    for (const m of ["mode-single", "mode-folder", "mode-manifest", "mode-shards", "mode-single"]) {
      await naturalClick(page, m, 950, 2400);
    }
  });

  // 05: Input Selection & Schema Inspection (Steps 2-3)
  await recordChapter("select-inputs", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-setup", 700, 900);
    await naturalClick(page, "wizard-next-btn", 800, 1000);
    await naturalType(page, "run-name-input", runName, 60);
    await moveToLocator(page, page.getByTestId("browse-source-file-btn"), 650);
    await pause(1600);
    await naturalType(page, "source-path-input", CFG.singleSrc, 24);
    await moveToLocator(page, page.getByTestId("browse-target-file-btn"), 650);
    await pause(1400);
    await naturalType(page, "target-path-input", CFG.singleTgt, 24);
    await naturalClick(page, "inspect-inputs-btn", 1100, 1400);
    await page.getByTestId("single-inspection-panel").waitFor({ state: "visible" });
    await moveToLocator(page, page.getByTestId("single-inspection-panel"), 700);
  });

  // 06: File Pairing & Filename Normalization (Bulk Folder Batch)
  await recordChapter("bulk-pairing", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-setup", 700, 800);
    await naturalClick(page, "mode-folder", 850, 950);
    await naturalClick(page, "wizard-next-btn", 750, 950);
    await naturalType(page, "run-name-input", "AWS to GCP Daily Archive Batch", 55);
    await naturalType(page, "pair-prefixes-input", "CMP_, McLiveboard_archives", 58);
    await naturalType(page, "environment-aliases-input", "aws, gcp", 60);
    await page.getByTestId("source-path-input").fill(CFG.folderSrc);
    await page.getByTestId("target-path-input").fill(CFG.folderTgt);
    await naturalClick(page, "inspect-inputs-btn", 1000, 1400);
    await page.getByTestId("folder-pairing-table").waitFor({ state: "visible" });
    await pause(3500);
    const acceptAll = page.getByTestId("accept-all-suggestions-btn");
    if (await acceptAll.isVisible().catch(() => false)) {
      await naturalClick(page, acceptAll, 950, 1600);
    }
    const manualSelect = page.getByLabel("Target file for legacy_vendor_master_extract");
    if (await manualSelect.isVisible().catch(() => false)) {
      await moveToLocator(page, manualSelect, 650);
      await pause(1000);
      await manualSelect.selectOption(path.join(CFG.folderTgt, "cloud_erp_supplier_dump.csv"));
      await pause(2800);
    }
  });

  // 07: Primary Keys, Duplicate Detection & Composite Keys
  await recordChapter("primary-keys", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await page.getByTestId("nav-setup").click();
    await page.getByTestId("wizard-next-btn").click();
    await page.getByTestId("run-name-input").fill("Order Lines Composite Key Demo");
    await page.getByTestId("source-path-input").fill(CFG.dupSrc);
    await page.getByTestId("target-path-input").fill(CFG.dupTgt);
    await installCursorOverlay(page);
    await naturalClick(page, "inspect-inputs-btn", 950, 1200);
    await page.getByTestId("single-inspection-panel").waitFor({ state: "visible" });
    await pause(3500);
    await naturalClick(page, "wizard-step-4", 950, 1100);
    await naturalType(page, "step4-key-input", "ORDER_ID, LINE_NUM", 70);
    await pause(3200);
  });

  // 08: Validation Rules & Tolerances
  await recordChapter("validation-rules", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-rules", 850, 1100);
    await page.getByTestId("rule-studio-page").waitFor({ state: "visible" });
    await naturalType(page, "rule-keys-input", "ORDER_ID", 65);
    await naturalType(page, "abs-tol-input", "0.01", 80);
    await moveToLocator(page, page.getByTestId("dup-mode-select"), 600);
    await pause(2400);
    await naturalClick(page, "toggle-advanced-rules-btn", 1000, 3200);
    await page.getByTestId("rule-keys-input").fill("");
    await page.getByTestId("abs-tol-input").fill("0");
  });

  // 09: Review & Execute into Dedicated Run Tab
  await recordChapter("review-and-execute", RETURNING_LIGHT, CFG.baseUrl, async (page, context) => {
    await page.getByTestId("nav-setup").click();
    await page.getByTestId("wizard-next-btn").click();
    await page.getByTestId("run-name-input").fill(runName);
    await page.getByTestId("source-path-input").fill(CFG.singleSrc);
    await page.getByTestId("target-path-input").fill(CFG.singleTgt);
    await page.getByTestId("inspect-inputs-btn").click();
    await page.getByTestId("wizard-step-5").click();
    await page.getByTestId("review-launch-card").waitFor({ state: "visible" });
    await installCursorOverlay(page);
    await moveToLocator(page, page.getByTestId("review-launch-card"), 650);
    await pause(3200);
    const launchBtn = page.getByTestId("step5-launch-run-btn");
    const pt = await moveToLocator(page, launchBtn, 600);
    await pause(1200);
    if (pt) await showClickRipple(page, pt.cx, pt.cy);
    const [runPage] = await Promise.all([
      context.waitForEvent("page"),
      launchBtn.click(),
    ]);
    await runPage.waitForURL(/\/validation-runs\//, { timeout: 25000 });
    await waitForRunReady(runPage);
    primaryRunUrl = runPage.url();
    await page.goto(primaryRunUrl, { waitUntil: "domcontentloaded" });
    await waitForRunReady(page);
    await pause(2800);
    await runPage.close();
  });

  // 10: Run Workspace — Summary & Input Ledger
  await recordChapter("run-workspace", RETURNING_LIGHT, primaryRunUrl, async (page) => {
    await waitForRunReady(page);
    await moveToLocator(page, page.getByTestId("run-summary-match-rate"), 650);
    await pause(3500);
    await moveToLocator(page, page.getByTestId("input-summary-section"), 700);
    await pause(3500);
    await moveToLocator(page, page.getByTestId("results-segmented-tabs"), 600);
  });

  // 11: Pair-Specific Excel Preview — Horizontal, Vertical & Workbook
  await recordChapter("excel-preview", RETURNING_LIGHT, primaryRunUrl, async (page) => {
    await waitForRunReady(page);
    await moveToLocator(page, page.getByTestId("excel-comparison-panes"), 650);
    await pause(3800);
    await naturalClick(page, "excel-layout-vertical", 1000, 3800);
    await naturalClick(page, "excel-layout-horizontal", 950, 2000);
    await naturalClick(page, "excel-failures-only-toggle", 950, 2600);
    await naturalClick(page, "excel-view-workbook-btn", 1050, 2400);
    await page.getByTestId("excel-sheet-tabs").waitFor({ state: "visible", timeout: 10000 });
    const tabs = page.locator("[data-testid^='excel-sheet-tab-']");
    if ((await tabs.count()) > 1) {
      await naturalClick(page, tabs.nth(1), 950, 2600);
    }
    await moveToLocator(page, page.getByTestId("excel-preview-download-btn"), 600);
  });

  // 12: Drift Diagnostics
  await recordChapter("drift-diagnostics", RETURNING_LIGHT, primaryRunUrl, async (page) => {
    await waitForRunReady(page);
    await naturalClick(page, "pair-tab-diagnostics", 950, 1600);
    await page.getByTestId("diagnostics-panel").waitFor({ state: "visible" });
    await moveToLocator(page, page.getByTestId("diagnostics-panel"), 650);
    await pause(5000);
  });

  // 13: Control Totals
  await recordChapter("control-totals", RETURNING_LIGHT, primaryRunUrl, async (page) => {
    await waitForRunReady(page);
    await naturalClick(page, "pair-tab-totals", 950, 1600);
    await page.getByTestId("control-totals-panel").waitFor({ state: "visible" });
    await moveToLocator(page, page.getByTestId("control-totals-panel"), 650);
    await pause(5500);
  });

  // 14: Schema & Exports
  await recordChapter("schema-and-exports", RETURNING_LIGHT, primaryRunUrl, async (page) => {
    await waitForRunReady(page);
    await naturalClick(page, "pair-tab-schema_artifacts", 950, 1600);
    await page.getByTestId("schema-exports-panel").waitFor({ state: "visible" });
    await moveToLocator(page, page.getByTestId("schema-exports-panel"), 650);
    await pause(5000);
  });

  // 15: Redo Validation & Parent Lineage
  await recordChapter("redo-validation", RETURNING_LIGHT, primaryRunUrl, async (page, context) => {
    await waitForRunReady(page);
    await naturalClick(page, "redo-validation-btn", 950, 1600);
    await page.getByTestId("redo-validation-modal").waitFor({ state: "visible" });
    await pause(3800);
    const startBtn = page.getByTestId("redo-start-fresh-btn");
    const pt = await moveToLocator(page, startBtn, 600);
    await pause(1000);
    if (pt) await showClickRipple(page, pt.cx, pt.cy);
    const [rerunPage] = await Promise.all([
      context.waitForEvent("page"),
      startBtn.click(),
    ]);
    await rerunPage.waitForURL(/\/validation-runs\//, { timeout: 25000 });
    const rerunUrl = rerunPage.url();
    await page.goto(rerunUrl, { waitUntil: "domcontentloaded" });
    await waitForRunReady(page);
    await moveToLocator(page, page.getByTestId("lineage-parent-link"), 650);
    await pause(3000);
    await rerunPage.close();
  });

  // 16: Refresh Cache & Preservation
  await recordChapter("refresh-cache", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "refresh-cache-btn", 950, 2800);
    await naturalClick(page, "nav-settings", 950, 2000);
    await moveToLocator(page, page.getByTestId("settings-page"), 650);
    await pause(3500);
  });

  // 17: Saved Profiles, History Trends & Reports Hub
  await recordChapter("history-and-reports", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-profiles", 850, 1100);
    await naturalClick(page, "new-profile-btn", 850, 800);
    await naturalType(page, "profile-form-name", "Finance GL Strict Audit", 58);
    await naturalClick(page, "profile-form-save", 850, 2000);
    await naturalClick(page, "nav-history", 850, 3200);
    await naturalClick(page, "nav-reports", 850, 3200);
  });

  // 18: Best Practices, Security Boundaries & Conclusion
  await recordChapter("best-practices", RETURNING_LIGHT, CFG.baseUrl, async (page) => {
    await naturalClick(page, "nav-help", 850, 1100);
    await naturalClick(page, "help-nav-module-h", 850, 2600);
    await naturalClick(page, "nav-settings", 850, 1400);
    await moveToLocator(page, page.getByTestId("authorized-locations-section"), 650);
    await pause(2800);
    await naturalClick(page, "nav-overview", 850, 3200);
  });

  await browser.close();
  fs.writeFileSync(path.join(CFG.videoDir, "clips.json"), JSON.stringify(savedClips, null, 2));
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
    js_code = template.replace("__PW_URI__", pw_uri).replace("__CFG_JSON__", cfg)
    script_path.write_text(js_code.strip() + "\n", encoding="utf-8")


def assemble_chapter_segments_with_ffmpeg(
    ffmpeg_path: Path,
    work_dir: Path,
    validated_audio: list[dict[str, Any]],
    clips_map: dict[str, str],
    output_dir: Path,
    width: int = 1280,
    height: int = 720,
    denoise: bool = False,
    narrator_label: str = "ElevenLabs AI Narrator",
) -> dict[str, Any]:
    """Assemble 30fps + 48kHz AAC segments preserving 1x playback & exact character-aligned timestamps."""
    seg_dir = work_dir / "segments"
    staged_dir = work_dir / "staged_tutorials"
    backup_dir = work_dir / "previous_backup"
    seg_dir.mkdir(parents=True, exist_ok=True)
    staged_dir.mkdir(parents=True, exist_ok=True)

    # Preserve backup of existing working tutorial assets before finalizing replacement
    if output_dir.exists():
        backup_dir.mkdir(parents=True, exist_ok=True)
        for fname in ("reconforge-getting-started.mp4", "reconforge-getting-started.vtt", "chapters.json"):
            src_f = output_dir / fname
            if src_f.is_file():
                shutil.copy2(src_f, backup_dir / fname)

    seg_paths: list[Path] = []
    chapters_meta: list[dict[str, Any]] = []
    vtt_cues: list[dict[str, Any]] = []
    cumulative_sec = 0.0
    video_codec_args = select_h264_video_codec_args(ffmpeg_path)

    for item in validated_audio:
        cid = item["id"]
        idx = item["index"]
        wav_path = Path(item["wav_path"])
        webm_path = Path(clips_map[cid])
        vid_info = probe_media_info(ffmpeg_path, webm_path)
        aud_dur = float(item["duration"])
        vid_dur = float(vid_info["duration"])
        lead_pad = 0.25
        min_dur = max(aud_dur + lead_pad + 0.55, vid_dur + 0.25)
        frame_count = math.ceil(min_dur * FPS)
        exact_dur = frame_count * FRAME_SEC
        seg_mp4 = seg_dir / f"seg_{idx:02d}_{cid}.mp4"

        vf = (
            f"fps={FPS},scale={width}:{height}:flags=lanczos:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=071d11,"
            f"tpad=stop_mode=clone:stop_duration=120,format=yuv420p"
        )
        denoise_prefix = "afftdn=nf=-25," if denoise else ""
        af = (
            f"adelay={int(lead_pad * 1000)}:all=1,{denoise_prefix}"
            f"highpass=f=70,acompressor=threshold=-20dB:ratio=2.0:attack=20:release=220,"
            f"loudnorm=I=-16:TP=-1.5:LRA=11,apad"
        )

        cmd = [
            str(ffmpeg_path),
            "-y",
            "-i",
            str(webm_path),
            "-i",
            str(wav_path),
            "-vf",
            vf,
            "-af",
            af,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-t",
            f"{exact_dur:.4f}",
            *video_codec_args,
            "-g",
            str(FPS),
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            "1",
            str(seg_mp4),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"FFmpeg segment {cid} failed:\n{res.stderr}")
        seg_paths.append(seg_mp4)

        _, ranges = prepare_tts_speech_and_ranges(item["cues"])
        rel_cues = align_cues_from_timestamps(
            cues=item["cues"],
            ranges=ranges,
            alignment=item.get("alignment"),
            fallback_duration_sec=aud_dur,
            lead_pad_sec=lead_pad,
        )
        for c in rel_cues:
            vtt_cues.append(
                {
                    "text": c["text"],
                    "start": round(cumulative_sec + c["start"], 3),
                    "end": round(cumulative_sec + c["end"], 3),
                }
            )

        chapters_meta.append(
            {
                "id": cid,
                "index": idx,
                "title": item["title"],
                "summary": item["summary"],
                "startSeconds": round(cumulative_sec, 3),
                "durationSeconds": round(exact_dur, 3),
                "timestampLabel": format_mm_ss(cumulative_sec),
                "transcript": " ".join(item["cues"]),
            }
        )
        cumulative_sec += exact_dur

    concat_list = seg_dir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.as_posix()}'" for p in seg_paths), encoding="utf-8"
    )
    staged_mp4 = staged_dir / "reconforge-getting-started.mp4"
    res_cat = subprocess.run(
        [
            str(ffmpeg_path),
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(staged_mp4),
        ],
        capture_output=True,
        text=True,
    )
    if res_cat.returncode != 0:
        raise RuntimeError(f"FFmpeg concat failed:\n{res_cat.stderr}")

    final_probe = probe_media_info(ffmpeg_path, staged_mp4)
    if final_probe["sample_rate"] != AUDIO_SAMPLE_RATE or final_probe["fps"] < 29.0:
        raise RuntimeError(f"Output stream validation failed: {final_probe}")

    chapters_json = {
        "title": "ReconForge Complete Product Walkthrough (18 Chapters)",
        "videoUrl": "/tutorials/reconforge-getting-started.mp4",
        "captionsUrl": "/tutorials/reconforge-getting-started.vtt",
        "narrator": narrator_label,
        "totalDurationSeconds": round(cumulative_sec, 3),
        "fps": FPS,
        "resolution": f"{width}x{height}",
        "chapters": chapters_meta,
    }
    staged_chapters = staged_dir / "chapters.json"
    staged_chapters.write_text(json.dumps(chapters_json, indent=2), encoding="utf-8")

    vtt_lines = ["WEBVTT", ""]
    for cue_idx, cue in enumerate(vtt_cues, start=1):
        vtt_lines.append(str(cue_idx))
        vtt_lines.append(f"{format_vtt_ts(cue['start'])} --> {format_vtt_ts(cue['end'])}")
        vtt_lines.append(cue["text"])
        vtt_lines.append("")
    staged_vtt = staged_dir / "reconforge-getting-started.vtt"
    staged_vtt.write_text("\n".join(vtt_lines), encoding="utf-8")

    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(staged_mp4, output_dir / "reconforge-getting-started.mp4")
    shutil.copy2(staged_chapters, output_dir / "chapters.json")
    shutil.copy2(staged_vtt, output_dir / "reconforge-getting-started.vtt")
    return chapters_json


def sync_fallback_chapters_ts(chapters_json: dict[str, Any], target_ts_path: Path) -> None:
    """Synchronize frontend FALLBACK_CHAPTERS TypeScript module directly from verified chapters.json."""
    chapters = chapters_json.get("chapters") or []
    ts_payload = json.dumps(chapters, indent=2, ensure_ascii=False)
    ts_source = (
        "export interface TutorialChapter {\n"
        "  id: string;\n"
        "  index: number;\n"
        "  title: string;\n"
        "  summary: string;\n"
        "  startSeconds: number;\n"
        "  durationSeconds: number;\n"
        "  timestampLabel: string;\n"
        "  transcript: string;\n"
        "}\n\n"
        'export const TUTORIAL_VIDEO_URL = "/tutorials/reconforge-getting-started.mp4";\n'
        'export const TUTORIAL_CAPTIONS_URL = "/tutorials/reconforge-getting-started.vtt";\n'
        'export const TUTORIAL_CHAPTERS_URL = "/tutorials/chapters.json";\n\n'
        "export function formatVideoTime(sec: number): string {\n"
        "  const safe = Math.max(0, Math.floor(sec));\n"
        "  const m = Math.floor(safe / 60);\n"
        "  const s = safe % 60;\n"
        '  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;\n'
        "}\n\n"
        f"export const FALLBACK_CHAPTERS: TutorialChapter[] = {ts_payload};\n"
    )
    target_ts_path.write_text(ts_source, encoding="utf-8")


def wait_for_ready(url: str, timeout_sec: float = 35.0) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {url}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ReconForge ElevenLabs 30fps tutorial builder")
    parser.add_argument("--elevenlabs", action="store_true")
    parser.add_argument("--check-elevenlabs", action="store_true")
    parser.add_argument("--validate-audio-only", action="store_true")
    parser.add_argument("--narration-dir", type=Path, default=DEFAULT_NARRATION_DIR)
    parser.add_argument("--resolution", choices=["720p", "1080p"], default="720p")
    parser.add_argument("--denoise", action="store_true")
    parser.add_argument("--ffmpeg", type=str, default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_TUTORIALS_DIR)
    args = parser.parse_args(argv)

    ffmpeg_path = resolve_ffmpeg(args.ffmpeg)
    width, height = (1920, 1080) if args.resolution == "1080p" else (1280, 720)
    creds = load_api_credentials(REPO_ROOT)

    if args.check_elevenlabs:
        if not creds["api_key"]:
            print(
                "[BLOCKED — ACCOUNT AUTHORIZATION REQUIRED] ELEVENLABS_API_KEY is not set in environment or gitignored .env.",
                file=sys.stderr,
            )
            return 2
        client = ElevenLabsClient(creds["api_key"])
        sub = client.get_subscription()
        model = client.select_best_model(creds["model_id"])
        voice = client.discover_narrator_voice(creds["voice_id"])
        total_chars = sum(len(prepare_tts_speech_and_ranges(c["cues"])[0]) for c in CHAPTER_SPECS)
        rem = max(0, int(sub.get("character_limit") or 0) - int(sub.get("character_count") or 0))
        print(
            json.dumps(
                {
                    "tier": sub.get("tier"),
                    "remaining_credits": rem,
                    "estimated_characters_for_18_chapters": total_chars,
                    "selected_model": model.get("model_id"),
                    "selected_voice": {k: voice.get(k) for k in ("voice_id", "name", "accent", "age", "category", "source")},
                },
                indent=2,
            )
        )
        return 0

    narrator_label = "Human / Local 48 kHz WAV Narration"
    if args.elevenlabs or creds["api_key"]:
        if not creds["api_key"]:
            print(
                "[BLOCKED — ACCOUNT AUTHORIZATION REQUIRED] ELEVENLABS_API_KEY is not set.",
                file=sys.stderr,
            )
            return 2
        client = ElevenLabsClient(creds["api_key"])
        profile = generate_all_chapters_with_cache(
            client=client,
            ffmpeg_path=ffmpeg_path,
            chapters=CHAPTER_SPECS,
            narration_dir=args.narration_dir,
            preferred_voice_id=creds["voice_id"],
            preferred_model_id=creds["model_id"],
            voice_settings=DEFAULT_VOICE_SETTINGS,
        )
        v = profile["voice"]
        m = profile["model"]
        narrator_label = f"ElevenLabs — {v['name']} ({v.get('accent', 'american')}, {m['model_id']})"
        print(
            f"[ELEVENLABS] Voice={v['name']} ({v['voice_id']}) | Model={m['model_id']} | "
            f"Credits spent={profile['characters_spent_this_run']} | Remaining~={profile['remaining_credits_estimate']}"
        )

    ok, validated_audio, errors = validate_audio_inputs(ffmpeg_path, args.narration_dir)
    if not ok:
        print("[BLOCKED — ACCOUNT AUTHORIZATION / CREDITS REQUIRED] Narration audio missing or invalid:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 2

    total_audio_sec = sum(r["duration"] for r in validated_audio)
    print(f"[AUDIO] Validated {len(validated_audio)} chapters ({total_audio_sec:.1f}s / {format_mm_ss(total_audio_sec)}).")
    if args.validate_audio_only:
        return 0

    dist_index = FRONTEND_DIR / "dist" / "index.html"
    if not dist_index.is_file():
        print("ERROR: frontend/dist/index.html missing. Run `npm run build` first.", file=sys.stderr)
        return 1

    node_exe = NODE_BIN_DIR / "node.exe"
    if not node_exe.is_file():
        node_exe = Path(shutil.which("node") or "node")

    with tempfile.TemporaryDirectory(prefix="reconforge_elevenlabs_tutorial_") as tmp:
        work_dir = Path(tmp)
        datasets = write_synthetic_demo_datasets(work_dir / "datasets")
        env = os.environ.copy()
        env["RECONFORGE_HOST"] = "127.0.0.1"
        env["RECONFORGE_PORT"] = str(PORT)
        env["RECONFORGE_DATA_DIR"] = str(work_dir / "app_data")
        env["RECONFORGE_DB_PATH"] = str(work_dir / "app_data" / "tutorial.db")
        env["RECONFORGE_RUNS_DIR"] = str(work_dir / "app_runs")
        env["RECONFORGE_ALLOWED_ROOTS"] = str(work_dir / "datasets")

        uvicorn_cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--log-level",
            "warning",
        ]
        server = subprocess.Popen(uvicorn_cmd, cwd=str(REPO_ROOT), env=env)
        try:
            wait_for_ready(f"http://127.0.0.1:{PORT}/api/ready")
            raw_vid_dir = work_dir / "raw_video"
            rec_mjs = work_dir / "record_tutorial.mjs"
            durs_map = {r["id"]: r["duration"] for r in validated_audio}
            write_natural_recorder_mjs(
                rec_mjs,
                f"http://127.0.0.1:{PORT}",
                datasets,
                raw_vid_dir,
                width,
                height,
                chapter_durations=durs_map,
            )
            env_node = env.copy()
            env_node["PATH"] = f"{NODE_BIN_DIR};{env.get('PATH', '')}"
            rec_res = subprocess.run([str(node_exe), str(rec_mjs)], cwd=str(FRONTEND_DIR), env=env_node)
            if rec_res.returncode != 0:
                raise RuntimeError("Playwright real-time demonstration recording failed.")
            clips_map = json.loads((raw_vid_dir / "clips.json").read_text(encoding="utf-8"))
        finally:
            server.terminate()
            try:
                server.wait(timeout=8)
            except subprocess.TimeoutExpired:
                server.kill()

        chapters_json = assemble_chapter_segments_with_ffmpeg(
            ffmpeg_path,
            work_dir,
            validated_audio,
            clips_map,
            args.output_dir,
            width=width,
            height=height,
            denoise=args.denoise,
            narrator_label=narrator_label,
        )
        if args.output_dir.resolve() == DEFAULT_TUTORIALS_DIR.resolve():
            sync_fallback_chapters_ts(chapters_json, FRONTEND_DIR / "src" / "data" / "tutorialData.ts")
        print(
            f"[DONE] Tutorial video installed into {args.output_dir}: "
            f"{chapters_json['totalDurationSeconds']:.2f}s ({format_mm_ss(chapters_json['totalDurationSeconds'])}), "
            f"{chapters_json['resolution']}@{FPS}fps"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
