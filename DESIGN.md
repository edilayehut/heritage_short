# Pipeline Design Document

## 1. Core Philosophy: Contract-Driven Media Synthesis

Traditional AI filmmaking pipelines frequently suffer from brittle coupling: prompts scattered across notebook cells, ad-hoc file naming conventions, undocumented manual edits in video editors, and unpredictable non-reproducible outcomes.

The **Heritage Short Studio Pipeline** resolves this through three architectural pillars:
1. **Single Source of Truth (`storyboard.json`):** The entire creative and technical vision is locked inside a validated JSON contract.
2. **Deterministic Input-Hash Sidecars:** Content addressability ensures that computation is spent only on assets whose inputs have changed.
3. **Graceful Degradation & Fallbacks:** Missing external GPUs or expired API quotas degrade to local synthetic proxies rather than crashing the build.

---

## 2. The Storyboard Contract Specification

The JSON contract enforces both schema compliance and semantic video constraints:
- **Duration Enveloping:** Total film duration is bounded between 60 and 90 seconds (the default sample is calibrated to 75 seconds + 3-second end card).
- **Shot Count:** Between 8 and 12 shots, balancing narrative rhythm with visual variety.
- **Explicit Motion Enums:** Restricting `camera_motion` to `zoom_in`, `zoom_out`, `pan_left`, and `pan_right` ensures deterministic mapping to video diffusion model conditioning and mathematical Ken Burns trajectory generation.
- **Cultural Dual-Track Script:** Preserves native voiceover narration (`narration_text` in Ge'ez Amharic script) while maintaining synchronized `english_subtitle` for international audience accessibility.

```text
┌────────────────────────────────────────────────────────┐
│                   storyboard.json                      │
├────────────────────────────────────────────────────────┤
│ title, language, character_sheet_prompt, music_cue     │
│ shots: [                                               │
│   id, duration_sec, visual_prompt, motion_prompt,      │
│   narration_text, english_subtitle, seed, camera_motion│
│ ]                                                      │
└────────────────────────────────────────────────────────┘
```

---

## 3. Deterministic Input-Hash Caching Strategy

Every pipeline stage hashes its complete set of parameters and upstream file dependencies before performing work:

```python
input_payload = {
    "stage": stage_name,
    "model": model_identifier,
    "shot_id": shot_id,
    "parameters": stage_parameters,
    "seed": seed,
}
current_hash = compute_sha256(input_payload, upstream_files=[dependency_path])
```

### Sidecar Invalidation Rules
1. **Output Exists & Hash Matches:**
   - Generation is bypassed.
   - `[CACHE HIT] <stage> <shot_id>` is emitted to stdout.
   - Zero lines are added to `runs.jsonl`.
2. **Output Missing OR Hash Differs:**
   - The stage executes.
   - The new SHA-256 digest is written to `<filename>.<ext>.hash`.
   - Execution metrics are appended to `runs.jsonl`.
3. **Downstream Cascade:**
   - Modifying a keyframe's `visual_prompt` updates `keyframes/shot_01.png.hash`.
   - Because `shots/shot_01.mp4` incorporates the upstream keyframe digest into its input hash, the video shot is automatically re-rendered.
   - Assembly stage notices modified shot hashes and updates the final film deliverables.

---

## 4. Multi-Layer Resilience & Fallbacks

Cloud APIs and external compute clusters can fail due to network partitions, quota exhaustion, or rate limits. The pipeline is designed for uninterrupted continuous integration:

```text
┌─────────────────┐       FAIL / NO KEY       ┌──────────────────────┐
│ Cloudflare FLUX │ ─────────────────────────►│ FFmpeg Vignette &    │
│ Workers AI      │                           │ Visual Framing Proxy │
└─────────────────┘                           └──────────────────────┘

┌─────────────────┐       FAIL / NO KEY       ┌──────────────────────┐
│ Gemini 3.8      │ ─────────────────────────►│ FFmpeg Vocal Formant │
│ Flash TTS       │                           │ Speech Drone Synth   │
└─────────────────┘                           └──────────────────────┘

┌─────────────────┐       FILE MISSING        ┌──────────────────────┐
│ Kaggle Wan 2.2  │ ─────────────────────────►│ FFmpeg Math Ken Burns│
│ TI2V-5B Video   │                           │ Pan & Zoom Engine    │
└─────────────────┘                           └──────────────────────┘

┌─────────────────┐       FILE MISSING        ┌──────────────────────┐
│ ACE-Step 1.5    │ ─────────────────────────►│ Modal Highland D-A-D │
│ AI Music Track  │                           │ Acoustic Drone Synth │
└─────────────────┘                           └──────────────────────┘
```

---

## 5. Audio Mastering Standards

Sound balance is automated according to broadcast specifications:
1. **Sidechain Ducking:**
   - Narration audio acts as the control signal against the background music track.
   - When speech is detected, music volume is compressed by ~12 dB with a 100ms attack and 600ms release, preventing speech masking.
2. **EBU R128 Loudness Normalization:**
   - Integrated Loudness Target: `-16.0 LUFS`
   - True Peak Maximum: `-1.5 dBTP`
   - Loudness Range (LRA): `11.0 LU`
   - Applied via FFmpeg's dual-pass `loudnorm` filter for uniform playback across mobile devices and home theaters.

---

## 6. Audience Intent, Narrative Rhythm & Thematic Architecture

### 6.1 Target Audience & Viewing Context
- **Target Audience:** Ethiopian family members (parents, siblings, extended relatives across generations) and young Ethiopian diaspora/tech peers.
- **Viewing Context:** Distributed across mobile devices via messaging channels like WhatsApp and Telegram (optimized for `9:16` vertical video), and shared on YouTube or desktop monitors (cinematic `16:9` widescreen).
- **Intended Emotional Takeaway:** Warmth, quiet reflection, and a gentle reminder that genuine presence, loving attention, and filial care for aging parents fundamentally outweigh material accumulation.

### 6.2 Narrative Arc & Pacing (75s Runtime + 3s End Card)
The narrative is calibrated across 9 shots (averaging 8.3 seconds per shot) to provide deliberate, unhurried emotional pacing:

| Act | Shot IDs | Narrative Function | Duration | Emotional Beat |
|---|---|---|---|---|
| **Act I: Divergence** | `shot_01`, `shot_02` | Rural homestead grounding; contrast between urban wealth and humble rural filial life | 16s (8s + 8s) | Calm, observational, contrast |
| **Act II: Crisis & Covenant** | `shot_03`, `shot_04`, `shot_05` | Grave maternal illness, elder's absence vs. younger's bedside care; entrusting the antique box | 25s (9s + 8s + 8s) | Intimacy, gravity, sacred trust |
| **Act III: Catharsis** | `shot_06`, `shot_07`, `shot_08` | Funeral passing, unlatching the box, discovery of the letter, bitter tears of realization | 25s (8s + 8s + 9s) | Somber sorrow, shock, moral catharsis |
| **Coda: Unity** | `shot_09` | Twilight reconciliation under the stars; direct philosophical appeal to the viewer | 9s | Reconciliation, warmth, universal resonance |

### 6.3 Dynamic Visual Duration Expansion
Natural Amharic speech cadence requires rhythmic breathing room to preserve emotional resonance. When synthesized TTS audio exceeds the base `duration_sec` specified in the contract:
- The assembly engine dynamically calculates `effective_duration = audio_duration + 0.5s`.
- Both Ken Burns video synthesis and timeline cut markers expand automatically.
- Audio tracks are padded with calibrated silence (`apad`), guaranteeing zero drift across video concatenations and subtitle synchronization.

---

## 7. User Testing & Iterative Design

### 7.1 User Test 1: Radio Cut & Early Keyframe Review
We screened the early radio-cut preview and keyframe assembly with 3 representative target viewers across Addis Ababa and the Ethiopian diaspora:

1. **Tester 1 (Older Sister, 34, Addis Ababa — watched on mobile):**
   - *Feedback:* Felt the native Amharic voiceover cadence and emotional weight landed very well. However, noted that extra background figures in a couple of scene generations diluted the private, intimate focus of the family drama.
2. **Tester 2 (Close Friend / Peer, 28, Addis Ababa — watched on laptop):**
   - *Feedback:* Praised the narrative arc and the warm tone of the voiceover, but pointed out that the burned-in English subtitles were oversized (`FontSize=22-24`), dominating the lower third and obscuring visual compositions.
3. **Tester 3 (Cousin, 31, Diaspora — watched on phone):**
   - *Feedback:* Connected immediately with the story's moral core regarding distance and eldercare. Confirmed that tighter, crowd-free character framing and subtler subtitles would give the film a significantly more cinematic feel.

### 7.2 Changes Implemented After User Test 1
1. **Strict Character Count Constraints in `storyboard.json`:**
   - Rewrote `character_sheet_prompt` and every single `visual_prompt` to strictly enforce character boundaries:
     - Shot 1: Exactly 1 person (the elderly mother alone outside her cottage).
     - Shot 2: Exactly 2 people (elder son on left, younger son on right, no city crowds).
     - Shot 3: Exactly 2 people (elderly mother and younger son at bedside, empty doorway).
     - Shots 4, 5: Exactly 3 people (mother and two sons, private domestic room).
     - Shots 6, 8, 9: Exactly 2 people (two brothers alone, no funeral crowds or bystanders).
     - Shot 7: 0 people (macro still-life of the open wooden box and letter).
2. **Subtitle Typography Refinement in `pipeline/assemble.py`:**
   - Reduced subtitle `FontSize` from `24`/`22` down to `16` (a ~27–33% reduction).
   - Set `MarginV=35` with subtle `Outline=1` and `Shadow=1` for balanced legibility without visual obstruction on both 16:9 and 9:16 viewports.

### 7.3 User Test 2: Near-Final Cut Review (3 Reviewers)
We screened the near-final master cuts (`outputs/final/film_16x9.mp4` and `outputs/final/film_9x16.mp4` at `79.43s` total duration, featuring 4K sub-pixel anti-jitter Ken Burns motion, 3-layer Tizita score, and visible 3-second *"Made with AI"* end card) with 3 viewers:

1. **Tester 1 (Mobile Viewer, Telegram, iPhone 14 Pro — Addis Ababa):**
   - *Feedback:* Loved the Amharic vocal pacing and the emotional swell of the Tizita krar score during the letter reveal. However, noted that in the vertical mobile cut (`film_9x16.mp4`), side-by-side scenes (like Shot 2 where the two brothers are contrasted and Shot 5 bedside) were severely cropped on the sides, cutting out parts of the elder brother and younger brother's hands.
2. **Tester 2 (Desktop / Cinema Viewer, 1440p Monitor — Addis Ababa):**
   - *Feedback:* Praised the visual texture, warm grade, and clear English subtitles. Pointed out that in `16:9`, the vertical center-crop combined with aggressive zoom (`1.20–1.26x`) chopped off the top of the mother's head and forehead in Shots 3 and 5, giving a claustrophobic, poorly framed sensation.
3. **Tester 3 (Diaspora Viewer, WhatsApp Mobile — Washington D.C.):**
   - *Feedback:* Confirmed that the 3-second *"Made with AI"* end card at the tail was crisp and legible. Emphasized that for mobile social sharing, having the characters' full faces and gestures visible without any edge cropping is critical for the moral drama to hit home.

### 7.4 Changes Implemented After User Test 2
1. **Gentle Zoom Amplitude & Upper-Third Headroom Bias (`pipeline/shots.py`):**
   - Reduced `zoompan` magnification range from aggressive zoom (`1.15–1.26x`) to subtle cinematic drift: `z = 1.00 → 1.06` max for `zoom_in`, `1.06 → 1.00` for `zoom_out`, and `z = 1.04` for lateral pans.
   - Shifted pre-zoom vertical crop from centered (`0.50`) to upper-third biased (`y = 0.35 * (in_h - out_h)`).
   - Configured `zoompan` vertical center to `y = 0.38 * (ih - ih/zoom)`, guaranteeing characters' heads, foreheads, and traditional netela headscarves have generous headroom and are never clipped in 16:9 widescreen.
2. **Native 1:1 → 9:16 Layered Composition (`pipeline/shots.py` & `pipeline/assemble.py`):**
   - Deprecated center-cropping `16:9` down to `9:16` (which discarded ~70% of the square composition and clipped lateral subjects).
   - Implemented native `1080x1920` layered rendering directly from `1024x1024` keyframes:
     - Full-bleed softly blurred, dimmed background canvas (`boxblur=25:5`, `eq=brightness=-0.18`).
     - Centered full-width `1080x1080` animated shot (`z = 1.00 → 1.05`, `y = 420..1500`), preserving 100% of all characters, hands, and props.
     - Positioned English subtitles in the dedicated lower-third dark space (`MarginV=180`, `FontSize=22`) with zero occlusion over the character action.

