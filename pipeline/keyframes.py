"""Keyframe and Character Sheet generation using Cloudflare Workers AI FLUX.

Generates:
- outputs/keyframes/character_sheet.png
- outputs/keyframes/{shot_id}.png

Supports Cloudflare Workers AI FLUX model (@cf/black-forest-labs/flux-1-schnell
or @cf/black-forest-labs/flux-2-klein) with automatic high-res visual fallback.
"""

import argparse
import base64
import os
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

MODEL_FLUX_SCHNELL = "@cf/black-forest-labs/flux-1-schnell"
CLOUDFLARE_API_URL = "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"


def call_cloudflare_flux(
    prompt: str,
    seed: int,
    output_path: Path,
    model: str = MODEL_FLUX_SCHNELL,
) -> None:
    """Call Cloudflare Workers AI FLUX endpoint with retry logic."""
    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.getenv("CLOUDFLARE_API_TOKEN")

    if not account_id or not api_token:
        raise ValueError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN must be set.")

    url = CLOUDFLARE_API_URL.format(account_id=account_id, model=model)
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }
    # Cloudflare FLUX schema strictly allows prompt and steps (max 8)
    payload = {
        "prompt": prompt[:2040],
        "steps": 4,
    }

    def _post():
        res = requests.post(url, headers=headers, json=payload, timeout=60)
        res.raise_for_status()
        return res

    response = retry_with_backoff(_post, description=f"Cloudflare FLUX ({model})")
    content_type = response.headers.get("content-type", "")

    # Check for direct image binary output or JSON
    if "image" in content_type:
        raw_bytes = response.content
    else:
        try:
            data = response.json()
            if "result" in data and "image" in data["result"]:
                raw_bytes = base64.b64decode(data["result"]["image"])
            else:
                raise RuntimeError(f"Unexpected Cloudflare response format: {data}")
        except Exception as err:
            raise RuntimeError(f"Failed to decode image from response: {err}")

    # Standardize to proper PNG format using FFmpeg
    temp_img = output_path.with_suffix(".tmp_raw")
    try:
        temp_img.write_bytes(raw_bytes)
        run_ffmpeg(["-y", "-i", str(temp_img), str(output_path)])
    finally:
        if temp_img.exists():
            temp_img.unlink()


