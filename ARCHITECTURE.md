# Technical Architecture & Pipeline Specification

## 1. System Pipeline Architecture

The **Heritage Short Studio Pipeline** operates as a declarative, contract-driven Directed Acyclic Graph (DAG) where `storyboard.json` is the single source of truth across all creative and technical stages:

```mermaid
graph TD
    A[storyboard.json] -->|validate_storyboard| B(Draft-07 Schema Verification)
    B --> C[pipeline/script.py]
    B --> D[pipeline/keyframes.py]
    B --> E[pipeline/narration.py]
    B --> F[pipeline/music.py]
    
    D -->|outputs/keyframes/*.png| G[pipeline/shots.py]
    H[outputs/video_raw/*.mp4] -.->|Wan 2.2 Ingestion| G
    
    E -->|outputs/narration/*.wav| I[pipeline/assemble.py]
    F -->|outputs/music_raw/selected_score.wav| I
    G -->|outputs/shots/*.mp4| I
    
    I --> J[outputs/final/radio_cut.mp4]
    I --> K[outputs/final/film_16x9.mp4]
    I --> L[outputs/final/film_9x16.mp4]
    
    D -.->|log_run| M[(runs.jsonl)]
    E -.->|log_run| M
    G -.->|log_run| M
    F -.->|log_run| M
    I -.->|log_run| M
```

---

## 2. Stage Contracts & Module Responsibilities

### `schema/storyboard.schema.json`
- Strict Draft-07 JSON Schema.
- Enforces:
  - Top-level fields: `title`, `language`, `character_sheet_prompt`, `music_cue`, `total_duration_sec`.
  - `shots` array bounded strictly between 8 and 12 items.
  - Per-shot required properties: `id`, `duration_sec`, `visual_prompt`, `motion_prompt`, `narration_text`, `english_subtitle`, `seed`, `camera_motion`.
  - Strict enum constraint on `camera_motion`: `zoom_in`, `zoom_out`, `pan_left`, `pan_right`.
  - `additionalProperties: false` to reject uncontracted inputs.

### `pipeline/utils.py` (Core Engine Utilities)
- **Schema Validation (`validate_storyboard`):** Validates input contract before any stage runs, halting immediately with exact line errors on failure.
- **Deterministic Caching (`compute_sha256`, `is_cached`, `write_cache_sidecar`):** Generates SHA-256 digests of all stage inputs, prompts, seeds, durations, and upstream file binaries (`<output>.<ext>.hash`).
- **Resilience (`retry_with_backoff`):** Wraps external HTTP calls (Gemini API, Cloudflare Workers AI) with exponential backoff and jitter, handling HTTP 429 and transient 5xx errors.
- **Observability (`log_run`):** Appends structured audit records to `runs.jsonl` (omitted on cache hits).
- **FFmpeg Locator (`run_ffmpeg`):** Dynamically discovers static binaries from `imageio-ffmpeg` or host environment.

### `pipeline/narration.py` (Amharic Voiceover Engine)
- Queries `gemini-3.8-flash-tts` (Voice: `Puck`) with raw Amharic text in `contents[0].parts[0].text`.
- Standardizes incoming audio streams into clean 44.1 kHz 16-bit stereo PCM WAV files.
- Falls back to local harmonic voice formants when offline or uncredentialed.

### `pipeline/keyframes.py` (Visual Generation Engine)
- First synthesizes a shared character sheet (`character_sheet.png`) defining the elderly mother and two sons.
- Queries Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell` (4 steps).
- Transcodes raw image payloads into verified PNG files to prevent FFmpeg demuxer decoder faults.

### `pipeline/shots.py` (Video Motion Engine)
- **Primary:** Ingests raw video clips from `outputs/video_raw/{shot_id}.mp4` (Wan 2.2 TI2V-5B).
- **Fallback:** 4K Sub-Pixel Anti-Jitter Ken Burns Engine:
  - Pre-upscales keyframe to 4K (`3840x2160`) before `zoompan`.
  - Executes sub-pixel trajectory math in 4K coordinate space.
  - Downscales back to 1080p using bicubic filtering to eliminate jitter and edge stepping.
  - Applies subtle warm filmic grading (`eq=contrast=1.03:saturation=1.04`).

### `pipeline/music.py` (Score Synthesis Engine)
- Ingests external candidate audio or synthesizes 3 distinct cultural variations:
  - `candidate_01.wav`: Tizita Major Highland Drone (72 BPM).
  - `candidate_02.wav`: Anchihoye Emotional Minor Drone (68 BPM).
  - `candidate_03.wav`: Bati Pastoral Ambient Lilt (76 BPM).
- Automatically selects Candidate 1 as `selected_score.wav` and adapts length to match total film duration with smooth 2.5s head/tail fades.

### `pipeline/assemble.py` (Mastering & Delivery Engine)
- **Dynamic Visual Duration Expansion:** If spoken Amharic audio exceeds `duration_sec`, the video clip automatically expands to `audio_duration + 0.5s`, padding silence to guarantee zero audio clipping.
- **Sidechain Ducking:** Compresses background music by 12 dB under spoken voiceover (100ms attack, 600ms release).
- **Loudness Normalization:** Dual-pass **EBU R128** filter (`I=-16.0 LUFS`, `TP=-1.5 dBTP`, `LRA=11.0 LU`).
- **Subtitle Burn-In:** Clean Latin typography (`FontSize=16`, `MarginV=35`, subtle outline and shadow).
- **Dual Deliverables:** Builds widescreen `film_16x9.mp4`, vertical mobile `film_9x16.mp4`, and rapid editorial `radio_cut.mp4`, concluding with a 3-second "Made with AI" end card.

---

## 3. Fallback Hierarchy & Graceful Degradation

The pipeline enforces zero single-points-of-failure:

```text
┌───────────────────────────┐      TIMEOUT / OOM      ┌───────────────────────────────────┐
│ Cloudflare Workers AI FLUX│ ───────────────────────►│ Local FFmpeg Vignette & Keyframe  │
│ Keyframe Generator        │                         │ Visual Framing Proxy              │
└───────────────────────────┘                         └───────────────────────────────────┘

┌───────────────────────────┐      TIMEOUT / QUOTA    ┌───────────────────────────────────┐
│ Gemini 3.8 Flash TTS      │ ───────────────────────►│ Local FFmpeg Formant Speech       │
│ Amharic Voice Engine      │                         │ Harmonic Synthesizer              │
└───────────────────────────┘                         └───────────────────────────────────┘

┌───────────────────────────┐      FILE MISSING / OOM ┌───────────────────────────────────┐
│ Kaggle Wan 2.2 TI2V-5B    │ ───────────────────────►│ Local 4K Anti-Jitter Ken Burns    │
│ Diffusion Video Clips     │                         │ Mathematical Motion Engine        │
└───────────────────────────┘                         └───────────────────────────────────┘

┌───────────────────────────┐      FILE MISSING / ERR ┌───────────────────────────────────┐
│ Kaggle ACE-Step / MusicGen│ ───────────────────────►│ Local 3-Layer Procedural Harmonic │
│ AI Music Track            │                         │ Ethiopian Score Synthesizer       │
└───────────────────────────┘                         └───────────────────────────────────┘
```
