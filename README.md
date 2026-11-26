# Heritage Short: AI Film Studio Pipeline
*የእናት ቅርስ፡ የፍቅርና የእንክብካቤ ሀብት (The Mother's Legacy)*

A reproducible, contract-driven AI short-film studio pipeline in Python designed for the **Heritage Short** challenge. [storyboard.json](file:///Users/ram/10/heritage_short/storyboard.json) acts as the single source of truth across script translation, narration generation, keyframe rendering, video motion synthesis, original score generation, and multi-format mastering.

Running one command (`make film`) validates the schema, checks SHA-256 sidecar hashes to bypass cached assets, executes only modified stages, logs every invocation to an append-only audit log ([runs.jsonl](file:///Users/ram/10/heritage_short/runs.jsonl)), and renders a broadcast-standard film in both **16:9 widescreen** (1920×1080) and **9:16 vertical** (1080×1920) formats.

---

## The Story: *The Mother's Legacy*

Set in the serene Ethiopian highlands, an elderly mother lives with her two sons who walk contrasting paths: the elder son pursues urban wealth, while the younger lives modestly by her side. When she falls gravely ill, the elder is consumed by city business, while the younger never leaves her bedside. Before passing, she entrusts them with an ancient carved wooden box to open together. Inside lies neither gold nor coins, but a single handwritten letter:

> *"ልጆቼ፣ እውነተኛ ሀብት በገንዘብ አይለካም፤ በፍቅርና በእንክብካቤ እንጂ..."*  
> *("My children, true wealth is not measured in money, but in love and care...")*

---

## Core Engineering Pillars

- **Single Source of Truth ([storyboard.json](file:///Users/ram/10/heritage_short/storyboard.json)):** The complete 9-shot narrative arc, camera motions, timing, Amharic voiceover, and English subtitles are locked in one declarative file.
- **Strict JSON Schema Validation:** Enforced via Draft-07 schema ([storyboard.schema.json](file:///Users/ram/10/heritage_short/schema/storyboard.schema.json)), validating shot count bounds (8–12), required fields, and motion enums prior to execution.
- **Deterministic Content-Addressable Caching:** SHA-256 `.hash` sidecars track model versions, prompts, seeds, durations, and upstream file binaries. Modifying one shot regenerates only that shot.
- **4K Sub-Pixel Anti-Jitter Ken Burns Motion:** Upscales keyframes to 4K (`3840x2160`) before executing mathematical camera moves (`zoom_in`, `zoom_out`, `pan_left`, `pan_right`) and downscales back to 1080p, completely eliminating frame shimmer.
- **Procedural 3-Layer Ethiopian Score Synthesis:** Generates a warm, cultural acoustic score (deep cello drone + rhythmic krar-style tremolo at 72 BPM + soft atmospheric pad) with smooth dynamic fades.
- **Dynamic Visual Duration Expansion:** If spoken Amharic voiceover exceeds `duration_sec`, visual clips automatically expand (`audio_duration + 0.5s`) to prevent speech clipping.
- **Broadcast Mastering:** Sidechain ducking compresses music by 12 dB under voiceover, mastered to **EBU R128** (`-16 LUFS`, `-1.5 dBTP`) with synchronized subtitles and a 3-second "Made with AI" end card.
- **Full Observability ([runs.jsonl](file:///Users/ram/10/heritage_short/runs.jsonl)):** Append-only audit log tracking timestamps, models, latencies, seeds, parameters, and costs.

---

## Deliverables

All deliverables build directly to `outputs/final/`:
- **16:9 Widescreen Master:** [outputs/final/film_16x9.mp4](file:///Users/ram/10/heritage_short/outputs/final/film_16x9.mp4) (1920×1080, ~79s)
- **9:16 Vertical Mobile Master:** [outputs/final/film_9x16.mp4](file:///Users/ram/10/heritage_short/outputs/final/film_9x16.mp4) (1080×1920, ~79s)
- **Radio Cut Editorial Preview:** [outputs/final/radio_cut.mp4](file:///Users/ram/10/heritage_short/outputs/final/radio_cut.mp4)
- **Master Soundtrack:** [outputs/final/soundtrack_master.wav](file:///Users/ram/10/heritage_short/outputs/final/soundtrack_master.wav)
- **Burned-In Subtitles:** [outputs/final/subtitles.srt](file:///Users/ram/10/heritage_short/outputs/final/subtitles.srt)

---

## Quickstart

### 1. Setup Environment
```bash
# Clone and enter directory
git clone <repo-url>
cd heritage_short

# One-command virtual environment & dependency setup
make setup
```

### 2. Configure Credentials (Optional)
```bash
cp .env.example .env
```
Fill in `GEMINI_API_KEY` and `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_API_TOKEN` for live cloud synthesis.  
*Note: If credentials are not set, the pipeline automatically runs with high-fidelity local synthesizers, guaranteeing 100% offline completion.*

### 3. Build Everything
```bash
# Validate contract and build final 16:9 and 9:16 films
make film
```

---

## Makefile Command Reference

| Target | Description |
| :--- | :--- |
| `make validate` | Validate `storyboard.json` against `schema/storyboard.schema.json`. |
| `make film` | Build full studio pipeline (`film_16x9.mp4` and `film_9x16.mp4`). |
| `make radio` | Rapid editorial preview (`radio_cut.mp4` with voiceover and ducked music). |
| `make keyframes` | Generate character sheet and shot keyframes with FLUX. |
| `make narration` | Generate per-shot Amharic voiceover with Gemini Flash TTS. |
| `make shots` | Ingest Wan 2.2 video clips or render 4K anti-jitter Ken Burns motions. |
| `make music` | Ingest ACE-Step audio or synthesize 3-layer modal score candidates. |
| `make kaggle-bundle` | Package `storyboard.json` and keyframe PNGs into `kaggle_inputs.zip`. |
| `make import-kaggle` | Merge `kaggle_runs.jsonl` into local `runs.jsonl` without duplicates. |
| `make clean-cache` | Clear `.hash` sidecars and final outputs, preserving raw media. |
| `make clean` | Deep clean of all generated intermediate media. |

---

## Documentation Index

- [DESIGN.md](file:///Users/ram/10/heritage_short/DESIGN.md): Audience intent, narrative pacing, User Test 1 feedback, and design decisions.
- [ARCHITECTURE.md](file:///Users/ram/10/heritage_short/ARCHITECTURE.md): Technical pipeline architecture, DAG flow, stage contracts, and fallback hierarchy.
- [EXPERIMENTS.md](file:///Users/ram/10/heritage_short/EXPERIMENTS.md): 10 structured engineering experiments (Hypothesis → Change → Result).
- [FAILURES.md](file:///Users/ram/10/heritage_short/FAILURES.md): Documented failures, Kaggle GPU OOM incidents, root causes, and mitigations.
- [COSTS.md](file:///Users/ram/10/heritage_short/COSTS.md): Measured latencies, Kaggle GPU sunk time, production economics, and SaaS comparisons.
- [ETHICS.md](file:///Users/ram/10/heritage_short/ETHICS.md): Cultural authenticity, familial consent, model licensing, and AI disclosure policy.
