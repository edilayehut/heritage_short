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
from pipeline.shots import generate_ken_burns_shot, generate_layered_9x16_shot, process_raw_video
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
        f"[music_ducked][voice]amix=inputs=2:weights='1 1':dropout_transition=0:duration=longest[mix];"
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


def render_end_card_frame(png_path: Path, width: int = 1920, height: int = 1080) -> Path:
    """Render crisp, high-contrast end-card PNG frame with centered typography.

    Line 1 (Title): 'የእናት ቅርስ — The Mother's Legacy'
    Line 2 (Mandatory Disclosure): 'Made with AI (Gemini TTS, Cloudflare FLUX, FFmpeg)'
    """
    png_path.parent.mkdir(parents=True, exist_ok=True)
    title_text = "የእናት ቅርስ — The Mother's Legacy"

    is_vertical = width < height
    if is_vertical:
        disclosure_lines = ["Made with AI", "(Gemini TTS, Cloudflare FLUX, FFmpeg)"]
        card_text = f"{title_text}\n\n" + "\n".join(disclosure_lines)
    else:
        disclosure_lines = ["Made with AI (Gemini TTS, Cloudflare FLUX, FFmpeg)"]
        card_text = f"{title_text}\n\n{disclosure_lines[0]}"

    # 1. Try PIL / Pillow first if available
    try:
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("RGB", (width, height), color=(10, 12, 16))
        draw = ImageDraw.Draw(img)

        font_paths = [
            "/System/Library/Fonts/Supplemental/KefaIII.ttf",
            "/System/Library/Fonts/GeezaPro.ttc",
            "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
            "/Library/Fonts/Arial Unicode.ttf",
        ]
        font_file = next((fp for fp in font_paths if os.path.isfile(fp)), None)

        base_dim = width if is_vertical else height
        font_title_size = int(base_dim * 0.040)
        font_sub_size = int(base_dim * 0.028)
        try:
            f_title = ImageFont.truetype(font_file, font_title_size) if font_file else ImageFont.load_default()
            f_sub = ImageFont.truetype(font_file, font_sub_size) if font_file else ImageFont.load_default()
        except Exception:
            f_title = ImageFont.load_default()
            f_sub = ImageFont.load_default()

        bbox1 = draw.textbbox((0, 0), title_text, font=f_title)
        w1, h1 = bbox1[2] - bbox1[0], bbox1[3] - bbox1[1]

        sub_boxes = [draw.textbbox((0, 0), line, font=f_sub) for line in disclosure_lines]
        sub_dims = [(b[2] - b[0], b[3] - b[1]) for b in sub_boxes]

        spacing = int(base_dim * 0.03)
        sub_spacing = int(base_dim * 0.015)
        total_sub_h = sum(h for _, h in sub_dims) + sub_spacing * (len(sub_dims) - 1)
        total_h = h1 + spacing + total_sub_h

        y_curr = (height - total_h) // 2
        draw.text(((width - w1) // 2, y_curr), title_text, fill=(255, 255, 255), font=f_title)

        y_curr += h1 + spacing
        for line, (w, h) in zip(disclosure_lines, sub_dims):
            draw.text(((width - w) // 2, y_curr), line, fill=(215, 220, 225), font=f_sub)
            y_curr += h + sub_spacing

        img.save(str(png_path), format="PNG")
        return png_path
    except ImportError:
        pass

    # 2. Deterministic FFmpeg rendering using text file and system Ethiopic font
    txt_file = png_path.with_suffix(".txt")
    txt_file.write_text(card_text, encoding="utf-8")

    font_paths = [
        "/System/Library/Fonts/Supplemental/KefaIII.ttf",
        "/System/Library/Fonts/GeezaPro.ttc",
    ]
    font_file = next((fp for fp in font_paths if os.path.isfile(fp)), None)
    font_arg = f":fontfile='{font_file}'" if font_file else ""

    base_dim = width if is_vertical else height
    fontsize = int(base_dim * 0.038) if is_vertical else int(base_dim * 0.045)
    linespacing = int(base_dim * 0.022) if is_vertical else int(base_dim * 0.025)
    vf = (
        f"drawtext=textfile='{txt_file.resolve()}'{font_arg}:"
        f"fontsize={fontsize}:fontcolor=white:line_spacing={linespacing}:"
        f"x=(w-text_w)/2:y=(h-text_h)/2"
    )

    try:
        run_ffmpeg([
            "-y",
            "-f", "lavfi",
            "-i", f"color=c=0x0a0c10:s={width}x{height}:d=1",
            "-vf", vf,
            "-frames:v", "1",
            str(png_path)
        ])
    finally:
        txt_file.unlink(missing_ok=True)

    return png_path


def create_end_card_clip(output_path: Path, width: int = 1920, height: int = 1080, duration: float = 3.0) -> Path:
    """Generate normalized 3-second end card video clip with silent stereo audio stream."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    png_path = output_path.with_suffix(".png")
    render_end_card_frame(png_path, width=width, height=height)

    args = [
        "-y",
        "-loop", "1",
        "-i", str(png_path),
        "-f", "lavfi",
        "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-t", f"{duration:.2f}",
        "-vf", f"scale={width}:{height},setsar=1,fps=30,format=yuv420p",
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        "-pix_fmt", "yuv420p",
        "-shortest",
        str(output_path)
    ]
    run_ffmpeg(args)
    return output_path


def concatenate_body_and_end_card(
    body_path: Path,
    end_card_path: Path,
    output_path: Path,
    width: int,
    height: int
) -> None:
    """Concatenate body video and end card video using filter_complex concat after stream normalization."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    filter_complex = (
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p[v0];"
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo[a0];"
        f"[1:v]scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p[v1];"
        f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo[a1];"
        f"[v0][a0][v1][a1]concat=n=2:v=1:a=1[outv][outa]"
    )
    args = [
        "-y",
        "-i", str(body_path),
        "-i", str(end_card_path),
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-map", "[outa]",
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        str(output_path)
    ]
    run_ffmpeg(args)


def assemble_radio_cut(
    storyboard: Dict[str, Any],
    effective_durations: Dict[str, float],
    master_audio_path: Path,
    subtitles_path: Path,
    end_card_path: Path,
    output_path: Path
) -> None:
    """Build fast radio-cut mp4 with keyframes + mastered ducked audio + subtitles + end card."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]
    base_duration = sum(effective_durations.values())

    list_file = output_path.with_name("radio_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for shot in storyboard["shots"]:
            shot_id = shot["id"]
            kf_path = keyframes_dir / f"{shot_id}.png"
            dur = effective_durations[shot_id]
            f.write(f"file '{kf_path.resolve()}'\n")
            f.write(f"duration {dur:.2f}\n")
        # Repeat last frame briefly for concat demuxer protocol
        last_kf = keyframes_dir / f"{storyboard['shots'][-1]['id']}.png"
        f.write(f"file '{last_kf.resolve()}'\n")

    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='FontSize=16,PrimaryColour=&H00FFFFFF,Outline=1,Shadow=1,MarginV=35'"
    vf = f"scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30,format=yuv420p,{sub_arg}"

    body_tmp = output_path.with_name("radio_body_tmp.mp4")
    args = [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-i", str(master_audio_path),
        "-vf", vf,
        "-t", f"{base_duration:.2f}",
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        "-pix_fmt", "yuv420p",
        str(body_tmp)
    ]
    try:
        run_ffmpeg(args)
        concatenate_body_and_end_card(body_tmp, end_card_path, output_path, width=1920, height=1080)
    finally:
        if list_file.exists():
            list_file.unlink()
        if body_tmp.exists():
            body_tmp.unlink()


def assemble_final_16x9(
    shot_video_paths: List[Path],
    master_audio_path: Path,
    subtitles_path: Path,
    end_card_path: Path,
    output_path: Path,
    base_duration: float
) -> None:
    """Build full 16:9 film with shots, ducked sound, subtitles, and appended end card."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    list_file = output_path.with_name("shots_16x9_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for sv in shot_video_paths:
            f.write(f"file '{sv.resolve()}'\n")

    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='FontSize=16,PrimaryColour=&H00FFFFFF,Outline=1,Shadow=1,MarginV=35'"
    vf = f"scale=1920:1080,setsar=1,fps=30,format=yuv420p,{sub_arg}"

    body_tmp = output_path.with_name("body_16x9_tmp.mp4")
    args = [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-i", str(master_audio_path),
        "-vf", vf,
        "-t", f"{base_duration:.2f}",
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        "-pix_fmt", "yuv420p",
        str(body_tmp)
    ]
    try:
        run_ffmpeg(args)
        concatenate_body_and_end_card(body_tmp, end_card_path, output_path, width=1920, height=1080)
    finally:
        if list_file.exists():
            list_file.unlink()
        if body_tmp.exists():
            body_tmp.unlink()


def assemble_final_9x16(
    storyboard: Dict[str, Any],
    effective_durations: Dict[str, float],
    master_audio_path: Path,
    subtitles_path: Path,
    end_card_9x16_path: Path,
    output_path: Path,
    base_duration: float
) -> None:
    """Format final film into mobile vertical 9:16 (1080x1920) format using native layered composition.

    Renders 9:16 shots directly from 1024x1024 keyframes with softly blurred, dimmed background
    and centered 1080x1080 animated foreground, placing subtitles cleanly in the lower third with zero cropping.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    keyframes_dir = OUTPUT_SUBDIRS["keyframes"]
    shots_9x16_dir = OUTPUT_SUBDIRS["shots_9x16"]
    shots_9x16_dir.mkdir(parents=True, exist_ok=True)

    aligned_9x16_shots: List[Path] = []
    for shot in storyboard["shots"]:
        shot_id = shot["id"]
        camera_motion = shot.get("camera_motion", "zoom_in")
        target_dur = effective_durations[shot_id]
        keyframe_file = keyframes_dir / f"{shot_id}.png"
        shot_9x16_file = shots_9x16_dir / f"{shot_id}.mp4"

        cur_dur = get_media_duration_sec(shot_9x16_file) if shot_9x16_file.is_file() else 0.0
        if not shot_9x16_file.is_file() or abs(cur_dur - target_dur) > 0.1:
            generate_layered_9x16_shot(
                keyframe_path=keyframe_file,
                camera_motion=camera_motion,
                duration_sec=target_dur,
                output_path=shot_9x16_file,
                fps=30
            )
        aligned_9x16_shots.append(shot_9x16_file)

    list_file = output_path.with_name("shots_9x16_concat.txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for sv in aligned_9x16_shots:
            f.write(f"file '{sv.resolve()}'\n")

    # Clean subtitles in lower-third (below 1080x1080 visual area, MarginV=160 in 1080x1920 space)
    sub_arg = f"subtitles='{subtitles_path.resolve()}':force_style='PlayResX=1080,PlayResY=1920,FontSize=36,PrimaryColour=&H00FFFFFF,Outline=2,Shadow=1,Alignment=2,MarginV=160'"
    vf = f"scale=1080:1920,setsar=1,fps=30,format=yuv420p,{sub_arg}"

    body_9x16_tmp = output_path.with_name("body_9x16_tmp.mp4")
    args = [
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-i", str(master_audio_path),
        "-vf", vf,
        "-t", f"{base_duration:.2f}",
        "-c:v", "libx264",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        "-pix_fmt", "yuv420p",
        str(body_9x16_tmp)
    ]
    try:
        run_ffmpeg(args)
        # 2. Append the native full-screen 1080x1920 end card cleanly
        concatenate_body_and_end_card(body_9x16_tmp, end_card_9x16_path, output_path, width=1080, height=1920)
    finally:
        if list_file.exists():
            list_file.unlink()
        if body_9x16_tmp.exists():
            body_9x16_tmp.unlink()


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

    # 6. Prepare End Cards (both 16:9 and 9:16) with crisp typography and silent audio
    end_card_16x9 = final_dir / "end_card_16x9.mp4"
    create_end_card_clip(end_card_16x9, width=1920, height=1080, duration=end_card_duration)

    end_card_9x16 = final_dir / "end_card_9x16.mp4"
    create_end_card_clip(end_card_9x16, width=1080, height=1920, duration=end_card_duration)

    # 7. Assemble radio_cut.mp4
    radio_cut_path = final_dir / "radio_cut.mp4"
    radio_upstream = [master_audio_path, subtitles_path, end_card_16x9] + [keyframes_dir / f"{s['id']}.png" for s in shots]
    radio_hash = compute_sha256(
        {"stage": "radio_cut", "effective_durations": effective_durations, "end_card_version": 2},
        upstream_files=radio_upstream
    )

    if is_cached(radio_cut_path, radio_hash, stage="assemble", shot_id="radio_cut"):
        pass
    else:
        t0 = time.time()
        assemble_radio_cut(storyboard, effective_durations, master_audio_path, subtitles_path, end_card_16x9, radio_cut_path)
        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(radio_cut_path, radio_hash)
        log_run(
            stage="assemble",
            shot_id="radio_cut",
            model="ffmpeg-radio-assembler",
            parameters={"duration": total_film_duration, "shots": len(shots)},
            seed=0,
            latency_ms=latency_ms,
            status="success",
            estimated_cost_usd=0.0
        )
        print(f"[GENERATED] radio_cut -> {radio_cut_path.name} ({latency_ms}ms)")

    if radio_only:
        print("[ASSEMBLE] Radio cut build complete.")
        return

    # 8. Ensure each shot video matches its effective duration
    aligned_shot_videos = []
    for shot in shots:
        aligned_v = ensure_shot_video_duration(shot, effective_durations[shot["id"]])
        aligned_shot_videos.append(aligned_v)

    # 9. Assemble 16:9 film
    film_16x9_path = final_dir / "film_16x9.mp4"
    film_16x9_upstream = [master_audio_path, subtitles_path, end_card_16x9] + aligned_shot_videos
    film_16x9_hash = compute_sha256(
        {"stage": "film_16x9", "effective_durations": effective_durations, "end_card_version": 3, "framing": "headroom_bias_0.38"},
        upstream_files=film_16x9_upstream
    )

    if is_cached(film_16x9_path, film_16x9_hash, stage="assemble", shot_id="film_16x9"):
        pass
    else:
        t0 = time.time()
        assemble_final_16x9(aligned_shot_videos, master_audio_path, subtitles_path, end_card_16x9, film_16x9_path, base_duration=base_duration)
        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(film_16x9_path, film_16x9_hash)
        log_run(
            stage="assemble",
            shot_id="film_16x9",
            model="ffmpeg-film-assembler",
            parameters={"aspect_ratio": "16:9", "total_duration": total_film_duration, "framing": "headroom_bias_0.38"},
            seed=0,
            latency_ms=latency_ms,
            status="success",
            estimated_cost_usd=0.0
        )
        print(f"[GENERATED] film_16x9 -> {film_16x9_path.name} ({latency_ms}ms)")

    # 10. Assemble 9:16 vertical film (Native 1:1 layered composition)
    film_9x16_path = final_dir / "film_9x16.mp4"
    film_9x16_upstream = [master_audio_path, subtitles_path, end_card_9x16] + [keyframes_dir / f"{s['id']}.png" for s in shots]
    film_9x16_hash = compute_sha256(
        {"stage": "film_9x16", "effective_durations": effective_durations, "end_card_version": 3, "framing": "layered_native_1x1"},
        upstream_files=film_9x16_upstream
    )

    if is_cached(film_9x16_path, film_9x16_hash, stage="assemble", shot_id="film_9x16"):
        pass
    else:
        t0 = time.time()
        assemble_final_9x16(storyboard, effective_durations, master_audio_path, subtitles_path, end_card_9x16, film_9x16_path, base_duration=base_duration)
        latency_ms = int((time.time() - t0) * 1000)
        write_cache_sidecar(film_9x16_path, film_9x16_hash)
        log_run(
            stage="assemble",
            shot_id="film_9x16",
            model="ffmpeg-vertical-formatter",
            parameters={"aspect_ratio": "9:16", "total_duration": total_film_duration, "composition": "native_layered_1080x1080"},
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
