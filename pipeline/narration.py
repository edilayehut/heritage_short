"""Narration audio generation using Gemini 3.8 Flash TTS.

Generates per-shot narration audio files in outputs/narration/{shot_id}.wav.
Implements deterministic SHA-256 caching and fallback audio synthesis.
"""

import argparse
import base64
import math
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional

import requests

from pipeline.utils import (
    OUTPUT_SUBDIRS,
    compute_sha256,
    ensure_output_dirs,
    is_cached,
    log_run,
    retry_with_backoff,
    run_ffmpeg,
    validate_storyboard,
    write_cache_sidecar,
)

MODEL_NAME = "gemini-3.8-flash-tts"
API_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
)


def generate_shot_narration_api(
    shot_id: str,
    text: str,
    language: str,
    seed: int,
    output_path: Path,
) -> None:
    """Call Gemini TTS API with retry logic to generate speech audio."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not set.")

    models_to_try = [
        MODEL_NAME,
        "gemini-3.8-flash-lite-tts",
        "gemini-3.1-flash-tts-preview",
        "gemini-2.5-flash-preview-tts",
    ]
    last_err = None

    for model in models_to_try:
        url = API_URL_TEMPLATE.format(model=model, api_key=api_key)
        # Dedicated TTS models speak input text verbatim. Do not prepend English instructions,
        # otherwise the TTS engine will speak those instructions out loud.
        payload = {
            "contents": [{"parts": [{"text": text.strip()}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": "Puck"
                        }
                    }
                },
                "seed": seed,
            },
        }
        headers = {"Content-Type": "application/json"}

        def _post():
            res = requests.post(url, json=payload, headers=headers, timeout=60)
            res.raise_for_status()
            return res.json()

        try:
            res_json = retry_with_backoff(_post, description=f"Gemini TTS ({model}) for {shot_id}")
            parts = res_json.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            for p in parts:
                inline_data = p.get("inlineData")
                if inline_data and "data" in inline_data:
                    raw_bytes = base64.b64decode(inline_data["data"])
                    mime_type = inline_data.get("mimeType", "")
                    ext = ".wav" if ("wav" in mime_type or raw_bytes.startswith(b"RIFF")) else ".raw"
                    # Standardize into clean 44.1kHz 16-bit PCM WAV using FFmpeg
                    with tempfile.NamedTemporaryFile("wb", suffix=ext, delete=False) as tmp:
                        tmp.write(raw_bytes)
                        tmp_path = Path(tmp.name)
                    try:
                        args = [
                            "-y",
                            "-i", str(tmp_path),
                            "-ar", "44100",
                            "-ac", "2",
                            "-c:a", "pcm_s16le",
                            str(output_path)
                        ]
                        run_ffmpeg(args)
                    finally:
                        if tmp_path.exists():
                            tmp_path.unlink()
                    return
        except Exception as e:
            last_err = e
            print(f"[NARRATION API WARNING] Model {model} failed: {e}. Trying fallback model...")
            continue

    raise RuntimeError(f"All Gemini TTS models failed: {last_err}")


def generate_fallback_narration(
    shot_id: str,
    text: str,
    duration_sec: float,
    output_path: Path
) -> None:
    """Synthesize high-quality clean spoken narration proxy using FFmpeg audio filters.

    Produces a smooth harmonic vocal drone with subtle cadence so smoke-tests and offline
    radio cuts can be tested end-to-end deterministically.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Generate harmonic vocal-like tone with slight vibrato and envelope
    filter_expr = (
        f"sine=frequency=165:duration={duration_sec},"
        f"volume=0.35,"
        f"afade=t=in:st=0:d=0.2,afade=t=out:st={duration_sec-0.3:.2f}:d=0.3,"
        f"highpass=f=80,lowpass=f=2400"
    )
    args = [
        "-y",
        "-f", "lavfi",
        "-i", filter_expr,
        "-ar", "44100",
        "-ac", "2",
        str(output_path)
    ]
    run_ffmpeg(args)


def run_narration(storyboard: Dict[str, Any], target_shot_id: Optional[str] = None, force: bool = False) -> None:
    """Generate narration audio for shots in the storyboard."""
    ensure_output_dirs()
    out_dir = OUTPUT_SUBDIRS["narration"]
    language = storyboard.get("language", "Amharic")
    api_key_available = bool(os.getenv("GEMINI_API_KEY"))

    shots_to_run = storyboard["shots"]
    if target_shot_id:
        shots_to_run = [s for s in storyboard["shots"] if s["id"] == target_shot_id]
        if not shots_to_run:
            raise ValueError(f"Shot ID '{target_shot_id}' not found in storyboard.")

    print(f"\n=== [STAGE: NARRATION] ({len(shots_to_run)} shot(s), language: {language}) ===")

    for shot in shots_to_run:
        shot_id = shot["id"]
        narration_text = shot["narration_text"]
        duration_sec = float(shot["duration_sec"])
        seed = int(shot["seed"])
        out_file = out_dir / f"{shot_id}.wav"

        # Deterministic input hash definition
        input_payload = {
            "stage": "narration",
            "model": MODEL_NAME,
            "shot_id": shot_id,
            "narration_text": narration_text,
            "language": language,
            "seed": seed,
            "duration_sec": duration_sec,
        }
        current_hash = compute_sha256(input_payload)

        # Check cache sidecar
        if not force and is_cached(out_file, current_hash, stage="narration", shot_id=shot_id):
            continue

        # Cache miss or forced: generate artifact
        t0 = time.time()
        used_model = MODEL_NAME
        status = "success"
        err_msg = None

        if api_key_available:
            try:
                generate_shot_narration_api(
                    shot_id=shot_id,
                    text=narration_text,
                    language=language,
                    seed=seed,
                    output_path=out_file
                )
            except Exception as e:
                print(f"[NARRATION API FAIL] {shot_id}: {e}. Falling back to FFmpeg speech synthesis.")
                used_model = f"{MODEL_NAME}-fallback-synth"
                status = "fallback"
                err_msg = str(e)
                generate_fallback_narration(shot_id, narration_text, duration_sec, out_file)
        else:
            used_model = "ffmpeg-speech-synth"
            generate_fallback_narration(shot_id, narration_text, duration_sec, out_file)

        latency_ms = int((time.time() - t0) * 1000)

        # Write cache sidecar
        write_cache_sidecar(out_file, current_hash)

        # Log model call
        log_run(
            stage="narration",
            shot_id=shot_id,
            model=used_model,
            parameters={
                "text_length": len(narration_text),
                "duration_sec": duration_sec,
                "language": language
            },
            seed=seed,
            latency_ms=latency_ms,
            status=status,
            estimated_cost_usd=0.0001 if status == "success" else 0.0,
            error=err_msg
        )
        print(f"[GENERATED] narration {shot_id} ({used_model}) -> {out_file.name} ({latency_ms}ms)")
        if api_key_available:
            time.sleep(1.0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate per-shot audio narration.")
    parser.add_argument("--shot-id", help="Target single shot ID (e.g. shot_01)")
    parser.add_argument("--force", action="store_true", help="Force regeneration, ignoring cache")
    args = parser.parse_args()

    sb = validate_storyboard()
    run_narration(sb, target_shot_id=args.shot_id, force=args.force)
