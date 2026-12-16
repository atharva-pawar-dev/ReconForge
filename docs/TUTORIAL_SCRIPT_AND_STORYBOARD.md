# ReconForge Tutorial Storyboard & Build Status

## 1. Current Bundled Asset Status

- **Preserved Existing Placeholder Video:**
  - Video: `frontend/public/tutorials/reconforge-getting-started.mp4` (`39,990,178` bytes / `38.14 MB`, `06:32`, `1280x720`, `25 fps`)
  - Captions: `frontend/public/tutorials/reconforge-getting-started.vtt` (`12,621` bytes)
  - Chapters: `frontend/public/tutorials/chapters.json` (`17,011` bytes)
- **Why Replacement Video Is Marked `BLOCKED — ACCOUNT AUTHORIZATION / CREDITS REQUIRED`:**
  - The autonomous ElevenLabs narration engine (`scripts/elevenlabs_narrator.py`) and rebuilt `30 fps` / `48 kHz` pipeline (`scripts/build_tutorial_video.py`) are implemented and verified.
  - Because `ELEVENLABS_API_KEY` is not yet configured in the environment (and `chrome_devtools` MCP is currently disabled in Chrome so browser sign-in cannot be inspected automatically), the existing working video in `frontend/public/tutorials/` remains untouched and playable until the user configures ElevenLabs credentials locally.

---

## 2. Autonomous ElevenLabs Production Pipeline

When `ELEVENLABS_API_KEY` is configured cleanly in environment variables or gitignored `.env`:

- **Voice Selection (`discover_narrator_voice`):** Queries `/v2/voices` + `/v1/shared-voices` filtering General American English adult male technology educators, prioritizing Infinity voices with long-term availability and excluding all legacy Default voices expiring December 31, 2026.
- **Model & Quota Protection:** Selects the best supported narrative model via `/v1/models` (`eleven_multilingual_v2` prioritized) and validates available quota via `/v1/user/subscription` before spending credits.
- **Synthesis & Alignment:** Calls `POST /v1/text-to-speech/{voice_id}/with-timestamps` with `previous_text`/`next_text` continuity and pronunciation normalization, caching SHA-256 chapter hashes in `assets/tutorial/narration/.cache_manifest.json`.
- **Video & Audio Assembly:** Records natural `1x` smooth-cursor `30 fps` Playwright interactions (`write_natural_recorder_mjs`), matches chapter screen duration dynamically (`max(audio_dur, video_dur)`), masters clean `-16 LUFS` / `48 kHz` AAC narration (no music bed, no Microsoft Mark), aligns VTT cues to character timestamps, and backs up previous assets prior to replacement.

---

## 3. 18-Chapter Track & Workflow Alignment

| # | Track Filename | Chapter ID | Workflow Demonstration Topics Covered |
|---|---|---|---|
| 01 | `01-introduction.wav` | `introduction` | Welcome modal, local DuckDB/SQLite privacy, migration confidence gap |
| 02 | `02-overview.wav` | `overview` | Overview KPI dashboard, previous runs, 4-group sidebar & Light/Dark/System themes |
| 03 | `03-getting-started.wav` | `getting-started` | Source vs Target concepts, key alignment, opening New Validation |
| 04 | `04-validation-modes.wav` | `validation-modes` | All 4 modes (Single, Bulk Folder, Manifest, Multi-Shard) & 5-step flow |
| 05 | `05-input-selection.wav` | `select-inputs` | Step 2 Explorer browse, read-only ingestion (`CSV`/`PSV`/`Excel`/`Parquet`/`JSONL`), Step 3 profiling |
| 06 | `06-file-pairing.wav` | `bulk-pairing` | Bulk Folder custom prefixes, `aws`/`gcp` aliases, UUID matching, manual 1-to-1 pairing |
| 07 | `07-primary-keys.wav` | `primary-keys` | Auto-PK discovery, duplicate-key warnings on order detail lines, `ORDER_ID, LINE_NUM` composite keys |
| 08 | `08-validation-rules.wav` | `validation-rules` | Fixed-point decimal tolerances (`0.01`), dup policy & Advanced Rules drawer |
| 09 | `09-review-and-execute.wav` | `review-and-execute` | Step 5 review card, isolated DuckDB directories, launching `/validation-runs/<id>` tab |
| 10 | `10-run-workspace.wav` | `run-workspace` | Run Summary metrics, Input Summary ledger & 4 segmented result tabs |
| 11 | `11-excel-preview.wav` | `excel-preview` | Pair-scoped Excel Preview, Horizontal vs Vertical layouts, Failures Only, Generated Workbook & Download |
| 12 | `12-drift-diagnostics.wav` | `drift-diagnostics` | Drift Diagnostics systemic multiplier detection vs Insufficient Evidence threshold |
| 13 | `13-control-totals.wav` | `control-totals` | Aggregate Control Totals (counts, nulls, distinct, min/max, numeric sums & tolerance status) |
| 14 | `14-schema-and-exports.wav` | `schema-and-exports` | Source-only/Target-only schema comparison & Excel/Parquet/HTML/JSON downloads |
| 15 | `15-redo-validation.wav` | `redo-validation` | Redo Validation SHA-256 live file check, Review Configuration & linked Parent Run lineage |
| 16 | `16-refresh-cache.wav` | `refresh-cache` | Top-bar Refresh Cache clearing view/temp spill cache while preserving profiles & history |
| 17 | `17-history-and-reports.wav` | `history-and-reports` | Creating Saved Profiles, History & Trends navigation & centralized Reports & Exports |
| 18 | `18-best-practices-and-conclusion.wav` | `best-practices-and-conclusion` | Troubleshooting search in Help Centre, Authorised Input Locations & loopback security wrap-up |
