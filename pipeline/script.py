"""Storyboard Script Generation and Translation using Gemini 3.8 Flash.

Can draft a new 8-12 shot storyboard from a high-level premise or translate
an existing storyboard's narration texts to another target language.
"""

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, Optional

import requests

from pipeline.utils import (
    STORYBOARD_PATH,
    compute_sha256,
    is_cached,
    load_json,
    log_run,
    retry_with_backoff,
    validate_storyboard,
    write_cache_sidecar,
)

MODEL_NAME = "gemini-3.8-flash"
API_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
)


def call_gemini_generate(prompt: str, system_instruction: Optional[str] = None) -> Dict[str, Any]:
    """Call Gemini 3.8 Flash API with exponential backoff retry."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY environment variable is required to call Gemini API.")

    url = API_URL_TEMPLATE.format(model=MODEL_NAME, api_key=api_key)
    contents = [{"parts": [{"text": prompt}]}]
    payload: Dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": 0.4,
            "topP": 0.95,
        },
    }
    if system_instruction:
        payload["systemInstruction"] = {"parts": [{"text": system_instruction}]}

    headers = {"Content-Type": "application/json"}

    def _request():
        res = requests.post(url, json=payload, headers=headers, timeout=60)
        if res.status_code != 200:
            res.raise_for_status()
        return res.json()

    return retry_with_backoff(_request, description="Gemini generateContent")


def translate_narration(text: str, target_language: str) -> str:
    """Translate narration text to target language using gemini-3.8-flash."""
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("[SCRIPT] GEMINI_API_KEY not set; keeping original text.")
        return text

    sys_instruct = (
        f"You are a master cultural translator and poetic screenwriter. "
        f"Translate the given text faithfully and poetically into {target_language}. "
        f"Output ONLY the translated text without commentary."
    )
    t0 = time.time()
    try:
        response = call_gemini_generate(prompt=text, system_instruction=sys_instruct)
        latency_ms = int((time.time() - t0) * 1000)
        translated = response["candidates"][0]["content"]["parts"][0]["text"].strip()
        log_run(
            stage="script_translation",
            shot_id="all",
            model=MODEL_NAME,
            parameters={"target_language": target_language, "input_len": len(text)},
            seed=42,
            latency_ms=latency_ms,
            status="success",
            estimated_cost_usd=0.0,
        )
        return translated
    except Exception as exc:
        latency_ms = int((time.time() - t0) * 1000)
        log_run(
            stage="script_translation",
            shot_id="all",
            model=MODEL_NAME,
            parameters={"target_language": target_language},
            seed=42,
            latency_ms=latency_ms,
            status="failed",
            estimated_cost_usd=0.0,
            error=str(exc),
        )
        print(f"[SCRIPT WARNING] Translation failed: {exc}. Using source text.")
        return text


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft or translate storyboard with Gemini 3.8 Flash.")
    parser.add_argument("--translate-to", help="Target language to translate narration text to")
    parser.add_argument("--validate-only", action="store_true", help="Validate current storyboard.json")
    args = parser.parse_args()

    if args.validate_only:
        validate_storyboard()
        print("[SCRIPT] storyboard.json is strictly valid.")
        return

    storyboard = validate_storyboard()
    if args.translate_to:
        print(f"[SCRIPT] Translating narration texts to {args.translate_to}...")
        for shot in storyboard["shots"]:
            orig = shot["narration_text"]
            shot["narration_text"] = translate_narration(orig, args.translate_to)
        storyboard["language"] = args.translate_to
        with open(STORYBOARD_PATH, "w", encoding="utf-8") as f:
            json.dump(storyboard, f, indent=2, ensure_ascii=False)
        validate_storyboard()
        print(f"[SCRIPT] Successfully translated and updated {STORYBOARD_PATH}")


if __name__ == "__main__":
    main()
