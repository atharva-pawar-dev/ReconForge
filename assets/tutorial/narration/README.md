# ReconForge Tutorial Narration Assets (ElevenLabs Primary Pipeline)

This directory stores the **18 cached 48 kHz WAV narration tracks**, `.cache_manifest.json`, and `narrator_profile.json` managed by [`scripts/elevenlabs_narrator.py`](../../../scripts/elevenlabs_narrator.py) and [`scripts/build_tutorial_video.py`](../../../scripts/build_tutorial_video.py).

> **Policy Notice:** Windows SAPI / WinRT (`Microsoft Mark`), generic robotic TTS, synthetic chord beds, and time-stretched speech are disallowed. Use the **ElevenLabs** automated pipeline (`ELEVENLABS_API_KEY`) or place clean `48 kHz` WAV narration recordings matching these filenames.

---

## 1. Deterministic Chapter Filenames

1. `01-introduction.wav` (`introduction`)
2. `02-overview.wav` (`overview`)
3. `03-getting-started.wav` (`getting-started`)
4. `04-validation-modes.wav` (`validation-modes`)
5. `05-input-selection.wav` (`select-inputs`)
6. `06-file-pairing.wav` (`bulk-pairing`)
7. `07-primary-keys.wav` (`primary-keys`)
8. `08-validation-rules.wav` (`validation-rules`)
9. `09-review-and-execute.wav` (`review-and-execute`)
10. `10-run-workspace.wav` (`run-workspace`)
11. `11-excel-preview.wav` (`excel-preview`)
12. `12-drift-diagnostics.wav` (`drift-diagnostics`)
13. `13-control-totals.wav` (`control-totals`)
14. `14-schema-and-exports.wav` (`schema-and-exports`)
15. `15-redo-validation.wav` (`redo-validation`)
16. `16-refresh-cache.wav` (`refresh-cache`)
17. `17-history-and-reports.wav` (`history-and-reports`)
18. `18-best-practices-and-conclusion.wav` (`best-practices-and-conclusion`)

---

## 2. Automated ElevenLabs Configuration & Execution

Set `ELEVENLABS_API_KEY` in Windows user environment variables or in gitignored `.env` at the repository root (optional overrides: `ELEVENLABS_VOICE_ID`, `ELEVENLABS_MODEL_ID`), then:

1. **Check account quota, auto-selected Infinity/American male voice, model & character estimate (zero credits spent):**
   ```powershell
   .\.venv\Scripts\python.exe scripts\build_tutorial_video.py --check-elevenlabs
   ```

2. **Generate cached 18-chapter ElevenLabs narration (with `/with-timestamps` alignment), record 1x `30 fps` Playwright demos, master `-16 LUFS` 48 kHz audio, verify, and install into `frontend/public/tutorials/`:**
   ```powershell
   .\.venv\Scripts\python.exe scripts\build_tutorial_video.py --elevenlabs
   ```
