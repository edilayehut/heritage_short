"""Shot video processor with Wan 2.2 TI2V-5B ingestion and Ken Burns fallback.

Ingests:
- outputs/video_raw/{shot_id}.mp4 (from Wan 2.2 TI2V-5B on Kaggle)
- Falls back to FFmpeg Ken Burns animation from outputs/keyframes/{shot_id}.png

Outputs:
- outputs/shots/{shot_id}.mp4
"""

import shutil
import time
from pathlib import Path
from typing import Any, Dict

from pipeline.utils import (
    OUTPUT_SUBDIRS,
    compute_sha256,
    ensure_output_dirs,
    is_cached,
    log_run,
    run_ffmpeg,
    validate_storyboard,
    write_cache_sidecar,
)

MODEL_WAN = "wan-2.2-ti2v-5b"
MODEL_KEN_BURNS = "ffmpeg-ken-burns"


def generate_ken_burns_shot(
    keyframe_path: Path,
    camera_motion: str,
    duration_sec: float,
    output_path: Path,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
) -> None:
    """Generate smooth sub-pixel anti-jitter Ken Burns pan/zoom animation using FFmpeg.
    
    Upscales source frame to 4K (3840x3840) before zoompan with upper-third headroom bias
    to prevent cropping characters' heads/faces, applies gentle sub-pixel trajectory math (z=1.00..1.06),
    downscales back to 1080p via bicubic filter, and applies subtle warm Ethiopian film grading.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    total_frames = max(1, int(duration_sec * fps))
    delta_zoom = 0.06
    step_zoom = delta_zoom / max(1, total_frames)

    # Motion equation configurations in 4K coordinate space with upper-third headroom bias
    if camera_motion == "zoom_in":
        z_expr = f"min(1.00+{step_zoom:.6f}*on,1.06)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "0.38*(ih-ih/zoom)"
    elif camera_motion == "zoom_out":
        z_expr = f"max(1.06-{step_zoom:.6f}*on,1.00)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "0.38*(ih-ih/zoom)"
    elif camera_motion == "pan_left":
        z_expr = "1.04"
        x_expr = f"(iw-iw/zoom)*(1.0-on/{total_frames})"
        y_expr = "0.38*(ih-ih/zoom)"
    elif camera_motion == "pan_right":
        z_expr = "1.04"
        x_expr = f"(iw-iw/zoom)*(on/{total_frames})"
        y_expr = "0.38*(ih-ih/zoom)"
    else:
        # Default gentle breathing drift
        z_expr = f"min(1.00+{step_zoom*0.5:.6f}*on,1.04)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "0.38*(ih-ih/zoom)"

    # Filter graph: 4K upscale -> headroom-biased crop (0.35 vertical offset) -> sub-pixel zoompan -> bicubic 1080p downscale -> warm filmic grading
    vf = (
        "scale=3840:3840,crop=3840:2160:(in_w-out_w)/2:0.35*(in_h-out_h),"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={total_frames}:s=3840x2160:fps={fps},"
        f"scale={width}:{height}:flags=bicubic,"
        "eq=contrast=1.03:saturation=1.04,setsar=1"
    )

    args = [
        "-y",
        "-loop", "1",
        "-i", str(keyframe_path),
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "fast",
        "-t", f"{duration_sec:.2f}",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        str(output_path)
    ]
    run_ffmpeg(args)


def generate_layered_9x16_shot(
    keyframe_path: Path,
    camera_motion: str,
    duration_sec: float,
    output_path: Path,
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
) -> None:
    """Generate native 9:16 (1080x1920) shot directly from 1024x1024 keyframe.
    
    Uses cinematic layered composition:
    - Softly blurred, dimmed full-bleed background (boxblur=25:5, eq=brightness=-0.18)
    - Full-width 1080x1080 animated shot (z=1.00..1.05) centered vertically (y=420..1500)
    - Preserves 100% of characters in frame on mobile while filling the 1080x1920 viewport.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    total_frames = max(1, int(duration_sec * fps))
    delta_zoom = 0.05
    step_zoom = delta_zoom / max(1, total_frames)

    if camera_motion == "zoom_in":
        z_expr = f"min(1.00+{step_zoom:.6f}*on,1.05)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera_motion == "zoom_out":
        z_expr = f"max(1.05-{step_zoom:.6f}*on,1.00)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera_motion == "pan_left":
        z_expr = "1.03"
        x_expr = f"(iw-iw/zoom)*(1.0-on/{total_frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    elif camera_motion == "pan_right":
        z_expr = "1.03"
        x_expr = f"(iw-iw/zoom)*(on/{total_frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        z_expr = f"min(1.00+{step_zoom*0.5:.6f}*on,1.03)"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    filter_complex = (
        "[0:v]split[bg_in][fg_in];"
        "[bg_in]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:5,eq=brightness=-0.18[bg];"
        f"[fg_in]scale=2160:2160,zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s=1080x1080:fps={fps},setsar=1[fg];"
        "[bg][fg]overlay=0:420,setsar=1,format=yuv420p[outv]"
    )

    args = [
        "-y",
        "-loop", "1",
        "-i", str(keyframe_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-c:v", "libx264",
        "-preset", "fast",
        "-t", f"{duration_sec:.2f}",
        "-pix_fmt", "yuv420p",
        "-r", str(fps),
        str(output_path)
    ]
    run_ffmpeg(args)


def process_raw_video(raw_path: Path, duration_sec: float, output_path: Path) -> None:
    """Standardize raw Wan 2.2 video clip to match storyboard duration and 1080p formatting.
    
    Loops or trims the input video cleanly if duration_sec differs from raw clip duration.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    vf = "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1"
    args = [
        "-y",
        "-stream_loop", "-1",
        "-i", str(raw_path),
        "-vf", vf,
        "-c:v", "libx264",
        "-t", f"{duration_sec:.2f}",
        "-pix_fmt", "yuv420p",
        "-r", "25",
        str(output_path)
    ]
    run_ffmpeg(args)


def run_shots(storyboard: Dict[str, Any]) -> None:
    """Process or synthesize video clips for every shot in the storyboard."""
    ensure_output_dirs()
    video_raw_dir = OUTPUT_SUBDIRS["video_raw"]
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]
    shots_dir = OUTPUT_SUBDIRS["shots"]

    print(f"\n=== [STAGE: SHOTS] ({len(storyboard['shots'])} shots) ===")

    for shot in storyboard["shots"]:
        shot_id = shot["id"]
        camera_motion = shot["camera_motion"]
        duration_sec = float(shot["duration_sec"])
        seed = int(shot["seed"])
        motion_prompt = shot["motion_prompt"]

        raw_video_file = video_raw_dir / f"{shot_id}.mp4"
        keyframe_file = keyframes_dir / f"{shot_id}.png"
        out_shot_file = shots_dir / f"{shot_id}.mp4"

        # Determine source
        raw_available = raw_video_file.is_file()
        upstream_files = [raw_video_file] if raw_available else [keyframe_file]
        keyframe_hash_file = keyframe_file.with_name(f"{keyframe_file.name}.hash")
        if keyframe_hash_file.is_file():
            upstream_files.append(keyframe_hash_file)

        input_payload = {
            "stage": "shots",
            "shot_id": shot_id,
            "duration_sec": duration_sec,
            "camera_motion": camera_motion,
            "motion_prompt": motion_prompt,
            "seed": seed,
            "source": "video_raw" if raw_available else "ken_burns",
        }
        current_hash = compute_sha256(input_payload, upstream_files=upstream_files)

        if is_cached(out_shot_file, current_hash, stage="shots", shot_id=shot_id):
            continue

        t0 = time.time()
        if raw_available:
            used_model = MODEL_WAN
            status = "ingested_raw"
            process_raw_video(raw_video_file, duration_sec, out_shot_file)
        else:
            if not keyframe_file.is_file():
                raise FileNotFoundError(
                    f"Cannot produce shot {shot_id}: keyframe {keyframe_file} does not exist. "
                    f"Run 'make keyframes' first."
                )
            used_model = MODEL_KEN_BURNS
            status = "fallback_ken_burns"
            generate_ken_burns_shot(
                keyframe_path=keyframe_file,
                camera_motion=camera_motion,
                duration_sec=duration_sec,
                output_path=out_shot_file
            )

        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(out_shot_file, current_hash)
        log_run(
            stage="shots",
            shot_id=shot_id,
            model=used_model,
            parameters={
                "camera_motion": camera_motion,
                "duration_sec": duration_sec,
                "source": "video_raw" if raw_available else "ken_burns"
            },
            seed=seed,
            latency_ms=latency_ms,
            status=status,
            estimated_cost_usd=0.0,
        )
        print(f"[GENERATED] shots {shot_id} ({used_model}, {camera_motion}) -> {out_shot_file.name} ({latency_ms}ms)")


if __name__ == "__main__":
    sb = validate_storyboard()
    run_shots(sb)
