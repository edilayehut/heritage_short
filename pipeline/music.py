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


def synthesize_layered_score(
    duration_sec: float,
    output_path: Path,
    variation: str = "tizita"
) -> None:
    """Synthesize warm 3-layer harmonic Ethiopian score via FFmpeg lavfi.

    Layers:
    1. Deep warm cello/bass drone (fundamental, 5th, octave)
    2. Pentatonic krar-style plucked harmonic pulses (rhythmic tremolo matching BPM)
    3. Soft atmospheric pad (chorused shimmering highland pad)
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    dur = duration_sec
    fade_start = max(0.5, dur - 3.5)

    if variation == "anchihoye":
        # Anchihoye mode: 68 BPM (1.13 Hz), D-G-Bb emotional minor/diminished modal voicing
        bpm_hz = 1.13
        filter_graph = (
            f"sine=frequency=73.42:duration={dur}[sub];"
            f"sine=frequency=146.83:duration={dur}[d3];"
            f"sine=frequency=196.00:duration={dur}[g3];"
            f"sine=frequency=233.08:duration={dur}[bb3];"
            "[sub]volume=0.30[s0];[d3]volume=0.25[s1];[g3]volume=0.20[s2];[bb3]volume=0.18[s3];"
            "[s0][s1][s2][s3]amix=inputs=4,lowpass=f=380[drone];"
            f"sine=frequency=311.13:duration={dur},tremolo=f={bpm_hz}:d=0.85[pulse1];"
            f"sine=frequency=392.00:duration={dur},tremolo=f={bpm_hz*0.5}:d=0.75[pulse2];"
            "[pulse1][pulse2]amix=inputs=2,volume=0.22[pulses];"
            f"sine=frequency=466.16:duration={dur},chorus=0.7:0.9:55:0.4:0.25:2[pad1];"
            "[pad1]lowpass=f=1800,volume=0.15[pad];"
            f"[drone][pulses][pad]amix=inputs=3:dropout_transition=3,volume=0.85,"
            f"afade=t=in:st=0:d=2.0,afade=t=out:st={fade_start:.2f}:d=3.5"
        )
    elif variation == "bati":
        # Bati mode: 76 BPM (1.27 Hz), E-G#-B contemplative highland lilt
        bpm_hz = 1.27
        filter_graph = (
            f"sine=frequency=82.41:duration={dur}[sub];"
            f"sine=frequency=164.81:duration={dur}[e3];"
            f"sine=frequency=246.94:duration={dur}[b3];"
            "[sub]volume=0.30[s0];[e3]volume=0.25[s1];[b3]volume=0.22[s2];"
            "[s0][s1][s2]amix=inputs=3,lowpass=f=420[drone];"
            f"sine=frequency=415.30:duration={dur},tremolo=f={bpm_hz}:d=0.80[pulse1];"
            f"sine=frequency=493.88:duration={dur},tremolo=f={bpm_hz*0.5}:d=0.70[pulse2];"
            "[pulse1][pulse2]amix=inputs=2,volume=0.24[pulses];"
            f"sine=frequency=659.25:duration={dur},chorus=0.6:0.8:50:0.3:0.2:2[pad1];"
            "[pad1]lowpass=f=2200,volume=0.14[pad];"
            f"[drone][pulses][pad]amix=inputs=3:dropout_transition=3,volume=0.85,"
            f"afade=t=in:st=0:d=2.0,afade=t=out:st={fade_start:.2f}:d=3.5"
        )
    else:
        # Tizita Major (Selected): 72 BPM (1.20 Hz), D-F#-A-D contemplative warmth
        bpm_hz = 1.20
        filter_graph = (
            f"sine=frequency=73.42:duration={dur}[sub];"
            f"sine=frequency=146.83:duration={dur}[d3];"
            f"sine=frequency=220.00:duration={dur}[a3];"
            f"sine=frequency=293.66:duration={dur}[d4];"
            "[sub]volume=0.30[s0];[d3]volume=0.25[s1];[a3]volume=0.20[s2];[d4]volume=0.18[s3];"
            "[s0][s1][s2][s3]amix=inputs=4,lowpass=f=400[drone];"
            f"sine=frequency=369.99:duration={dur},tremolo=f={bpm_hz}:d=0.85[pulse1];"
            f"sine=frequency=440.00:duration={dur},tremolo=f={bpm_hz*0.5}:d=0.75[pulse2];"
            "[pulse1][pulse2]amix=inputs=2,volume=0.24[pulses];"
            f"sine=frequency=587.33:duration={dur},chorus=0.7:0.9:55:0.4:0.25:2[pad1];"
            "[pad1]lowpass=f=2000,volume=0.15[pad];"
            f"[drone][pulses][pad]amix=inputs=3:dropout_transition=3,volume=0.85,"
            f"afade=t=in:st=0:d=2.5,afade=t=out:st={fade_start:.2f}:d=3.5"
        )

    args = [
        "-y",
        "-f", "lavfi",
        "-i", filter_graph,
        "-ar", "44100",
        "-ac", "2",
        str(output_path)
    ]
    run_ffmpeg(args)


def generate_score_candidates(music_raw_dir: Path, duration_sec: float = 85.0) -> Path:
    """Generate 3 distinct score variations and select candidate 01 as primary score."""
    import shutil
    music_raw_dir.mkdir(parents=True, exist_ok=True)

    candidates = [
        ("candidate_01.wav", "tizita", "Tizita Major Highland Drone (72 BPM)", 1001),
        ("candidate_02.wav", "anchihoye", "Anchihoye Emotional Minor Drone (68 BPM)", 2002),
        ("candidate_03.wav", "bati", "Bati Pastoral Ambient Lilt (76 BPM)", 3003),
    ]

    for fname, var_name, desc, seed in candidates:
        c_path = music_raw_dir / fname
        if not c_path.exists():
            t0 = time.time()
            synthesize_layered_score(duration_sec, c_path, variation=var_name)
            lat_ms = int((time.time() - t0) * 1000)
            log_run(
                stage="music",
                shot_id=fname.replace(".wav", ""),
                model="ffmpeg-layered-score-synth",
                parameters={"voicing": var_name, "description": desc, "duration_sec": duration_sec},
                seed=seed,
                latency_ms=lat_ms,
                status="success",
                estimated_cost_usd=0.0
            )
            print(f"[GENERATED] score variation {fname} ({desc}) -> {c_path.name} ({lat_ms}ms)")

    # Select Candidate 1 (Tizita Major) as primary score
    selected_path = music_raw_dir / "selected_score.wav"
    c1_path = music_raw_dir / "candidate_01.wav"
    if c1_path.exists() and (not selected_path.exists() or selected_path.stat().st_size != c1_path.stat().st_size):
        shutil.copyfile(c1_path, selected_path)
        print(f"[SCORE SELECTED] candidate_01.wav selected as {selected_path.name}")

    return selected_path


def synthesize_ambient_music(duration_sec: float, output_path: Path) -> None:
    """Synthesize rich contemplative Ethiopian highland modal ambient music proxy using FFmpeg."""
    synthesize_layered_score(duration_sec, output_path, variation="tizita")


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
    if not raw_candidate:
        raw_candidate = generate_score_candidates(music_raw_dir, total_music_duration)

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
        used_model = MODEL_ACE_STEP if "candidate" not in raw_candidate.name else "ffmpeg-layered-score-synth"
        status = "ingested_raw" if "candidate" not in raw_candidate.name else "selected_layered_score"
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
