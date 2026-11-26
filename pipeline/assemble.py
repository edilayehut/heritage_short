"""Final Film and Radio Cut Assembly using FFmpeg.

Produces:
1. outputs/final/radio_cut.mp4 (Rapid preview: keyframes + narration + ducked music + subs)
2. outputs/final/film_16x9.mp4 (Full 16:9 film: shots + ducked music + EBU R128 + subtitles + end card)
3. outputs/final/film_9x16.mp4 (Vertical 9:16 film: mobile format + ducked music + EBU R128 + subtitles + end card)

Core specifications enforced:
- Automatic visual shot expansion to match generated audio duration (+ 0.5s breathing room)
- Sidechain music ducking under narration
- EBU R128 loudness normalization (I=-16, TP=-1.5, LRA=11)
- Burned-in English subtitles synchronized with effective shot durations
- 3-second 'Made with AI' end card
- Input-hash caching (.hash sidecar) and timing adjustment logging
"""

import os
import re
import shutil
import sys
import tempfile
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pipeline.music import run_music
from pipeline.shots import generate_ken_burns_shot, process_raw_video
from pipeline.utils import (
    BASE_DIR,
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

BREATHING_ROOM_SEC = 0.5


def format_srt_time(seconds: float) -> str:
    """Format seconds into SRT timestamp HH:MM:SS,mmm."""
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def get_audio_duration_sec(audio_path: Path) -> float:
    """Accurately determine audio duration in seconds using wave module or FFmpeg."""
    if not audio_path.is_file():
        return 0.0
    try:
        with wave.open(str(audio_path), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate > 0:
                return frames / float(rate)
    except Exception:
        pass

    # Fallback to FFmpeg probe
    try:
        res = run_ffmpeg(["-i", str(audio_path)], check=False)
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", res.stderr)
        if match:
            h, m, s = match.groups()
            return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def get_media_duration_sec(media_path: Path) -> float:
    """Determine video/media duration in seconds using FFmpeg."""
    if not media_path.is_file():
        return 0.0
    try:
        res = run_ffmpeg(["-i", str(media_path)], check=False)
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", res.stderr)
        if match:
            h, m, s = match.groups()
            return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def resolve_effective_shot_durations(
    storyboard: Dict[str, Any]
) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    """Calculate effective visual duration for each shot based on narration audio.

    If generated narration audio is longer than storyboard duration_sec, visual
    duration expands to (audio_duration + BREATHING_ROOM_SEC) to prevent speech
    clipping or misaligned video cuts.

    Returns:
        (effective_durations_dict, timing_adjustments_list)
    """
    narration_dir = OUTPUT_SUBDIRS["narration"]
    effective_durations: Dict[str, float] = {}
    adjustments: List[Dict[str, Any]] = []

    for shot in storyboard["shots"]:
        shot_id = shot["id"]
        spec_dur = float(shot["duration_sec"])
        audio_file = narration_dir / f"{shot_id}.wav"
        effective_dur = spec_dur

        if audio_file.is_file():
            audio_dur = get_audio_duration_sec(audio_file)
            if audio_dur > spec_dur:
                effective_dur = round(audio_dur + BREATHING_ROOM_SEC, 2)
                note = {
                    "shot_id": shot_id,
                    "spec_duration_sec": spec_dur,
                    "audio_duration_sec": round(audio_dur, 2),
                    "adjusted_duration_sec": effective_dur,
                    "breathing_room_sec": BREATHING_ROOM_SEC,
                }
                adjustments.append(note)
                print(
                    f"[TIMING ADJUSTMENT] {shot_id}: speech audio ({audio_dur:.2f}s) exceeds "
                    f"storyboard duration ({spec_dur:.1f}s). Expanding visual duration to "
                    f"{effective_dur:.2f}s (+{BREATHING_ROOM_SEC}s breathing room)."
                )

        effective_durations[shot_id] = effective_dur

    return effective_durations, adjustments


def generate_subtitles_file(
    storyboard: Dict[str, Any],
    effective_durations: Dict[str, float],
    output_path: Path
) -> Path:
    """Generate an SRT subtitle file synchronized to effective shot durations."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    srt_lines = []
    current_time = 0.0

    for idx, shot in enumerate(storyboard["shots"], start=1):
        dur = effective_durations[shot["id"]]
        start_str = format_srt_time(current_time)
        end_str = format_srt_time(current_time + dur)
        subtitle = shot.get("english_subtitle", "").strip()

        srt_lines.append(f"{idx}\n{start_str} --> {end_str}\n{subtitle}\n")
        current_time += dur

    output_path.write_text("\n".join(srt_lines), encoding="utf-8")
    return output_path


def prepare_synchronized_narration_track(
    storyboard: Dict[str, Any],
    effective_durations: Dict[str, float],
    output_path: Path
) -> None:
    """Pad each shot's audio with silence to its effective visual duration and concatenate."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    narration_dir = OUTPUT_SUBDIRS["narration"]
    padded_segment_paths: List[Path] = []
    temp_dir = Path(tempfile.mkdtemp(prefix="narration_aligned_"))

    try:
        for shot in storyboard["shots"]:
            shot_id = shot["id"]
            raw_audio = narration_dir / f"{shot_id}.wav"
            target_dur = effective_durations[shot_id]
            padded_audio = temp_dir / f"{shot_id}_aligned.wav"

            # Pad with silence to match exact target duration
            args = [
                "-y",
                "-i", str(raw_audio),
                "-af", f"apad=whole_dur={target_dur:.2f}",
                "-ar", "44100",
                "-ac", "2",
                "-c:a", "pcm_s16le",
                str(padded_audio)
            ]
            run_ffmpeg(args)
            padded_segment_paths.append(padded_audio)

        # Concatenate aligned segments
        list_file = temp_dir / "concat_list.txt"
        with open(list_file, "w", encoding="utf-8") as f:
            for p in padded_segment_paths:
                f.write(f"file '{p.resolve()}'\n")

        concat_args = [
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-c:a", "pcm_s16le",
            "-ar", "44100",
            "-ac", "2",
            str(output_path)
        ]
        run_ffmpeg(concat_args)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def ensure_shot_video_duration(
    shot: Dict[str, Any],
    target_duration_sec: float,
) -> Path:
    """Ensure shot video matches the target duration, re-rendering or padding if needed."""
    shots_dir = OUTPUT_SUBDIRS["shots"]
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]
    shot_id = shot["id"]
    shot_video = shots_dir / f"{shot_id}.mp4"
    keyframe_file = keyframes_dir / f"{shot_id}.png"

    current_dur = get_media_duration_sec(shot_video) if shot_video.is_file() else 0.0

    # If duration already matches within 0.1s, keep it
    if shot_video.is_file() and abs(current_dur - target_duration_sec) < 0.1:
        return shot_video

    # Check if raw video from Wan 2.2 exists
    video_raw_file = OUTPUT_SUBDIRS["video_raw"] / f"{shot_id}.mp4"
    if video_raw_file.is_file():
        process_raw_video(video_raw_file, target_duration_sec, shot_video)
    elif keyframe_file.is_file():
        # Fallback: re-render continuous smooth Ken Burns animation for target duration
        generate_ken_burns_shot(
            keyframe_path=keyframe_file,
            camera_motion=shot.get("camera_motion", "zoom_in"),
            duration_sec=target_duration_sec,
            output_path=shot_video
        )
    elif shot_video.is_file():
        # Fallback: pad existing video with last frame clone
        temp_out = shot_video.with_name(f"{shot_id}_pad_tmp.mp4")
        pad_dur = max(0.1, target_duration_sec - current_dur)
        vf = f"tpad=stop_mode=clone:stop_duration={pad_dur:.2f}"
        run_ffmpeg([
            "-y",
            "-i", str(shot_video),
            "-vf", vf,
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-r", "25",
            str(temp_out)
        ])
        shutil.move(temp_out, shot_video)
    else:
        raise FileNotFoundError(f"Cannot produce shot video for {shot_id}: keyframe missing.")

    # Write updated sidecar hash
    upstream_keyframe_hash = keyframe_file.with_name(f"{keyframe_file.name}.hash")
    upstreams = [keyframe_file, upstream_keyframe_hash] if keyframe_file.exists() else []
    new_hash = compute_sha256(
        {"stage": "shots", "shot_id": shot_id, "duration_sec": target_duration_sec},
        upstream_files=upstreams
    )
    write_cache_sidecar(shot_video, new_hash)
    return shot_video


def create_master_soundtrack(
    narration_path: Path,
    music_path: Path,
    total_duration_sec: float,
    output_path: Path
) -> None:
    """Mix narration and background music with sidechain ducking and EBU R128 normalization."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    filter_complex = (
        f"[0:a]volume=1.0[voice];"
        f"[1:a]volume=0.25[music_pre];"
        f"[music_pre][voice]sidechaincompress=threshold=0.03:ratio=4.0:attack=100:release=600[music_ducked];"
        f"[music_ducked][voice]amix=inputs=2:weights='1 1':dropout_transition=0[mix];"
        f"[mix]loudnorm=I=-16:TP=-1.5:LRA=11[master]"
    )

    args = [
        "-y",
        "-i", str(narration_path),
        "-i", str(music_path),
        "-filter_complex", filter_complex,
        "-map", "[master]",
        "-t", f"{total_duration_sec:.2f}",
        "-ar", "44100",
        str(output_path)
    ]
    run_ffmpeg(args)


def create_end_card(output_path: Path, width: int = 1920, height: int = 1080, duration: float = 3.0) -> None:
    """Synthesize a 3-second minimalist end card stating 'Made with AI'."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    vf = (
        f"color=c=0x0d0f12:s={width}x{height}:d={duration},"
        f"drawtext=text='Made with AI':fontsize={int(height*0.06)}:fontcolor=white@0.9:"
        f"x=(w-text_w)/2:y=(h-text_h)/2"
    )
    args = [
        "-y",
        "-f", "lavfi",
        "-i", vf,
        "-t", str(duration),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-r", "25",
        str(output_path)
    ]
    run_ffmpeg(args)


