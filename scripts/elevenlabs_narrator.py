"""Autonomous ElevenLabs AI narrator discovery, cost check, timestamp synthesis, and caching.

Implements against official ElevenLabs REST APIs:
  - GET  /v1/user/subscription   (tier, remaining credit/character quota)
  - GET  /v1/models              (available expressive English TTS models)
  - GET  /v2/voices              (account & Infinity voices, avoiding retiring Default voices)
  - GET  /v1/shared-voices       (curated Voice Library filtered for General American male educator)
  - POST /v1/text-to-speech/{voice_id}/with-timestamps
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API_BASE = "https://api.elevenlabs.io"

# Legacy Default voices documented by ElevenLabs for retirement on December 31, 2026
LEGACY_DEFAULT_VOICE_IDS = {
    "CwhRBWXzGAHq8TQ4Fs17",  # Roger
    "EXAVITQu4vr4xnSDxMaL",  # Sarah
    "FGY2WhTYpPnrIDTdsKH5",  # Laura
    "IKne3meq5aSn9XLyUdCD",  # Charlie
    "JBFqnCBsd6RMkjVDRZzb",  # George
    "N2lVS1w4EtoT3dr4eOWO",  # Callum
    "SAz9YHcvj6GT2YYXdXww",  # River
    "SOYHLrjzK2X1ezoPC6cr",  # Harry
    "TX3LPaxmHKxFdv7VOQHJ",  # Liam
    "Xb7hH8MSUJpSbSDYk0k2",  # Alice
    "XrExE9yKIg1WjnnlVkGX",  # Matilda
    "bIHbv24MWmeRgasZH58o",  # Will
    "cgSgspJ2msm6clMCkdW9",  # Jessica
    "pNInz6obpgDQGcFmaJgB",  # Adam (legacy)
    "ErXwobaYiN019PkySvjV",  # Antoni (legacy)
    "VR6AewLTigWG4xSOhGYA",  # Arnold (legacy)
    "onwK4e9ZLuTAKqWW03F9",  # Daniel (legacy)
}

DEFAULT_VOICE_SETTINGS = {
    "stability": 0.62,
    "similarity_boost": 0.78,
    "style": 0.12,
    "use_speaker_boost": True,
    "speed": 0.94,
}


def _read_windows_registry_env(var_name: str) -> str | None:
    """Inspect HKCU and HKLM Environment keys so newly saved Windows env vars resolve without process restart."""
    if os.name != "nt":
        return None
    try:
        import winreg  # type: ignore[import-not-found]
    except ImportError:
        return None

    locations = [
        (winreg.HKEY_CURRENT_USER, r"Environment"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
        ),
    ]
    for root, subkey in locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                val, _ = winreg.QueryValueEx(key, var_name)
                if isinstance(val, str) and val.strip():
                    return val.strip()
        except OSError:
            continue
    return None


def load_api_credentials(repo_root: Path) -> dict[str, str | None]:
    """Read ElevenLabs settings cleanly from Process env, Windows Registry User/Machine env, or gitignored .env."""
    vals: dict[str, str | None] = {
        "api_key": os.environ.get("ELEVENLABS_API_KEY") or _read_windows_registry_env("ELEVENLABS_API_KEY"),
        "voice_id": os.environ.get("ELEVENLABS_VOICE_ID") or _read_windows_registry_env("ELEVENLABS_VOICE_ID"),
        "model_id": os.environ.get("ELEVENLABS_MODEL_ID") or _read_windows_registry_env("ELEVENLABS_MODEL_ID"),
    }
    env_file = repo_root / ".env"
    if env_file.is_file():
        for raw_line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k == "ELEVENLABS_API_KEY" and not vals["api_key"] and v:
                vals["api_key"] = v
            elif k == "ELEVENLABS_VOICE_ID" and not vals["voice_id"] and v:
                vals["voice_id"] = v
            elif k == "ELEVENLABS_MODEL_ID" and not vals["model_id"] and v:
                vals["model_id"] = v
    return vals


def prepare_tts_speech_and_ranges(cues: list[str]) -> tuple[str, list[tuple[int, int, str]]]:
    """Convert clean display cues into speech-normalized text while tracking exact character slices per cue."""
    replacements = [
        (r"\bReconForge\b", "Reckon Forge"),
        (r"\bDuckDB\b", "Duck D B"),
        (r"\bSQLite\b", "S Q Lite"),
        (r"\bParquet\b", "Parquet"),
        (r"\bBigQuery\b", "Big Query"),
        (r"\bJSONL\b", "JSON Lines"),
        (r"\bCSV\b", "C S V"),
        (r"\bPSV\b", "P S V"),
        (r"\bTSV\b", "T S V"),
        (r"\bUUID\b", "U U I D"),
        (r"\bSHA-256\b", "shah two fifty six"),
        (r"\bORDER_ID\b", "Order ID"),
        (r"\bLINE_NUM\b", "Line Num"),
        (r"\bTAX_AMOUNT\b", "Tax Amount"),
        (r"\bORDER_AMOUNT\b", "Order Amount"),
        (r"\bCMP_\b", "C M P underscore"),
        (r"\bMcLiveboard_archives\b", "McLiveboard archives"),
        (r"\.xlsx\b", " Excel workbook"),
        (r"\.vtt\b", " V T T"),
    ]

    normalized_parts: list[str] = []
    ranges: list[tuple[int, int, str]] = []
    cursor = 0
    for idx, raw in enumerate(cues):
        spoken = raw
        for pat, repl in replacements:
            spoken = re.sub(pat, repl, spoken)
        if idx > 0:
            sep = "\n\n"
            cursor += len(sep)
            normalized_parts.append(sep)
        start = cursor
        end = cursor + len(spoken)
        normalized_parts.append(spoken)
        ranges.append((start, end, raw))
        cursor = end

    return "".join(normalized_parts), ranges


def align_cues_from_timestamps(
    cues: list[str],
    ranges: list[tuple[int, int, str]],
    alignment: dict[str, Any] | None,
    fallback_duration_sec: float,
    lead_pad_sec: float = 0.25,
) -> list[dict[str, Any]]:
    """Map ElevenLabs character alignment timestamps cleanly back to each clean cue sentence."""
    if not cues:
        return []
    starts = (alignment or {}).get("character_start_times_seconds") or []
    ends = (alignment or {}).get("character_end_times_seconds") or []

    if starts and ends and len(starts) == len(ends):
        mapped: list[dict[str, Any]] = []
        n_chars = len(starts)
        for idx, (c_start, c_end, raw_text) in enumerate(ranges):
            s_i = min(max(0, c_start), n_chars - 1)
            e_i = min(max(s_i, c_end - 1), n_chars - 1)
            t0 = float(starts[s_i]) + lead_pad_sec
            t1 = float(ends[e_i]) + lead_pad_sec + 0.08
            if idx > 0 and t0 < mapped[-1]["end"]:
                t0 = mapped[-1]["end"] + 0.02
            mapped.append(
                {
                    "text": raw_text,
                    "start": round(t0, 3),
                    "end": round(max(t0 + 0.35, t1), 3),
                }
            )
        return mapped

    # Proportional word fallback only if alignment metadata unavailable
    weights = [max(1, len(c.split())) for c in cues]
    tot = sum(weights)
    cur = 0.0
    fallback: list[dict[str, Any]] = []
    for idx, raw_text in enumerate(cues):
        dur = max(0.4, fallback_duration_sec * (weights[idx] / tot))
        fallback.append(
            {
                "text": raw_text,
                "start": round(cur + lead_pad_sec, 3),
                "end": round(cur + lead_pad_sec + dur, 3),
            }
        )
        cur += dur
    return fallback


class ElevenLabsClient:
    """Thin urllib client with bounded retries, quota checking, and voice/model auto-discovery."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        max_retries: int = 3,
    ) -> dict[str, Any]:
        url = f"{API_BASE}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {
            "xi-api-key": self.api_key,
            "Accept": "application/json",
            "User-Agent": "ReconForge-Tutorial-Builder/2.0",
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"

        last_err: Exception | None = None
        for attempt in range(1, max_retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="ignore")
                if exc.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                    retry_after = float(exc.headers.get("Retry-After") or (2.0 ** attempt))
                    time.sleep(min(retry_after, 15.0))
                    last_err = exc
                    continue
                raise RuntimeError(f"ElevenLabs API {method} {path} returned HTTP {exc.code}: {body[:400]}") from exc
            except urllib.error.URLError as exc:
                if attempt < max_retries:
                    time.sleep(2.0 ** attempt)
                    last_err = exc
                    continue
                raise RuntimeError(f"ElevenLabs network error on {path}: {exc.reason}") from exc
        raise RuntimeError(f"ElevenLabs request failed after {max_retries} attempts: {last_err}")

    def get_subscription(self) -> dict[str, Any]:
        return self._request_json("GET", "/v1/user/subscription")

    def list_models(self) -> list[dict[str, Any]]:
        res = self._request_json("GET", "/v1/models")
        return res if isinstance(res, list) else res.get("models", [])

    def select_best_model(self, preferred_model_id: str | None = None) -> dict[str, Any]:
        models = self.list_models()
        tts_models = [m for m in models if m.get("can_do_text_to_speech")]
        if preferred_model_id:
            for m in tts_models:
                if m.get("model_id") == preferred_model_id:
                    return m
        priority = ["eleven_multilingual_v2", "eleven_v3", "eleven_turbo_v2_5", "eleven_flash_v2_5"]
        by_id = {m.get("model_id"): m for m in tts_models}
        for mid in priority:
            if mid in by_id:
                return by_id[mid]
        if not tts_models:
            raise RuntimeError("No TTS-capable ElevenLabs models returned by /v1/models.")
        return tts_models[0]

    def discover_narrator_voice(self, preferred_voice_id: str | None = None) -> dict[str, Any]:
        """Select optimal non-legacy American English male technology-educator voice."""
        v2_res = self._request_json("GET", "/v2/voices?page_size=100")
        own_voices = v2_res.get("voices", [])

        if preferred_voice_id:
            for v in own_voices:
                if v.get("voice_id") == preferred_voice_id:
                    return {
                        "voice_id": v["voice_id"],
                        "name": v.get("name", preferred_voice_id),
                        "accent": (v.get("labels") or {}).get("accent", "american"),
                        "category": v.get("category", "custom"),
                        "source": "ELEVENLABS_VOICE_ID",
                    }
            return {
                "voice_id": preferred_voice_id,
                "name": preferred_voice_id,
                "accent": "american",
                "category": "explicit",
                "source": "ELEVENLABS_VOICE_ID",
            }

        shared_voices: list[dict[str, Any]] = []
        try:
            q = urllib.parse.urlencode(
                {"gender": "male", "accent": "american", "use_case": "narration", "page_size": 50}
            )
            shared_res = self._request_json("GET", f"/v1/shared-voices?{q}")
            shared_voices = shared_res.get("voices", [])
        except Exception:
            shared_voices = []

        candidates: list[tuple[float, dict[str, Any]]] = []
        for source_label, pool in (("my_voices", own_voices), ("shared_library", shared_voices)):
            for v in pool:
                vid = v.get("voice_id")
                if not vid or vid in LEGACY_DEFAULT_VOICE_IDS:
                    continue
                labels = v.get("labels") or {}
                gender = str(labels.get("gender") or v.get("gender") or "").lower()
                accent = str(labels.get("accent") or v.get("accent") or "").lower()
                age = str(labels.get("age") or v.get("age") or "").lower()
                use_case = str(labels.get("use_case") or v.get("use_case") or "").lower()
                category = str(v.get("category") or "").lower()
                desc = f"{v.get('name', '')} {v.get('description', '')} {labels}".lower()

                if gender and gender != "male":
                    continue
                if accent and not any(tok in accent for tok in ("american", "us", "neutral")):
                    continue

                score = 0.0
                if "american" in accent:
                    score += 20.0
                if any(a in age for a in ("middle", "adult", "30", "40")):
                    score += 12.0
                elif "young" in age:
                    score += 4.0
                if "infinity" in desc or v.get("notice_period") in (None, 0) or category == "professional":
                    score += 14.0
                if any(u in use_case for u in ("narration", "educational", "informative", "conversational", "documentary")):
                    score += 12.0
                for kw in ("warm", "calm", "architect", "tech", "confident", "articulate", "medium", "low", "baritone", "clear", "storyteller", "darian", "lawrence", "warren"):
                    if kw in desc:
                        score += 3.0
                for bad in ("promo", "announcer", "trailer", "hype", "excited", "angry", "whisper", "cartoon", "villain", "old", "legacy"):
                    if bad in desc:
                        score -= 8.0
                if source_label == "my_voices":
                    score += 2.0

                candidates.append(
                    (
                        score,
                        {
                            "voice_id": vid,
                            "name": v.get("name", vid),
                            "accent": accent or "american",
                            "age": age or "adult",
                            "use_case": use_case or "narration",
                            "category": category or source_label,
                            "description": v.get("description", ""),
                            "preview_url": v.get("preview_url", ""),
                            "score": score,
                            "source": source_label,
                        },
                    )
                )

        if not candidates:
            raise RuntimeError(
                "No suitable non-legacy American English male voice returned by ElevenLabs voice APIs."
            )
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def synthesize_with_timestamps(
        self,
        voice_id: str,
        model_id: str,
        text: str,
        output_format: str,
        previous_text: str | None = None,
        next_text: str | None = None,
        voice_settings: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "text": text,
            "model_id": model_id,
            "voice_settings": voice_settings or DEFAULT_VOICE_SETTINGS,
        }
        if previous_text:
            payload["previous_text"] = previous_text[-450:]
        if next_text:
            payload["next_text"] = next_text[:450]

        q = urllib.parse.urlencode({"output_format": output_format})
        return self._request_json(
            "POST",
            f"/v1/text-to-speech/{urllib.parse.quote(voice_id)}/with-timestamps?{q}",
            payload=payload,
        )