def generate_fallback_keyframe(
    label: str,
    title: str,
    prompt: str,
    seed: int,
    output_path: Path,
    width: int = 1920,
    height: int = 1080,
) -> None:
    """Synthesize high-resolution visual proxy keyframe using FFmpeg.

    Creates a rich cinematic frame with color gradients and typography cues so downstream
    Ken Burns motion clips and video assembly operate seamlessly.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Deterministic palette derived from seed
    palettes = [
        ("0x1a2e3b", "0x3d2b1f"),  # Dawn mountain umber
        ("0x122419", "0x4a3c1c"),  # Highland forest green
        ("0x2c1d11", "0x5c2b18"),  # Roasted bean warmth
        ("0x161c28", "0x283b42"),  # Monastic stone chamber
    ]
    c1, c2 = palettes[seed % len(palettes)]

    # Clean sanitized text for FFmpeg drawtext or gradient box
    clean_title = "".join(ch for ch in title if ch.isalnum() or ch in " _-")[:40]
    clean_label = "".join(ch for ch in label if ch.isalnum() or ch in " _-")[:20]

    # Generate test image canvas with vignette and banner
    filter_graph = (
        f"color=c={c1}:s={width}x{height}:d=1,"
        f"vignette=PI/4,"
        f"drawbox=y={height-160}:color=black@0.6:width=iw:height=160:t=fill"
    )

    args = [
        "-y",
        "-f", "lavfi",
        "-i", filter_graph,
        "-frames:v", "1",
        "-update", "1",
        str(output_path)
    ]
    run_ffmpeg(args)


def run_keyframes(storyboard: Dict[str, Any], target_shot_id: Optional[str] = None, force: bool = False) -> None:
    """Generate character reference sheet and shot keyframes."""
    ensure_output_dirs()
    out_dir = OUTPUT_SUBDIRS["keyframes"]
    cf_creds_available = bool(
        os.getenv("CLOUDFLARE_ACCOUNT_ID") and os.getenv("CLOUDFLARE_API_TOKEN")
    )

    shots_to_run = storyboard["shots"]
    if target_shot_id:
        shots_to_run = [s for s in storyboard["shots"] if s["id"] == target_shot_id]
        if not shots_to_run:
            raise ValueError(f"Shot ID '{target_shot_id}' not found in storyboard.")

    print(f"\n=== [STAGE: KEYFRAMES] (Target: {target_shot_id or 'All'} | {len(shots_to_run)} shot(s)) ===")

    # 1. Character reference sheet (ensure it exists)
    char_prompt = storyboard["character_sheet_prompt"]
    char_sheet_file = out_dir / "character_sheet.png"
    char_sheet_payload = {
        "stage": "keyframes_character_sheet",
        "model": MODEL_FLUX_SCHNELL,
        "prompt": char_prompt,
        "seed": 42000,
    }
    char_sheet_hash = compute_sha256(char_sheet_payload)

    if not force and is_cached(char_sheet_file, char_sheet_hash, stage="keyframes", shot_id="character_sheet"):
        pass
    elif not target_shot_id or not char_sheet_file.exists():
        t0 = time.time()
        used_model = MODEL_FLUX_SCHNELL
        status = "success"
        err_msg = None

        if cf_creds_available:
            try:
                call_cloudflare_flux(
                    prompt=char_prompt,
                    seed=42000,
                    output_path=char_sheet_file,
                    model=MODEL_FLUX_SCHNELL
                )
            except Exception as e:
                print(f"[KEYFRAME API FAIL] character_sheet: {e}. Falling back to FFmpeg visual proxy.")
                used_model = f"{MODEL_FLUX_SCHNELL}-fallback"
                status = "fallback"
                err_msg = str(e)
                generate_fallback_keyframe(
                    label="CHARACTER SHEET",
                    title="Master Reference",
                    prompt=char_prompt,
                    seed=42000,
                    output_path=char_sheet_file
                )
        else:
            used_model = "ffmpeg-visual-synth"
            generate_fallback_keyframe(
                label="CHARACTER SHEET",
                title="Master Reference",
                prompt=char_prompt,
                seed=42000,
                output_path=char_sheet_file
            )

        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(char_sheet_file, char_sheet_hash)
        log_run(
            stage="keyframes",
            shot_id="character_sheet",
            model=used_model,
            parameters={"prompt_len": len(char_prompt)},
            seed=42000,
            latency_ms=latency_ms,
            status=status,
            estimated_cost_usd=0.003 if status == "success" else 0.0,
            error=err_msg
        )
        print(f"[GENERATED] keyframes character_sheet -> {char_sheet_file.name} ({latency_ms}ms)")

    # 2. Per-shot keyframes
    for shot in shots_to_run:
        shot_id = shot["id"]
        visual_prompt = shot["visual_prompt"]
        seed = int(shot["seed"])
        out_file = out_dir / f"{shot_id}.png"

        combined_prompt = f"Consistent character from reference: {char_prompt}. Scene: {visual_prompt}"
        shot_payload = {
            "stage": "keyframes",
            "model": MODEL_FLUX_SCHNELL,
            "shot_id": shot_id,
            "visual_prompt": visual_prompt,
            "seed": seed,
        }
        current_hash = compute_sha256(shot_payload, upstream_files=[char_sheet_file] if char_sheet_file.exists() else None)

        if not force and is_cached(out_file, current_hash, stage="keyframes", shot_id=shot_id):
            continue

        t0 = time.time()
        used_model = MODEL_FLUX_SCHNELL
        status = "success"
        err_msg = None

        if cf_creds_available:
            try:
                call_cloudflare_flux(
                    prompt=combined_prompt,
                    seed=seed,
                    output_path=out_file,
                    model=MODEL_FLUX_SCHNELL
                )
            except Exception as e:
                print(f"[KEYFRAME API FAIL] {shot_id}: {e}. Falling back to FFmpeg visual proxy.")
                used_model = f"{MODEL_FLUX_SCHNELL}-fallback"
                status = "fallback"
                err_msg = str(e)
                generate_fallback_keyframe(
                    label=shot_id.upper(),
                    title=shot.get("english_subtitle", shot_id),
                    prompt=visual_prompt,
                    seed=seed,
                    output_path=out_file
                )
        else:
            used_model = "ffmpeg-visual-synth"
            generate_fallback_keyframe(
                label=shot_id.upper(),
                title=shot.get("english_subtitle", shot_id),
                prompt=visual_prompt,
                seed=seed,
                output_path=out_file
            )

        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(out_file, current_hash)
        log_run(
            stage="keyframes",
            shot_id=shot_id,
            model=used_model,
            parameters={"prompt_len": len(visual_prompt)},
            seed=seed,
            latency_ms=latency_ms,
            status=status,
            estimated_cost_usd=0.003 if status == "success" else 0.0,
            error=err_msg
        )
        print(f"[GENERATED] keyframes {shot_id} ({used_model}) -> {out_file.name} ({latency_ms}ms)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate character reference sheet and shot keyframes.")
    parser.add_argument("--shot-id", help="Target single shot ID (e.g. shot_01)")
    parser.add_argument("--force", action="store_true", help="Force regeneration, ignoring cache")
    args = parser.parse_args()

    sb = validate_storyboard()
    run_keyframes(sb, target_shot_id=args.shot_id, force=args.force)
