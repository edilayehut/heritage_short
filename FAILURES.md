# Failures, Edge Cases & Mitigations

## 1. Observed Failure Modes

### Failure 1: FFmpeg Filter Syntax with Fractional Frame Rates
- **Symptom:** In `zoompan`, using `on/d` resulted in `Invalid argument` errors because `d` is not exposed as an evaluated variable in the zoom expression parameter.
- **Root Cause:** FFmpeg's `zoompan` parser only exposes `in`, `on`, `iw`, `ih`, `zoom`, and `pzoom` inside the `z` formula string.
- **Mitigation:** Computed exact step constants (`step = delta / total_frames`) in Python before formatting the filter string:
  ```python
  step_zoom = 0.25 / total_frames
  z_expr = f"min(1.0 + {step_zoom:.6f}*on, 1.30)"
  ```

### Failure 2: Amharic Script Rendering in Direct Video Burn-In
- **Symptom:** Non-Unicode or incomplete system font stacks render Ge'ez characters (የካፋ ምድር) as unreadable boxes ("tofu") when burned via generic `drawtext`.
- **Root Cause:** Standard FFmpeg fonts on minimal Linux/macOS environments lack the `Abyssinica SIL` or `Noto Sans Ethiopic` glyph tables.
- **Mitigation:** Split audio narration and visual subtitles:
  - Narration audio speaks native Amharic via Gemini TTS.
  - Subtitles are generated in English from the `english_subtitle` storyboard field using standard Latin typography (`Arial`/`Helvetica` font stack in libass).

### Failure 3: Rate Limiting on External Model APIs (HTTP 429)
- **Symptom:** Rapid batch invocation of 8 keyframe calls triggered Cloudflare Workers AI concurrency limits.
- **Mitigation:** Built `retry_with_backoff()` in `pipeline/utils.py` with exponential backoff and jitter, catching status code 429 and transient 500/503 errors across 3 retry attempts.

### Failure 4: Audio Clipping During Sidechain Ducking
- **Symptom:** Adding narration on top of ducked music produced momentary digital clipping above 0.0 dBFS.
- **Mitigation:** Routed the composite audio stream through the EBU R128 `loudnorm` filter with True Peak limiting (`TP=-1.5`), eliminating inter-sample peaks.

### Failure 5: Gemini TTS Reading English Prompt Wrappers Aloud
- **Symptom:** In `radio_cut.mp4`, between some shots, an English voice spoke: *"Perform voiceover narration in Amharic for the following text. Speak with emotional resonance, clarity, and authentic pacing:"* prior to reading the Amharic text.
- **Root Cause:** Gemini dedicated TTS endpoints (`gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts`) are pure synthesis engines rather than conversational chat models. When prompt instructions are bundled into `contents[0].parts[0].text`, the model synthesizes every character verbatim, verbalizing the English instructions.
- **Fix:** Stripped the prompt wrapper completely from `contents`, passing only raw stripped Amharic `narration_text`. Standardized incoming audio stream handling with `.wav` extensions to ensure clean FFmpeg demuxing, and regenerated all narration tracks with `--force`.

---

## 2. Edge Case Matrix

| Edge Case | Potential Impact | Automated Pipeline Behavior |
| :--- | :--- | :--- |
| **Duration Mismatch** | Total storyboard duration doesn't match shot sum | `validate_storyboard()` raises explicit `ValueError` before any stage runs. |
| **Missing Raw Video** | Wan 2.2 export was not downloaded from Kaggle | `pipeline/shots.py` detects absence of `outputs/video_raw/{shot_id}.mp4` and triggers Ken Burns fallback. |
| **Missing API Keys** | Running in offline or CI environment | `keyframes.py` and `narration.py` fall back to local FFmpeg image/audio synthesis. |
| **Zero-Length Shot** | Division by zero in frame calculation | Schema enforces `duration_sec >= 1.0` and `integer` seeds. |
| **Cache Collision** | Two shots share identical prompts but different seeds | SHA-256 payload incorporates `seed`, ensuring distinct cache keys. |
