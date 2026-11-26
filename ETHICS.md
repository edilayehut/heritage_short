# Ethics, Cultural Authenticity, Consent & Legal Disclosure

## 1. Cultural Heritage & Ethical Representation

### 1.1 Context: The Moral Parable in Ethiopian Tradition
*"The Mother's Legacy" (የእናት ቅርስ፡ የፍቅርና የእንክብካቤ ሀብት)* is inspired by the profound oral storytelling tradition (*ተረትና ምሳሌ*) of Ethiopia. In Ethiopian culture, familial cohesion (*ቤተሰብ*), reverence for elders (*አረጋውያን ማክበር*), and filial devotion (*ለወላጅ መታዘዝ*) form foundational social and moral pillars.

### 1.2 Ethical Commitments in Narrative & Visual Representation
1. **Dignity of Aging and Illness:**
   - The mother is depicted with reverence, warmth, and serene maternal wisdom—not as an object of pity or helplessness.
   - Her illness is handled with quiet intimacy and solemn domestic care rather than sensationalism or distressing medical drama.
2. **Nuanced Depiction of Poverty and Wealth:**
   - The contrast between the two brothers avoids reductive caricatures. The younger brother's modest life is portrayed as rich in filial devotion, dignity, and peace.
   - The elder brother is portrayed not as an irredeemable villain, but as a distracted son swept into modern urban demands who experiences genuine remorse, moral awakening, and reconciliation.
3. **Authentic Cultural Detail:**
   - Visual prompting strictly specifies traditional highland Ethiopian elements: handwoven cotton *kemis*, draped *netela* shawls with borders, traditional stone domestic architecture, and a hand-carved wooden heirloom box (*አሮጌ የእንጨት ሳጥን*).
4. **Linguistic Sovereignty:**
   - Narration is vocalized in **Amharic** using the native Ge'ez script, honoring the linguistic ownership of the story. English subtitles provide accurate cross-cultural translation while leaving the original voice prominent.

---

## 2. Consent, Likeness Rights & Responsible Familial Storytelling

1. **Fictional Moral Parable vs. Real Individuals:**
   - The characters portrayed are archetypal literary figures designed to impart a moral lesson. No living or deceased identifiable individuals are depicted, avoiding privacy invasion, unauthorized biographical representation, or deepfake misappropriation.
2. **Audience Intent & Eldercare Reflection:**
   - The piece is engineered to foster intergenerational empathy and reflection, particularly for diaspora families experiencing geographical separation from elderly relatives.
   - The narrative poses an open, respectful question to the viewer: *"እናንተስ የምትወዷቸውን ሰዎች ገና ከጎናችሁ እያሉ ታሳያቸዋላችሁ?"* ("Do you show love to those you cherish while they are still by your side?"), prompting active mindfulness rather than emotional manipulation.

---

## 3. Foundation Model Licensing & Provenance

Every model, tool, and library utilized in this studio pipeline is governed by permissible licensing terms:

| Component | Model / Engine | Provider / Author | License / Terms of Service |
| :--- | :--- | :--- | :--- |
| **Script Translation** | `gemini-3.8-flash` | Google DeepMind | Google Terms of Service & Generative AI Additional Terms |
| **Speech (TTS)** | `gemini-3.8-flash-tts` | Google DeepMind | Google Terms of Service & Generative AI Additional Terms |
| **Keyframes** | `@cf/black-forest-labs/flux-1-schnell` | Black Forest Labs / Cloudflare | Apache-2.0 / Cloudflare Workers AI Terms of Service |
| **Video Motion (Kaggle)**| `Wan-AI/Wan2.2-TI2V-5B` | Wan-AI | Apache License 2.0 (Permissive Open Weights) |
| **Motion Fallback** | 4K Ken Burns Engine | FFmpeg Contributors | LGPL v2.1+ / GPL v2+ |
| **Score Synthesis** | 3-Layer Procedural Engine | FFmpeg Contributors | LGPL v2.1+ / GPL v2+ |
| **Audio Mastering** | EBU R128 Loudnorm & Sidechain | FFmpeg Contributors | LGPL v2.1+ / GPL v2+ |

---

## 4. AI Attribution & Disclosure Policy

In strict compliance with synthetic media ethics, transparency frameworks, and challenge criteria:
- **Mandatory End Card:** Every assembled deliverable concludes with an unambiguous 3-second full-screen card stating **"Made with AI"**.
- **Audit Logging (`runs.jsonl`):** Every generation step, model invocation (Gemini Flash TTS, Cloudflare Workers AI FLUX), parameter set, seed, latency, and estimated cost is permanently logged.
- **Contract Transparency:** All generation parameters, prompts, and shot timing are declared in the version-controlled [storyboard.json](file:///Users/ram/10/heritage_short/storyboard.json) file.
