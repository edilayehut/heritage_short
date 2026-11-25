"""Final Film and Radio Cut Assembly using FFmpeg.

Produces:
1. outputs/final/radio_cut.mp4 (Rapid preview: keyframes + narration + ducked music + subs)
2. outputs/final/film_16x9.mp4 (Full 16:9 film: shots + ducked music + EBU R128 + subtitles + end card)
3. outputs/final/film_9x16.mp4 (Vertical 9:16 film: mobile format + ducked music + EBU R128 + subtitles + end card)

Core specifications enforced:
- Sidechain music ducking under narration
- EBU R128 loudness normalization (I=-16, TP=-1.5, LRA=11)
- Burned-in English subtitles from storyboard.json
- 3-second 'Made with AI' end card
- Input-hash caching (.hash sidecar)
"""

import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

from pipeline.music import run_music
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


def format_srt_time(seconds: float) -> str:
    """Format seconds into SRT timestamp HH:MM:SS,mmm."""
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{millis:03d}"


def generate_subtitles_file(storyboard: Dict[str, Any], output_path: Path) -> Path:
    """Generate an SRT subtitle file from storyboard shots."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    srt_lines = []
    current_time = 0.0

    for idx, shot in enumerate(storyboard["shots"], start=1):
        dur = float(shot["duration_sec"])
        start_str = format_srt_time(current_time)
        end_str = format_srt_time(current_time + dur)
        subtitle = shot.get("english_subtitle", "").strip()

        srt_lines.append(f"{idx}\n{start_str} --> {end_str}\n{subtitle}\n")
        current_time += dur

    output_path.write_text("\n".join(srt_lines), encoding="utf-8")
    return output_path


def concatenate_audio_tracks(audio_paths: List[Path], output_path: Path) -> None:
    """Concatenate individual shot audio files into one seamless narration track."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    list_file = output_path.with_suffix(".txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for ap in audio_paths:
            f.write(f"file '{ap.resolve()}'\n")

    args = [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-c:a", "pcm_s16le",
        "-ar", "44100",
        "-ac", "2",
        str(output_path)
    ]
    try:
        run_ffmpeg(args)
    finally:
        if list_file.exists():
            list_file.unlink()


def create_master_soundtrack(
    narration_path: Path,
    music_path: Path,
    total_duration_sec: float,
    output_path: Path
) -> None:
    """Mix narration and background music with sidechain ducking and EBU R128 normalization."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Sidechain compressor ducks music when narration is active.
    # loudness normalization EBU R128: I=-16 LUFS, TP=-1.5 dB, LRA=11 LU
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
    # Deep obsidian background with centered crisp text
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
    master_audio_path: Path,
    subtitles_path: Path,
    output_path: Path
) -> None:
    """Build fast radio-cut mp4 with keyframes + mastered ducked audio + subtitles."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]

    # Build concat file for keyframes
    list_file = output_path.with_name("radio_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for shot in storyboard["shots"]:
            shot_id = shot["id"]
            kf_path = keyframes_dir / f"{shot_id}.png"
            dur = float(shot["duration_sec"])
            f.write(f"file '{kf_path.resolve()}'\n")
            f.write(f"duration {dur:.2f}\n")
        # Repeat last frame briefly for concat protocol
        last_kf = keyframes_dir / f"{storyboard['shots'][-1]['id']}.png"
        f.write(f"file '{last_kf.resolve()}'\n")

    # Burn subtitles and mux audio
    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='FontSize=24,PrimaryColour=&H00FFFFFF,Outline=2,BorderStyle=3'"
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
    storyboard: Dict[str, Any],
    master_audio_path: Path,
    subtitles_path: Path,
    end_card_path: Path,
    output_path: Path
) -> None:
    """Build full 16:9 film with shots, ducked sound, subtitles, and end card."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    shots_dir = OUTPUT_SUBDIRS["shots"]

    # Concat list file
    list_file = output_path.with_name("shots_16x9_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for shot in storyboard["shots"]:
            shot_id = shot["id"]
            shot_video = shots_dir / f"{shot_id}.mp4"
            f.write(f"file '{shot_video.resolve()}'\n")
        f.write(f"file '{end_card_path.resolve()}'\n")

    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='FontSize=22,PrimaryColour=&H00FFFFFF,Outline=2,BorderStyle=3'"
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

    # Create blurred background + centered crisp video overlay for 9:16 vertical formatting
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
    """Execute complete final assembly with deterministic caching."""
    ensure_output_dirs()
    final_dir = OUTPUT_SUBDIRS["final"]
    narration_dir = OUTPUT_SUBDIRS["narration"]
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]
    shots_dir = OUTPUT_SUBDIRS["shots"]

    shots = storyboard["shots"]
    base_duration = sum(float(s["duration_sec"]) for s in shots)
    end_card_duration = 3.0
    total_film_duration = base_duration + end_card_duration

    print(f"\n=== [STAGE: ASSEMBLE] (Total duration: {total_film_duration:.1f}s) ===")

    # 1. Prepare narration audio sequence
    shot_audios = [narration_dir / f"{s['id']}.wav" for s in shots]
    for sa in shot_audios:
        if not sa.is_file():
            raise FileNotFoundError(f"Missing narration audio: {sa}. Run 'make narration' first.")

    concat_narration_path = final_dir / "narration_concat.wav"
    concatenate_audio_tracks(shot_audios, concat_narration_path)

    # 2. Prepare background music
    music_track_path = run_music(storyboard, extra_tail_sec=end_card_duration)

    # 3. Master soundtrack (ducking + EBU R128)
    master_audio_path = final_dir / "soundtrack_master.wav"
    audio_hash = compute_sha256(
        {"stage": "soundtrack", "dur": total_film_duration},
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

    # 4. Generate subtitles file
    subtitles_path = final_dir / "subtitles.srt"
    generate_subtitles_file(storyboard, subtitles_path)

    # 5. Assemble radio_cut.mp4
    radio_cut_path = final_dir / "radio_cut.mp4"
    radio_upstream = [master_audio_path, subtitles_path] + [keyframes_dir / f"{s['id']}.png" for s in shots]
    radio_hash = compute_sha256({"stage": "radio_cut"}, upstream_files=radio_upstream)

    if is_cached(radio_cut_path, radio_hash, stage="assemble", shot_id="radio_cut"):
        pass
    else:
        t0 = time.time()
        assemble_radio_cut(storyboard, master_audio_path, subtitles_path, radio_cut_path)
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

    # 6. Prepare End Card
    end_card_16x9 = final_dir / "end_card_16x9.mp4"
    if not end_card_16x9.exists():
        create_end_card(end_card_16x9, width=1920, height=1080, duration=end_card_duration)

    # 7. Assemble 16:9 film
    film_16x9_path = final_dir / "film_16x9.mp4"
    film_16x9_upstream = [master_audio_path, subtitles_path, end_card_16x9] + [shots_dir / f"{s['id']}.mp4" for s in shots]
    film_16x9_hash = compute_sha256({"stage": "film_16x9"}, upstream_files=film_16x9_upstream)

    if is_cached(film_16x9_path, film_16x9_hash, stage="assemble", shot_id="film_16x9"):
        pass
    else:
        t0 = time.time()
        assemble_final_16x9(storyboard, master_audio_path, subtitles_path, end_card_16x9, film_16x9_path)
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

    # 8. Assemble 9:16 vertical film
    film_9x16_path = final_dir / "film_9x16.mp4"
    film_9x16_upstream = [film_16x9_path]
    film_9x16_hash = compute_sha256({"stage": "film_9x16"}, upstream_files=film_9x16_upstream)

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
    run_assembly(sb)