def assemble_radio_cut(
    storyboard: Dict[str, Any],
    effective_durations: Dict[str, float],
    master_audio_path: Path,
    subtitles_path: Path,
    output_path: Path
) -> None:
    """Build fast radio-cut mp4 with keyframes + mastered ducked audio + subtitles."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]

    list_file = output_path.with_name("radio_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for shot in storyboard["shots"]:
            shot_id = shot["id"]
            kf_path = keyframes_dir / f"{shot_id}.png"
            dur = effective_durations[shot_id]
            f.write(f"file '{kf_path.resolve()}'\n")
            f.write(f"duration {dur:.2f}\n")
        # Repeat last frame briefly for concat protocol
        last_kf = keyframes_dir / f"{storyboard['shots'][-1]['id']}.png"
        f.write(f"file '{last_kf.resolve()}'\n")

    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='FontSize=16,PrimaryColour=&H00FFFFFF,Outline=1,Shadow=1,MarginV=35'"
    vf = f"scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,{sub_arg}"

    args = [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-i", str(master_audio_path),
        "-vf", vf,
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-shortest",
        str(output_path)
    ]
    try:
        run_ffmpeg(args)
    finally:
        if list_file.exists():
            list_file.unlink()


def assemble_final_16x9(
    shot_video_paths: List[Path],
    master_audio_path: Path,
    subtitles_path: Path,
    end_card_path: Path,
    output_path: Path
) -> None:
    """Build full 16:9 film with shots, ducked sound, subtitles, and end card."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    list_file = output_path.with_name("shots_16x9_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for sv in shot_video_paths:
            f.write(f"file '{sv.resolve()}'\n")
        f.write(f"file '{end_card_path.resolve()}'\n")

    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='FontSize=16,PrimaryColour=&H00FFFFFF,Outline=1,Shadow=1,MarginV=35'"
    vf = f"scale=1920:1080,{sub_arg}"

    args = [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-i", str(master_audio_path),
        "-vf", vf,
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-shortest",
        str(output_path)
    ]
    try:
        run_ffmpeg(args)
    finally:
        if list_file.exists():
            list_file.unlink()


