# Cost Analysis & Production Economics

## 1. Per-Film Production Cost Breakdown (75-Second Heritage Short)

The table below breaks down the measured API and compute costs for producing a complete 75-second film (9 shots + 3s end card) using the primary cloud models and local fallback engines:

| Stage | Model / Service | Units / Calls | List Price | Estimated Cost (USD) | Actual Spend (USD) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Script Translation** | Gemini 3.8 Flash | 2 calls (~1,800 tokens) | \$0.15 / 1M tokens | \$0.0003 | \$0.00 (Free Tier) |
| **Narration (TTS)** | Gemini 3.8 Flash TTS | 9 shots (~70s audio) | \$0.0001 / shot | \$0.0009 | \$0.00 (Free Tier) |
| **Keyframes** | Cloudflare Workers AI FLUX | 10 images (1 char sheet + 9 shots) | \$0.0030 / image | \$0.0300 | \$0.00 (Free Tier) |
| **Video Motion** | 4K Anti-Jitter Ken Burns (FFmpeg) | 9 shots (~76.4s total) | Local Apple Silicon | \$0.0000 | \$0.00 (Local Compute) |
| **Original Score** | 3-Layer Procedural Synth (FFmpeg) | 3 candidates + master score | Local Apple Silicon | \$0.0000 | \$0.00 (Local Compute) |
| **Mastering & Assembly** | FFmpeg 9.0 (EBU R128 + Ducking) | 3 deliverables (Radio, 16:9, 9:16) | Local Apple Silicon | \$0.0000 | \$0.00 (Local Compute) |
| **Total Production Cost** | | | | **\$0.0312 USD** | **\$0.00 USD** |

---

## 2. Measured Execution Latencies & Resource Accounting

The execution metrics recorded in `runs.jsonl` reflect exact, real-world execution times:

### Production Pipeline Runtime (Apple Silicon M-Series + Cloud APIs)
- **Gemini TTS Narration:** 9 calls, total latency: **108.7s** (average ~12.1s per shot with inter-call rate-limit pauses).
- **Cloudflare FLUX Keyframes:** 10 images, total latency: **31.0s** (average ~2.8s per 1024×1024 image).
- **FFmpeg 4K Anti-Jitter Ken Burns:** 9 video shots, total latency: **20.2s** (average ~2.2s per 8–9s clip).
- **FFmpeg 3-Layer Score Generation:** 3 variations (`candidate_01`, `02`, `03`), total latency: **647ms** (average ~215ms per 85s track).
- **Dual-Format Mastering (`assemble.py`):**
  - `radio_cut.mp4`: **2.18s**
  - `film_16x9.mp4`: **19.85s**
  - `film_9x16.mp4`: **70.31s**
  - Total Assembly Time: **92.34s**

### Kaggle GPU Experiments (Sunk / Failed Quota Accounting)
During Phase 2 cloud GPU testing on Kaggle (Tesla T4 16GB), two major experiments hit hardware limits before pivoting to local fallbacks:
1. **Wan 2.2 TI2V-5B (Image-to-Video):**
   - Model download and pipeline initialization: **244.0s** GPU time.
   - Initial 480p denoising attempt prior to CUDA OOM (12.53 / 14.56 GiB allocated): **66.6s** GPU time.
   - Sunk compute: **310.6s (~5.2 GPU-minutes)**.
2. **MusicGen / ACE-Step (Audio Score):**
   - Model load and token generation before `float16` serialization error: **228.0s (~3.8 GPU-minutes)**.
3. **Total Sunk Cloud Compute:** **538.6s (~9.0 GPU-minutes)**.
   - Actual out-of-pocket spend: **$0.00** (consumed under Kaggle's 30 hr/wk free tier).
   - Commercial Cloud Equivalent (e.g. AWS `g4dn.xlarge` at \$0.526/hr): **\$0.078 USD**.

---

## 3. Commercial Studio Comparison: Heritage Short vs. SaaS Platforms

| Cost & Efficiency Metric | Commercial SaaS (Runway / Pika / HeyGen) | Heritage Short Studio Pipeline | Studio Advantage |
| :--- | :--- | :--- | :--- |
| **Cost per 75s Film** | \$6.00 – \$15.00 | **\$0.00 actual (\$0.031 list)** | **>99.5% savings** |
| **Cache Invalidation** | Full re-render on any text or prompt edit | Selective SHA-256 sidecar cache hit | **~85% compute savings** |
| **Vendor Portability** | Closed proprietary export formats | Open standard (`storyboard.json` + FFmpeg) | **100% reproducible** |
| **Multi-Aspect Rendering** | Billed as separate video renders | Single command generates 16:9 and 9:16 | **2x throughput** |
| **Auditability** | Black-box usage logs | Append-only structured `runs.jsonl` | **Full observability** |

---

## 4. Observability Guarantee

Every external model invocation appends an exact JSON line to `runs.jsonl`. Cache hits are strictly suppressed from writing to `runs.jsonl`, guaranteeing that financial and GPU latency records reflect genuine computing expenditure.