def compute_chapter_hash(
    chapter_id: str,
    speech_text: str,
    voice_id: str,
    model_id: str,
    voice_settings: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "id": chapter_id,
            "text": speech_text,
            "voice_id": voice_id,
            "model_id": model_id,
            "settings": voice_settings,
        },
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def generate_all_chapters_with_cache(
    client: ElevenLabsClient,
    ffmpeg_path: Path,
    chapters: list[dict[str, Any]],
    narration_dir: Path,
    preferred_voice_id: str | None = None,
    preferred_model_id: str | None = None,
    voice_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate/reuse all 18 chapter WAVs and exact timestamp alignments with strict quota guard."""
    narration_dir.mkdir(parents=True, exist_ok=True)
    cache_file = narration_dir / ".cache_manifest.json"
    cache: dict[str, Any] = (
        json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.is_file() else {}
    )
    settings = voice_settings or DEFAULT_VOICE_SETTINGS

    sub = client.get_subscription()
    tier = str(sub.get("tier") or "free").lower()
    char_count = int(sub.get("character_count") or 0)
    char_limit = int(sub.get("character_limit") or 0)
    remaining_credits = max(0, char_limit - char_count) if char_limit > 0 else 0

    model_info = client.select_best_model(preferred_model_id)
    model_id = str(model_info["model_id"])
    voice_info = client.discover_narrator_voice(preferred_voice_id)
    voice_id = str(voice_info["voice_id"])

    # Determine output_format permitted by account tier cleanly (Pro+ unlocks raw PCM; others use high-bitrate MP3)
    preferred_fmt = (
        "pcm_44100"
        if any(t in tier for t in ("pro", "scale", "enterprise", "business", "independent"))
        else "mp3_44100_128"
    )

    prepared: list[dict[str, Any]] = []
    uncached_chars = 0
    for ch in chapters:
        speech_text, ranges = prepare_tts_speech_and_ranges(ch["cues"])
        ch_hash = compute_chapter_hash(ch["id"], speech_text, voice_id, model_id, settings)
        wav_path = narration_dir / ch["filename"]
        cached_entry = cache.get(ch["id"])
        is_cached = (
            bool(cached_entry)
            and cached_entry.get("hash") == ch_hash
            and wav_path.is_file()
            and wav_path.stat().st_size > 4096
        )
        if not is_cached:
            uncached_chars += len(speech_text)
        prepared.append(
            {
                "spec": ch,
                "speech_text": speech_text,
                "ranges": ranges,
                "hash": ch_hash,
                "wav_path": wav_path,
                "cached_entry": cached_entry if is_cached else None,
            }
        )

    if uncached_chars > 0 and char_limit > 0 and uncached_chars > remaining_credits:
        raise RuntimeError(
            f"BLOCKED — CREDITS REQUIRED: {uncached_chars} characters needed for uncached chapters, "
            f"only {remaining_credits} credits remaining on tier '{tier}'."
        )

    chars_spent = 0
    for idx, item in enumerate(prepared):
        ch = item["spec"]
        if item["cached_entry"]:
            continue

        prev_speech = prepared[idx - 1]["speech_text"] if idx > 0 else None
        next_speech = prepared[idx + 1]["speech_text"] if idx + 1 < len(prepared) else None

        try:
            resp = client.synthesize_with_timestamps(
                voice_id=voice_id,
                model_id=model_id,
                text=item["speech_text"],
                output_format=preferred_fmt,
                previous_text=prev_speech,
                next_text=next_speech,
                voice_settings=settings,
            )
        except RuntimeError as exc:
            if preferred_fmt != "mp3_44100_128" and ("403" in str(exc) or "output_format" in str(exc)):
                preferred_fmt = "mp3_44100_128"
                resp = client.synthesize_with_timestamps(
                    voice_id=voice_id,
                    model_id=model_id,
                    text=item["speech_text"],
                    output_format="mp3_44100_128",
                    previous_text=prev_speech,
                    next_text=next_speech,
                    voice_settings=settings,
                )
            else:
                raise

        audio_bytes = base64.b64decode(resp["audio_base64"])
        raw_tmp = item["wav_path"].with_suffix(".raw_dl.mp3" if preferred_fmt.startswith("mp3") else ".raw_dl.pcm")
        raw_tmp.write_bytes(audio_bytes)
        try:
            in_args = (
                ["-f", "s16le", "-ar", "44100", "-ac", "1", "-i", str(raw_tmp)]
                if preferred_fmt.startswith("pcm")
                else ["-i", str(raw_tmp)]
            )
            conv_res = subprocess.run(
                [
                    str(ffmpeg_path),
                    "-y",
                    *in_args,
                    "-ar",
                    "48000",
                    "-ac",
                    "1",
                    "-c:a",
                    "pcm_s24le",
                    str(item["wav_path"]),
                ],
                capture_output=True,
                text=True,
            )
            if conv_res.returncode != 0:
                raise RuntimeError(f"FFmpeg WAV conversion failed for {ch['id']}:\n{conv_res.stderr}")
        finally:
            if raw_tmp.exists():
                raw_tmp.unlink()

        alignment = resp.get("alignment") or resp.get("normalized_alignment")
        cache[ch["id"]] = {
            "hash": item["hash"],
            "voice_id": voice_id,
            "voice_name": voice_info["name"],
            "model_id": model_id,
            "filename": ch["filename"],
            "alignment": alignment,
            "characters": len(item["speech_text"]),
        }
        cache_file.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        chars_spent += len(item["speech_text"])

    narrator_profile = {
        "provider": "ElevenLabs",
        "voice": voice_info,
        "model": {"model_id": model_id, "name": model_info.get("name", model_id)},
        "voice_settings": settings,
        "tier": tier,
        "characters_spent_this_run": chars_spent,
        "remaining_credits_estimate": max(0, remaining_credits - chars_spent) if char_limit else None,
    }
    (narration_dir / "narrator_profile.json").write_text(
        json.dumps(narrator_profile, indent=2), encoding="utf-8"
    )
    return narrator_profile
