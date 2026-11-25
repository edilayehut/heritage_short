# Cost Analysis & Production Economics

## 1. Per-Film Production Cost Breakdown (75-Second Heritage Short)

The table below breaks down the estimated API and compute costs for producing a single 75-second film (8 shots) using the primary cloud models:

| Stage | Model / Service | Units / Calls | List Price | Estimated Cost (USD) |
| :--- | :--- | :--- | :--- | :--- |
| **Script & Translation** | Gemini 3.8 Flash | 2 calls (~2,000 tokens) | \$0.15 / 1M tokens | \$0.0003 |
| **Narration (TTS)** | Gemini 3.8 Flash TTS | 8 shots (~350 words audio) | Free tier / \$0.00005/sec | \$0.0037 |
| **Keyframes** | Cloudflare Workers AI FLUX | 9 images (1 char sheet + 8 shots) | \$0.0030 / image | \$0.0270 |
| **Video Generation** | Wan 2.2 TI2V-5B (Kaggle T4 GPU) | 8 shots × 5 sec generation | Free tier (30 hrs/wk GPU) | \$0.0000 |
| **Background Music** | ACE-Step 1.5 | 1 track (80 seconds) | Open Source / Local CPU | \$0.0000 |
| **Mastering & Assembly** | Local FFmpeg | 2 formats (16:9 + 9:16) | Local Compute | \$0.0000 |
| **Total Production Cost** | | | | **~\$0.031 USD** |

---

## 2. Comparison: Commercial AI Video Studios vs. Heritage Short Pipeline

| Dimension | Commercial SaaS (e.g., Runway / HeyGen) | Heritage Short Pipeline | Savings |
| :--- | :--- | :--- | :--- |
| **Per-Minute Cost** | \$3.00 – \$8.00 / minute | ~\$0.025 / minute | **99.5% reduction** |
| **Caching Efficiency** | Re-renders entire timeline on text edit | Re-renders only edited shot | **~85% compute savings** |
| **Vendor Lock-in** | Proprietary formats, manual UI clicks | Open JSON Schema & Makefile | **100% reproducible** |
| **Multi-Format Delivery** | Manual export per aspect ratio | Single command produces 16:9 & 9:16 | **Instant dual-mastering** |

---

## 3. Observability & Audit Trail

The append-only `runs.jsonl` logs exact `estimated_cost_usd` per call, allowing financial tracking across hundreds of iterations. For free-tier executions, `estimated_cost_usd` is recorded alongside model metadata for transparent accounting.
