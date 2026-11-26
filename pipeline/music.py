"""Music track processor and ambient acoustic synthesizer.

Ingests:
- outputs/music_raw/* (generated via ACE-Step 1.5)
- Automatically synthesizes rich ambient Ethiopian highland tone proxy via FFmpeg if missing.

Outputs:
- outputs/music_raw/ambient_fallback.wav
- outputs/final/music_track.wav
"""

import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from pipeline.utils import (
    OUTPUT_SUBDIRS,
    compute_file_sha256,
    compute_sha256,
    ensure_output_dirs,
    is_cached,
    log_run,
    run_ffmpeg,
    validate_storyboard,
    write_cache_sidecar,
)

MODEL_ACE_STEP = "ace-step-1.5"
MODEL_FFMPEG_MUSIC = "ffmpeg-ambient-synth"


def find_raw_music_candidate(music_raw_dir: Path) -> Optional[Path]:
    """Check for candidate audio files in outputs/music_raw/.
    
    Prefers 'selected_score.*' if explicitly designated, otherwise picks the first
    candidate audio file (e.g. candidate_01.wav).
    """
    if not music_raw_dir.is_dir():
        return None
    valid_exts = {".wav", ".mp3", ".flac", ".ogg", ".m4a"}

    # 1. Prefer explicit user selection: selected_score.*
    for ext in valid_exts:
        selected = music_raw_dir / f"selected_score{ext}"
        if selected.is_file():
            return selected

    # 2. Pick the first available candidate file (e.g., candidate_01.wav)
    candidates = sorted([
        item for item in music_raw_dir.iterdir()
        if item.is_file() and item.suffix.lower() in valid_exts and not item.name.startswith("ambient_fallback")
    ])
    if candidates:
        return candidates[0]

    return None


def synthesize_ambient_music(duration_sec: float, output_path: Path) -> None:
    """Synthesize rich contemplative Ethiopian highland modal ambient music proxy using FFmpeg."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Layered acoustic harmonic drone (D-A-D-F# modal drone evoking highland krar)
    filter_graph = (
        "sine=frequency=146.83:duration={dur}[d3];"   # D3 fundamental
        "sine=frequency=220.00:duration={dur}[a3];"   # A3 perfect fifth
        "sine=frequency=293.66:duration={dur}[d4];"   # D4 octave
        "sine=frequency=369.99:duration={dur}[f4];"   # F#4 major third
        "[d3]volume=0.35[v0];"
        "[a3]volume=0.25[v1];"
        "[d4]volume=0.20[v2];"
        "[f4]volume=0.15[v3];"
        "[v0][v1][v2][v3]amix=inputs=4:dropout_transition=3,"
        "lowpass=f=1600,"
        "afade=t=in:st=0:d=2.0,"
        "afade=t=out:st={fade_start}:d=3.0"
    ).format(dur=duration_sec, fade_start=max(0, duration_sec - 3.0))

    args = [
        "-y",
        "-f", "lavfi",
        "-i", filter_graph,
        "-ar", "44100",
        "-ac", "2",
        str(output_path)
    ]
    run_ffmpeg(args)


def process_music_track(raw_path: Path, target_duration_sec: float, output_path: Path) -> None:
    """Loop or trim raw music to target duration with smooth fades."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fade_start = max(0, target_duration_sec - 3.0)
    args = [
        "-y",
        "-stream_loop", "-1",
        "-i", str(raw_path),
        "-t", f"{target_duration_sec:.2f}",
        "-af", f"afade=t=in:st=0:d=1.5,afade=t=out:st={fade_start:.2f}:d=3.0",
        "-ar", "44100",
        "-ac", "2",
        str(output_path)
    ]
    run_ffmpeg(args)


def run_music(storyboard: Dict[str, Any], extra_tail_sec: float = 3.0, custom_total_duration: Optional[float] = None) -> Path:
    """Ensure background music track exists and matches total film duration."""
    ensure_output_dirs()
    music_raw_dir = OUTPUT_SUBDIRS["music_raw"]
    final_dir = OUTPUT_SUBDIRS["final"]

    shots = storyboard["shots"]
    base_duration = custom_total_duration if custom_total_duration is not None else sum(float(s["duration_sec"]) for s in shots)
    total_music_duration = base_duration + extra_tail_sec
    music_cue = storyboard.get("music_cue", "Acoustic highland theme")

    output_music_path = final_dir / "music_track.wav"
    raw_candidate = find_raw_music_candidate(music_raw_dir)

    upstream_files: List[Path] = [raw_candidate] if raw_candidate else []
    input_payload = {
        "stage": "music",
        "music_cue": music_cue,
        "total_duration_sec": total_music_duration,
        "source": "raw" if raw_candidate else "synth",
    }
    current_hash = compute_sha256(input_payload, upstream_files=upstream_files)

    if is_cached(output_music_path, current_hash, stage="music", shot_id="bgm"):
        return output_music_path

    t0 = time.time()
    if raw_candidate:
        used_model = MODEL_ACE_STEP
        status = "ingested_raw"
        process_music_track(raw_candidate, total_music_duration, output_music_path)
    else:
        used_model = MODEL_FFMPEG_MUSIC
        status = "synth_ambient_fallback"
        fallback_path = music_raw_dir / "ambient_fallback.wav"
        synthesize_ambient_music(total_music_duration, fallback_path)
        process_music_track(fallback_path, total_music_duration, output_music_path)

    latency_ms = int((time.time() - t0) * 1000)
    write_cache_sidecar(output_music_path, current_hash)
    log_run(
        stage="music",
        shot_id="bgm",
        model=used_model,
        parameters={
            "duration_sec": total_music_duration,
            "music_cue": music_cue,
            "source": status
        },
        seed=108,
        latency_ms=latency_ms,
        status=status,
        estimated_cost_usd=0.0
    )
    print(f"[GENERATED] music bgm ({used_model}) -> {output_music_path.name} ({latency_ms}ms)")
    return output_music_path


if __name__ == "__main__":
    sb = validate_storyboard()
    run_music(sb)