def assemble_final_9x16(
    film_16x9_path: Path,
    subtitles_path: Path,
    end_card_9x16_path: Path,
    master_audio_path: Path,
    output_path: Path
) -> None:
    """Format final film into mobile vertical 9:16 (1080x1920) format."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    filter_complex = (
        "[0:v]split[vbg][vfg];"
        "[vbg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:10[bg];"
        "[vfg]scale=1080:-1[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2[outv]"
    )

    args = [
        "-y",
        "-i", str(film_16x9_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "0:a?",
        "-c:v", "libx264",
        "-c:a", "copy",
        "-pix_fmt", "yuv420p",
        str(output_path)
    ]
    run_ffmpeg(args)


def run_assembly(storyboard: Dict[str, Any], radio_only: bool = False) -> None:
    """Execute complete final assembly with automatic timing expansion and caching."""
    ensure_output_dirs()
    final_dir = OUTPUT_SUBDIRS["final"]
    narration_dir = OUTPUT_SUBDIRS["narration"]
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]

    shots = storyboard["shots"]
    end_card_duration = 3.0

    # 1. Resolve effective durations and log timing adjustments if narration audio exceeds spec
    effective_durations, adjustments = resolve_effective_shot_durations(storyboard)
    for adj in adjustments:
        log_run(
            stage="timing_adjustment",
            shot_id=adj["shot_id"],
            model="pipeline-timing-engine",
            parameters={
                "spec_duration_sec": adj["spec_duration_sec"],
                "audio_duration_sec": adj["audio_duration_sec"],
                "breathing_room_sec": adj["breathing_room_sec"],
                "adjusted_duration_sec": adj["adjusted_duration_sec"],
            },
            seed=0,
            latency_ms=0,
            status="adjusted",
            estimated_cost_usd=0.0
        )

    base_duration = sum(effective_durations.values())
    total_film_duration = base_duration + end_card_duration

    print(f"\n=== [STAGE: ASSEMBLE] (Effective visual duration: {base_duration:.2f}s + {end_card_duration:.1f}s end card = {total_film_duration:.2f}s) ===")

    # 2. Prepare synchronized narration audio sequence
    shot_audios = [narration_dir / f"{s['id']}.wav" for s in shots]
    for sa in shot_audios:
        if not sa.is_file():
            raise FileNotFoundError(f"Missing narration audio: {sa}. Run 'make narration' first.")

    concat_narration_path = final_dir / "narration_concat.wav"
    prepare_synchronized_narration_track(storyboard, effective_durations, concat_narration_path)

    # 3. Prepare background music matched to total film duration
    music_track_path = run_music(storyboard, extra_tail_sec=end_card_duration, custom_total_duration=base_duration)

    # 4. Master soundtrack (ducking + EBU R128)
    master_audio_path = final_dir / "soundtrack_master.wav"
    audio_hash = compute_sha256(
        {"stage": "soundtrack", "dur": total_film_duration, "shots": effective_durations},
        upstream_files=[concat_narration_path, music_track_path]
    )
    if not is_cached(master_audio_path, audio_hash, stage="soundtrack", shot_id="master"):
        create_master_soundtrack(
            narration_path=concat_narration_path,
            music_path=music_track_path,
            total_duration_sec=total_film_duration,
            output_path=master_audio_path
        )
        write_cache_sidecar(master_audio_path, audio_hash)

    # 5. Generate subtitles file synchronized to effective durations
    subtitles_path = final_dir / "subtitles.srt"
    generate_subtitles_file(storyboard, effective_durations, subtitles_path)

    # 6. Assemble radio_cut.mp4
    radio_cut_path = final_dir / "radio_cut.mp4"
    radio_upstream = [master_audio_path, subtitles_path] + [keyframes_dir / f"{s['id']}.png" for s in shots]
    radio_hash = compute_sha256(
        {"stage": "radio_cut", "effective_durations": effective_durations},
        upstream_files=radio_upstream
    )

    if is_cached(radio_cut_path, radio_hash, stage="assemble", shot_id="radio_cut"):
        pass
    else:
        t0 = time.time()
        assemble_radio_cut(storyboard, effective_durations, master_audio_path, subtitles_path, radio_cut_path)
        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(radio_cut_path, radio_hash)
        log_run(
            stage="assemble",
            shot_id="radio_cut",
            model="ffmpeg-radio-assembler",
            parameters={"duration": base_duration, "shots": len(shots)},
            seed=0,
            latency_ms=latency_ms,
            status="success",
            estimated_cost_usd=0.0
        )
        print(f"[GENERATED] radio_cut -> {radio_cut_path.name} ({latency_ms}ms)")

    if radio_only:
        print("[ASSEMBLE] Radio cut build complete.")
        return

    # 7. Ensure each shot video matches its effective duration
    aligned_shot_videos = []
    for shot in shots:
        aligned_v = ensure_shot_video_duration(shot, effective_durations[shot["id"]])
        aligned_shot_videos.append(aligned_v)

    # 8. Prepare End Card
    end_card_16x9 = final_dir / "end_card_16x9.mp4"
    if not end_card_16x9.exists():
        create_end_card(end_card_16x9, width=1920, height=1080, duration=end_card_duration)

    # 9. Assemble 16:9 film
    film_16x9_path = final_dir / "film_16x9.mp4"
    film_16x9_upstream = [master_audio_path, subtitles_path, end_card_16x9] + aligned_shot_videos
    film_16x9_hash = compute_sha256(
        {"stage": "film_16x9", "effective_durations": effective_durations},
        upstream_files=film_16x9_upstream
    )

    if is_cached(film_16x9_path, film_16x9_hash, stage="assemble", shot_id="film_16x9"):
        pass
    else:
        t0 = time.time()
        assemble_final_16x9(aligned_shot_videos, master_audio_path, subtitles_path, end_card_16x9, film_16x9_path)
        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(film_16x9_path, film_16x9_hash)
        log_run(
            stage="assemble",
            shot_id="film_16x9",
            model="ffmpeg-film-assembler",
            parameters={"aspect_ratio": "16:9", "total_duration": total_film_duration},
            seed=0,
            latency_ms=latency_ms,
            status="success",
            estimated_cost_usd=0.0
        )
        print(f"[GENERATED] film_16x9 -> {film_16x9_path.name} ({latency_ms}ms)")

    # 10. Assemble 9:16 vertical film
    film_9x16_path = final_dir / "film_9x16.mp4"
    film_9x16_upstream = [film_16x9_path]
    film_9x16_hash = compute_sha256(
        {"stage": "film_9x16", "effective_durations": effective_durations},
        upstream_files=film_9x16_upstream
    )

    if is_cached(film_9x16_path, film_9x16_hash, stage="assemble", shot_id="film_9x16"):
        pass
    else:
        t0 = time.time()
        assemble_final_9x16(film_16x9_path, subtitles_path, end_card_16x9, master_audio_path, film_9x16_path)
        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(film_9x16_path, film_9x16_hash)
        log_run(
            stage="assemble",
            shot_id="film_9x16",
            model="ffmpeg-vertical-formatter",
            parameters={"aspect_ratio": "9:16", "total_duration": total_film_duration},
            seed=0,
            latency_ms=latency_ms,
            status="success",
            estimated_cost_usd=0.0
        )
        print(f"[GENERATED] film_9x16 -> {film_9x16_path.name} ({latency_ms}ms)")

    print(f"\n[ASSEMBLE COMPLETE] All targets built in {final_dir}:")
    print(f"  - Radio Cut: {radio_cut_path}")
    print(f"  - 16:9 Film: {film_16x9_path}")
    print(f"  - 9:16 Film: {film_9x16_path}")


if __name__ == "__main__":
    sb = validate_storyboard()
    is_radio = "--radio" in sys.argv
    run_assembly(sb, radio_only=is_radio)
