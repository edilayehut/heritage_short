# Technical Architecture

## 1. System Pipeline Architecture

The pipeline processes data through sequential DAG stages where artifacts flow from top-level contracts down to mastered deliverables:

```mermaid
graph TD
    A[storyboard.json] -->|validate_storyboard| B(Schema Verification)
    B --> C[pipeline/script.py]
    B --> D[pipeline/keyframes.py]
    B --> E[pipeline/narration.py]
    B --> F[pipeline/music.py]
    
    D -->|outputs/keyframes/*.png| G[pipeline/shots.py]
    H[outputs/video_raw/*.mp4] -.->|Wan 2.2 Ingest| G
    
    E -->|outputs/narration/*.wav| I[pipeline/assemble.py]
    F -->|outputs/final/music_track.wav| I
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

## 2. Module Responsibilities

### `pipeline/utils.py`
- **`validate_storyboard()`:** Implements Draft-07 schema validation, checking string lengths, enum bounds, and cross-field duration arithmetic.
- **`compute_sha256()`:** Generates canonical JSON digests and cascades upstream file binary hashes.
- **`is_cached()` & `write_cache_sidecar()`:** Manages `.hash` sidecars and suppresses duplicate runs.
- **`retry_with_backoff()`:** Wraps HTTP client calls with exponential delay (`delay = initial * (factor ^ attempt)`).
- **`run_ffmpeg()`:** Auto-discovers bundled static binaries from `imageio-ffmpeg` or system PATH.
- **`log_run()`:** Appends structured execution metrics to `runs.jsonl`.

### `pipeline/script.py`
- Direct interface to `gemini-3.8-flash`.
- Translates cultural prose into target languages (e.g., English to Amharic) while maintaining poetic meter and timing.

### `pipeline/narration.py`
- Queries Gemini 3.8 Flash TTS for expressive audio synthesis.
- Outputs 44.1 kHz 16-bit PCM WAV tracks per shot.
- Employs harmonic vocal proxy fallback when network or API credentials are not provided.

### `pipeline/keyframes.py`
- Manages visual consistency by first generating a master character sheet (`character_sheet.png`) and passing its descriptor into subsequent shot prompts.
- Queries Cloudflare Workers AI `@cf/black-forest-labs/flux-1-schnell`.
- Automatically renders high-res visual proxies when offline.

### `pipeline/shots.py`
- Standardizes pre-rendered video clips from Wan 2.2 TI2V-5B (Kaggle GPU export).
- If clips are not present in `outputs/video_raw/`, computes smooth 25fps Ken Burns camera moves using FFmpeg's `zoompan` filter.

### `pipeline/music.py`
- Handles candidate soundtrack ingestion from ACE-Step 1.5.
- Implements fallback modal harmonic synthesizers producing atmospheric Ethiopian drones (D-A-D-F#) with dynamic envelope shaping.

### `pipeline/assemble.py`
- Orchestrates multi-track audio mixing with sidechain compression.
- Applies broadcast-compliant EBU R128 loudness normalization.
- Formats SRT subtitles and burns them into video streams.
- Renders 16:9 widescreen and 9:16 vertical orientation variants.
- Appends standardized 3-second "Made with AI" end card.

---

## 3. Observability Contract (`runs.jsonl`)

Every actual model execution writes a JSON line with the following strict structure:

| Field | Type | Description |
| :--- | :--- | :--- |
| `timestamp` | String (ISO 8601 UTC) | Exact invocation timestamp |
| `stage` | String | Pipeline stage (`keyframes`, `narration`, `shots`, `music`, `assemble`) |
| `shot_id` | String | Target shot identifier (e.g., `shot_01`, `character_sheet`, `all`) |
| `model` | String | Model identifier (e.g., `gemini-3.8-flash`, `@cf/black-forest-labs/flux-1-schnell`) |
| `parameters` | Object | Prompt length, duration, resolution, language |
| `seed` | Integer | Deterministic pseudorandom seed |
| `latency_ms` | Integer | Execution duration in milliseconds |
| `status` | String | Execution outcome (`success`, `fallback`, `failed`) |
| `estimated_cost_usd` | Float | Calculated API expense in USD |

*Note: Cache hits do not write to `runs.jsonl`, keeping the log clean for true GPU/API consumption audits.*
