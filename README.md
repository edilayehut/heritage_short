# Heritage Short: AI Film Studio Pipeline

A reproducible, contract-driven AI short-film studio pipeline in Python designed for the **Heritage Short** challenge. `storyboard.json` acts as the single source of truth across scriptwriting, narration generation, keyframe rendering, video synthesis, audio mastering, and multi-format video assembly.

Running one command (`make film`) validates the storyboard schema, evaluates input hashes to skip cached assets, executes only modified stages, logs every model call to an append-only JSONL audit log, and renders a 60–90 second short film in both **16:9 widescreen** (1920×1080) and **9:16 vertical** (1080×1920) formats.

---

## Highlights

- **Single Source of Truth (`storyboard.json`):** Entire film timeline, visual prompts, motion guides, camera motions, narration scripts, and subtitles defined in one declarative file.
- **Strict JSON Schema Validation:** Powered by `jsonschema` (Draft-07), enforcing shot counts (8–12), durations (60–90s total), camera motions (`zoom_in`, `zoom_out`, `pan_left`, `pan_right`), and field structures before any execution begins.
- **Deterministic Input-Hash Caching:** SHA-256 sidecar hashes (`.hash`) track model parameters, seeds, prompts, and upstream file digests. Changing a single shot regenerates only that shot and re-runs assembly (`[CACHE HIT]` logged for untouched assets).
- **Graceful Fallbacks:** If API keys or external GPU environments (Kaggle Wan 2.2 TI2V-5B, ACE-Step 1.5) are unavailable, automated Ken Burns pan-and-zoom synthesis and FFmpeg modal audio generators ensure the pipeline never breaks.
- **Broadcast Audio Standards:** Sidechain compressor automatically ducks background music during spoken voiceover, normalized to **EBU R128** standards (`-16 LUFS`, `-1.5 dB TP`).
- **Multi-Format Delivery:** Produces `radio_cut.mp4` for rapid editorial iteration, plus `film_16x9.mp4` and `film_9x16.mp4` with burned-in English subtitles and a mandatory 3-second "Made with AI" end card.
- **Full Observability (`runs.jsonl`):** Structured append-only audit trail logging every external model invocation, latency, parameters, seeds, and USD costs.

---

## Directory Structure

```text
heritage_short/
├── Makefile                      # Studio automation targets (validate, radio, film, clean-cache)
├── .env.example                  # Environment variables template
├── .gitignore                    # Git ignore for venv, env secrets, and heavy media
├── requirements.txt              # Core Python dependencies
├── storyboard.json               # Canonical 8-shot storyboard (75 seconds, Ethiopian Buna story)
├── schema/
│   └── storyboard.schema.json    # Strict JSON Schema contract
├── pipeline/
│   ├── __init__.py
│   ├── utils.py                  # Schema validator, SHA-256 caching, retries, logger, FFmpeg
│   ├── script.py                 # Gemini 3.8 Flash drafting & cultural translation
│   ├── narration.py              # Gemini 3.8 Flash TTS / speech synthesis
│   ├── keyframes.py              # Cloudflare Workers AI FLUX character sheet & keyframes
│   ├── shots.py                  # Wan 2.2 TI2V-5B video ingestion & Ken Burns fallback
│   ├── music.py                  # ACE-Step 1.5 music ingestion & modal highland synthesizer
│   └── assemble.py               # FFmpeg multi-format master assembler & ducking engine
├── outputs/
│   ├── narration/                # Per-shot audio voiceovers (*.wav + *.wav.hash)
│   ├── keyframes/                # Character reference sheet & shot keyframes (*.png + *.hash)
│   ├── video_raw/                # Raw external Wan 2.2 clips (*.mp4)
│   ├── shots/                    # Standardized shot video clips (*.mp4 + *.hash)
│   ├── music_raw/                # Candidate BGM audio tracks (*.wav)
│   └── final/                    # radio_cut.mp4, film_16x9.mp4, film_9x16.mp4, subtitles.srt
├── runs.jsonl                    # Append-only structured model invocation audit log
├── README.md                     # Studio pipeline overview and quickstart
├── DESIGN.md                     # Engineering decisions, contract design, and caching model
├── ARCHITECTURE.md               # Technical pipeline architecture and data flow
├── EXPERIMENTS.md                # Model selection benchmarks and prompt iterations
├── FAILURES.md                   # Edge cases, failure modes, and mitigation strategies
├── COSTS.md                      # Production economics and API cost breakdown
└── ETHICS.md                     # AI disclosure, cultural authenticity, and copyright policy
```

---

## Quickstart

### 1. Prerequisites
- Python 3.10+
- FFmpeg (bundled automatically via `imageio-ffmpeg` or installed in system PATH)

### 2. Setup Environment
```bash
# Clone the repository
git clone <repo-url>
cd heritage_short

# Create virtual environment and install requirements
make setup
```

### 3. Configure API Credentials (Optional for Smoke Tests)
Copy `.env.example` to `.env` and fill in API keys if calling live cloud services:
```bash
cp .env.example .env
```
- `GEMINI_API_KEY`: For Gemini 3.8 Flash script translation and TTS narration.
- `CLOUDFLARE_ACCOUNT_ID` & `CLOUDFLARE_API_TOKEN`: For Workers AI FLUX keyframe generation.

*Note: If no API keys are configured, the pipeline automatically activates its deterministic FFmpeg fallbacks for visual keyframes and audio speech synthesis.*

---

## Available Make Targets

| Target | Description |
| :--- | :--- |
| `make validate` | Validate `storyboard.json` against `schema/storyboard.schema.json`. |
| `make radio` | Generate keyframes, narration, music, and assemble `radio_cut.mp4`. |
| `make film` | Run the complete pipeline end-to-end (16:9 and 9:16 deliverables). |
| `make keyframes` | Generate character sheet and shot keyframes with FLUX. |
| `make narration` | Generate per-shot audio narration voiceovers. |
| `make shots` | Ingest Wan 2.2 video clips or compute Ken Burns animations. |
| `make music` | Process ACE-Step audio or synthesize modal background drone. |
| `make clean-cache` | Clear `.hash` sidecars and final outputs, keeping raw media. |
| `make clean` | Deep clean of all generated intermediate assets. |

---

## Storyboard Contract

Every shot in `storyboard.json` defines:
```json
{
  "id": "shot_01",
  "duration_sec": 9,
  "visual_prompt": "Panoramic dawn over the misty ancient cloud forest of Kaffa, southwestern Ethiopia...",
  "motion_prompt": "Slow aerial push-in through ancient trees as morning mist dissolves in golden sunbeams.",
  "narration_text": "በጥንታዊቷ የካፋ ምድር፣ ጭጋጋማ በሆኑት ደኖች ውስጥ፣ የሰው ልጅ ታሪክን የቀየረ ምስጢር ተደብቆ ነበር።",
  "english_subtitle": "In the ancient highlands of Kaffa, amidst misty cloud forests, lay a secret that would awaken the world.",
  "seed": 10101,
  "camera_motion": "zoom_in"
}
```

Modifying `visual_prompt` in `shot_01` will selectively invalidate `outputs/keyframes/shot_01.png.hash` and `outputs/shots/shot_01.mp4.hash`, leaving `shot_02` through `shot_08` fully cached.
