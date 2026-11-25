# Model Selection & Experiments

## 1. Model Matrix & Rationale

| Domain | Selected Model | Alternatives Evaluated | Selection Rationale |
| :--- | :--- | :--- | :--- |
| **Script & Translation** | `gemini-3.8-flash` | GPT-4o-mini, Claude 3.5 Haiku | Superior native Ge'ez Amharic language capability, cultural nuance, low latency, and high context stability. |
| **Narration / TTS** | `gemini-3.8-flash` TTS | ElevenLabs, Edge TTS, Coqui TTS | Direct multimodal audio response, controllable emotional cadence, native pronunciation of Ethiopian proper nouns. |
| **Keyframe Generation** | `@cf/black-forest-labs/flux-1-schnell` | SDXL Turbo, Midjourney v6 | High-speed (4-step) inference on Cloudflare Workers AI, zero cold-start delay, consistent character rendering. |
| **Video Generation** | Wan 2.2 TI2V-5B | Stable Video Diffusion, Kling AI, Luma Dream Machine | Open weights, excellent temporal coherence for character motion, runnable on Kaggle T4/P100 GPUs. |
| **Background Music** | ACE-Step 1.5 | Suno v3, Udio, AudioCraft | Open-source foundation model for acoustic and world music generation, controllable BPM and modal scales. |
| **Assembly & Grading** | FFmpeg 9.0 | MoviePy, DaVinci Resolve CLI | Native hardware acceleration, zero Python interpreter overhead, deterministic audio filtering and filtergraphs. |

---

## 2. Prompt Engineering Experiments

### A. Character Consistency Prompting (Kaldi)
- **Iteration 1:** `"Young Ethiopian man with goats in a forest"`
  - *Result:* Inconsistent age, shifting facial geometry between shots, clothing changing between modern shirts and historical robes.
- **Iteration 2:** `"Kaldi, 18 years old, Ethiopian shepherd, wearing ancient shamma, photorealistic"`
  - *Result:* Better clothing consistency, but lighting and hairstyle varied wildly.
- **Iteration 3 (Final in Storyboard):**
  - Character Sheet: `"Young Ethiopian shepherd named Kaldi, 18 years old, warm umber skin, dark curly hair, wearing traditional handwoven cotton shamma with subtle colorful border embroidery, leather shepherd pouch across torso, expressive curious amber-brown eyes, authentic 9th-century Ethiopian highland apparel, photorealistic cinematic lighting, 8k resolution, highly detailed."`
  - Per-shot injection: Each shot concatenates the character sheet prompt with specific scene lighting cues, stabilizing face and apparel across the 8-shot arc.

---

## 3. Video Motion Strategy (Wan 2.2 & Ken Burns)

When Wan 2.2 video clips are ingested:
- **Seed Matching:** Seeds from `storyboard.json` are mirrored into the Kaggle Wan 2.2 notebook to maintain reproducible motion dynamics.
- **Motion Prompts:** Explicitly instruct the diffusion sampler to produce gentle camera moves rather than radical scene transitions.

When Ken Burns fallback is active:
- Linear and smooth exponential zoom formulas (`1.0 + step * on`) prevent jarring acceleration.
- Center-point offsets maintain rule-of-thirds composition throughout panning and zooming.
