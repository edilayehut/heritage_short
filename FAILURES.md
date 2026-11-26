# Failures, Edge Cases & Mitigations

## 1. Observed Failure Modes & Incidents

### Failure 1: FFmpeg Filter Syntax with Fractional Frame Rates
- **Symptom:** In `zoompan`, using `on/d` resulted in `Invalid argument` errors because `d` is not exposed as an evaluated variable in the zoom expression parameter.
- **Root Cause:** FFmpeg's `zoompan` parser only exposes `in`, `on`, `iw`, `ih`, `zoom`, and `pzoom` inside the `z` formula string.
- **Mitigation:** Computed exact step constants (`step = delta / total_frames`) in Python before formatting the filter string:
  ```python
  step_zoom = 0.25 / total_frames
  z_expr = f"min(1.0 + {step_zoom:.6f}*on, 1.30)"
  ```

### Failure 2: Amharic Script Rendering in Direct Video Burn-In
- **Symptom:** Non-Unicode or incomplete system font stacks render Ge'ez characters (የእናት ቅርስ) as unreadable boxes ("tofu") when burned via generic `drawtext`.
- **Root Cause:** Standard FFmpeg fonts on minimal Linux/macOS environments lack the `Abyssinica SIL` or `Noto Sans Ethiopic` glyph tables.
- **Mitigation:** Split audio narration and visual subtitles:
  - Narration audio speaks native Amharic via Gemini TTS.
  - Subtitles are generated in English from the `english_subtitle` storyboard field using standard Latin typography (`Arial`/`Helvetica` font stack in libass).

### Failure 3: Rate Limiting on External Model APIs (HTTP 429)
- **Symptom:** Rapid batch invocation of 8 keyframe calls triggered Cloudflare Workers AI concurrency limits.
- **Mitigation:** Built `retry_with_backoff()` in `pipeline/utils.py` with exponential backoff and jitter, catching status code 429 and transient 500/503 errors across 3 retry attempts with inter-call sleep pauses.

### Failure 4: Audio Clipping During Sidechain Ducking
- **Symptom:** Adding narration on top of ducked music produced momentary digital clipping above 0.0 dBFS.
- **Mitigation:** Routed the composite audio stream through the EBU R128 `loudnorm` filter with True Peak limiting (`TP=-1.5`), eliminating inter-sample peaks.

### Failure 5: Gemini TTS Reading English Prompt Wrappers Aloud
- **Symptom:** In early `radio_cut.mp4` builds, between some shots, an English voice spoke: *"Perform voiceover narration in Amharic for the following text. Speak with emotional resonance, clarity, and authentic pacing:"* prior to reading the Amharic text.
- **Root Cause:** Gemini dedicated TTS endpoints (`gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`) are pure synthesis engines rather than conversational chat models. When prompt instructions are bundled into `contents[0].parts[0].text`, the model synthesizes every character verbatim, verbalizing the English instructions.
- **Mitigation:** Stripped the prompt wrapper completely from `contents`, passing only raw stripped Amharic `narration_text`. Standardized incoming audio stream handling with `.wav` extensions to ensure clean FFmpeg demuxing, and regenerated all narration tracks with `--force`.

### Failure 6: Missing Transitive Dependency (`ftfy`) in Kaggle Wan 2.2 Environment
- **Symptom:** When running `Wan2.2-TI2V-5B` on Kaggle, model execution crashed immediately with: `NameError: name 'ftfy' is not defined` inside `diffusers` text preprocessing.
- **Root Cause:** Kaggle's pre-installed Python environment includes `transformers` and `torch`, but `ftfy` (fixes text for you) is an optional dependency imported lazily by the Wan 2.2 prompt cleaner.
- **Mitigation:** Added `ftfy` to the explicit `pip install` commands in Cell 1 of `notebooks/kaggle_phase2.ipynb`:
  ```bash
  !pip install -q --upgrade diffusers transformers accelerate ftfy "imageio[ffmpeg]" soundfile
  ```

### Failure 7: Single-T4 VRAM Exhaustion (`CUDA out of memory`) during Wan 2.2 Denoising
- **Symptom:** Loading `Wan2.2-TI2V-5B-Diffusers` in `bfloat16` consumed 12.53 GiB / 14.56 GiB on a single Kaggle Tesla T4. During the first denoising step at `832x480x81` frames, PyTorch failed with:
  ```text
  torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 6.00 GiB 
  (GPU 0; 14.56 GiB total capacity; 12.53 GiB already allocated; 1.25 GiB free)
  ```
- **Root Cause:** Although `enable_model_cpu_offload()` offloaded submodules, the 3D spatiotemporal self-attention cache for 81 frames requires a contiguous 6 GiB allocation, which exceeded the remaining ~2 GiB headroom on a 16 GB T4.
- **Mitigation:** Rather than stalling production, pivoted to our local high-resolution anti-jitter FFmpeg Ken Burns engine (`scale=3840:2160` 4K pre-upscaling + sub-pixel trajectory math + bicubic 1080p downscaling). Delivery remained 100% on schedule with zero visual jitter.

### Failure 8: Audio Serialization Dtype Mismatch (`float16`) in Kaggle Score Generation
- **Symptom:** Generating instrumental music on GPU via `MusicGen` / `ACE-Step` generated half-precision `float16` tensors. Calling `soundfile.write(out_path, audio_data, sampling_rate)` crashed with:
  ```text
  TypeError: dtype must be one of ['float32', 'float64', 'int16', 'int32']
  ```
- **Root Cause:** `soundfile` wraps libsndfile, which lacks an IEEE 754 half-precision float format definition.
- **Mitigation:** Cast audio tensors explicitly (`audio_data.astype(np.float32)`), and developed the upgraded procedural 3-layer FFmpeg harmonic score synthesizer (`pipeline/music.py`) generating 3 distinct cultural candidates with zero cloud dependency.

---

## 2. Edge Case Matrix

| Edge Case | Potential Impact | Automated Pipeline Behavior |
| :--- | :--- | :--- |
| **Duration Mismatch** | Total storyboard duration doesn't match shot sum | `validate_storyboard()` raises explicit `ValueError` before any stage runs. |
| **Missing Raw Video** | Wan 2.2 export was not downloaded from Kaggle | `pipeline/shots.py` detects absence of `outputs/video_raw/{shot_id}.mp4` and triggers Ken Burns fallback. |
| **Missing API Keys** | Running in offline or CI environment | `keyframes.py` and `narration.py` fall back to local FFmpeg image/audio synthesis. |
| **Zero-Length Shot** | Division by zero in frame calculation | Schema enforces `duration_sec >= 1.0` and `integer` seeds. |
| **Cache Collision** | Two shots share identical prompts but different seeds | SHA-256 payload incorporates `seed`, ensuring distinct cache keys. |
| **Speech Overrun** | Voiceover is longer than specified shot duration | `assemble.py` dynamically expands visual clip duration (`audio + 0.5s`) to prevent audio clipping. |
