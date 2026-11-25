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

### 6.1 Target Audience & Core Intent
The short film *"የእናት ቅርስ፡ የፍቅርና የእንክብካቤ ሀብት (The Mother's Legacy)"* is designed for multi-generational families, diaspora communities, and young professionals navigating the friction between modern economic ambition and filial responsibility.

Its primary emotional intent is to spark contemplative reflection on eldercare, familial presence, and what constitutes enduring wealth. Rather than preaching, it uses a time-honored Ethiopian storytelling archetype to illustrate that physical, loving presence beside aging parents is an irreplaceable gift that money cannot substitute.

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

