"""Core utilities for the Heritage Short pipeline.

Provides:
- Strict JSON Schema validation for storyboard.json
- Deterministic SHA-256 input-hash caching (.hash sidecar files)
- Structured JSONL call logging to runs.jsonl
- Exponential backoff retry handler for HTTP / model APIs
- FFmpeg resolution and execution helper
"""

import hashlib
import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

# Load environment variables if python-dotenv is available
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Base repository paths
BASE_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = BASE_DIR / "schema" / "storyboard.schema.json"
STORYBOARD_PATH = BASE_DIR / "storyboard.json"
OUTPUTS_DIR = BASE_DIR / "outputs"
RUNS_LOG_PATH = BASE_DIR / "runs.jsonl"

OUTPUT_SUBDIRS = {
    "narration": OUTPUTS_DIR / "narration",
    "keyframes": OUTPUTS_DIR / "keyframes",
    "video_raw": OUTPUTS_DIR / "video_raw",
    "shots": OUTPUTS_DIR / "shots",
    "shots_9x16": OUTPUTS_DIR / "shots_9x16",
    "music_raw": OUTPUTS_DIR / "music_raw",
    "final": OUTPUTS_DIR / "final",
}


def ensure_output_dirs() -> None:
    """Ensure all expected output directories exist."""
    for path in OUTPUT_SUBDIRS.values():
        path.mkdir(parents=True, exist_ok=True)
    if not RUNS_LOG_PATH.exists():
        RUNS_LOG_PATH.touch()


# ---------------------------------------------------------------------------
# 1. Strict Schema Validation
# ---------------------------------------------------------------------------
def load_json(file_path: Union[str, Path]) -> Dict[str, Any]:
    """Load and parse a JSON file."""
    p = Path(file_path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def validate_storyboard(
    storyboard_path: Union[str, Path] = STORYBOARD_PATH,
    schema_path: Union[str, Path] = SCHEMA_PATH
) -> Dict[str, Any]:
    """Validate storyboard.json against schema/storyboard.schema.json using jsonschema.

    Fails loudly with exact field errors if invalid.
    Returns the validated storyboard dictionary.
    """
    storyboard = load_json(storyboard_path)
    schema = load_json(schema_path)

    try:
        import jsonschema
        from jsonschema import Draft7Validator

        validator = Draft7Validator(schema)
        errors = list(validator.iter_errors(storyboard))
        if errors:
            formatted_errors = []
            for err in errors:
                loc = ".".join(str(p) for p in err.absolute_path) or "(root)"
                formatted_errors.append(f"Field: '{loc}' -> {err.message} (value: {repr(err.instance)[:60]})")
            error_msg = "\n  - " + "\n  - ".join(formatted_errors)
            raise ValueError(
                f"[SCHEMA VALIDATION FAILED] {len(errors)} error(s) found in {storyboard_path}:\n{error_msg}"
            )
    except ImportError:
        # Fallback structural check if jsonschema is unexpectedly missing
        _manual_schema_check(storyboard)

    # Cross-field business logic validation
    shots = storyboard.get("shots", [])
    total_calc = sum(s.get("duration_sec", 0) for s in shots)
    if "total_duration_sec" in storyboard:
        spec_duration = storyboard["total_duration_sec"]
        if abs(total_calc - spec_duration) > 0.001:
            raise ValueError(
                f"[DURATION MISMATCH] Specified total_duration_sec ({spec_duration}s) "
                f"does not match sum of shot durations ({total_calc}s)."
            )

    return storyboard


def _manual_schema_check(data: Dict[str, Any]) -> None:
    """Manual baseline fallback check matching contract if jsonschema is absent."""
    required_roots = ["title", "language", "character_sheet_prompt", "music_cue", "shots"]
    for r in required_roots:
        if r not in data:
            raise ValueError(f"[SCHEMA VALIDATION FAILED] Missing required root field: '{r}'")
    shots = data.get("shots")
    if not isinstance(shots, list) or len(shots) < 8 or len(shots) > 12:
        raise ValueError(f"[SCHEMA VALIDATION FAILED] 'shots' must be a list of 8 to 12 items (got {len(shots) if isinstance(shots, list) else type(shots)}).")
    required_shot = [
        "id", "duration_sec", "visual_prompt", "motion_prompt",
        "narration_text", "english_subtitle", "seed", "camera_motion"
    ]
    valid_motions = {"zoom_in", "zoom_out", "pan_left", "pan_right"}
    for idx, s in enumerate(shots):
        for field in required_shot:
            if field not in s:
                raise ValueError(f"[SCHEMA VALIDATION FAILED] Shot index {idx} missing '{field}'.")
        if s["camera_motion"] not in valid_motions:
            raise ValueError(f"[SCHEMA VALIDATION FAILED] Shot {s.get('id')} has invalid camera_motion '{s.get('camera_motion')}'.")


# ---------------------------------------------------------------------------
# 2. Deterministic Input-Hash Caching
# ---------------------------------------------------------------------------
def compute_file_sha256(file_path: Union[str, Path]) -> str:
    """Compute SHA-256 hash of a file's binary content."""
    p = Path(file_path)
    if not p.is_file():
        raise FileNotFoundError(f"Cannot compute hash: file does not exist: {p}")
    hasher = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_sha256(data: Any, upstream_files: Optional[List[Union[str, Path]]] = None) -> str:
    """Compute deterministic SHA-256 hash of input data dictionary/string and optional upstream files."""
    hasher = hashlib.sha256()

    if isinstance(data, (dict, list)):
        payload = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        hasher.update(payload.encode("utf-8"))
    elif isinstance(data, str):
        hasher.update(data.encode("utf-8"))
    elif isinstance(data, bytes):
        hasher.update(data)
    else:
        hasher.update(str(data).encode("utf-8"))

    if upstream_files:
        for file_ref in upstream_files:
            file_path = Path(file_ref)
            if file_path.is_file():
                hasher.update(file_path.name.encode("utf-8"))
                hasher.update(compute_file_sha256(file_path).encode("utf-8"))
            else:
                hasher.update(f"missing:{file_path.name}".encode("utf-8"))

    return hasher.hexdigest()


def get_sidecar_hash_path(output_path: Union[str, Path]) -> Path:
    """Return the companion .hash path for an output artifact (e.g. shot_01.mp4.hash)."""
    p = Path(output_path)
    return p.with_name(f"{p.name}.hash")


def is_cached(
    output_path: Union[str, Path],
    expected_hash: str,
    stage: str = "",
    shot_id: str = ""
) -> bool:
    """Check if output exists and its sidecar .hash matches expected_hash.

    If matched, prints '[CACHE HIT] <stage> <shot_id>' and returns True.
    """
    out = Path(output_path)
    hash_file = get_sidecar_hash_path(out)

    if out.exists() and hash_file.exists():
        try:
            cached_hash = hash_file.read_text(encoding="utf-8").strip()
            if cached_hash == expected_hash:
                identifier = f"{stage} {shot_id}".strip()
                print(f"[CACHE HIT] {identifier}")
                return True
        except Exception:
            pass
    return False


def write_cache_sidecar(output_path: Union[str, Path], input_hash: str) -> None:
    """Write the input hash to the companion .hash file."""
    hash_file = get_sidecar_hash_path(output_path)
    hash_file.parent.mkdir(parents=True, exist_ok=True)
    hash_file.write_text(f"{input_hash.strip()}\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 3. Structured Observability (runs.jsonl)
# ---------------------------------------------------------------------------
def log_run(
    stage: str,
    shot_id: str,
    model: str,
    parameters: Dict[str, Any],
    seed: int,
    latency_ms: int,
    status: str = "success",
    estimated_cost_usd: float = 0.0,
    error: Optional[str] = None
) -> None:
    """Append a structured JSON line entry to runs.jsonl.

    Cache hits must NOT call this function.
    """
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "shot_id": shot_id,
        "model": model,
        "parameters": parameters,
        "seed": seed,
        "latency_ms": latency_ms,
        "status": status,
        "estimated_cost_usd": round(estimated_cost_usd, 6),
    }
    if error:
        entry["error"] = error

    ensure_output_dirs()
    with open(RUNS_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# 4. Resilience & Retries
# ---------------------------------------------------------------------------
def retry_with_backoff(
    fn: Callable[..., Any],
    max_attempts: int = 3,
    initial_delay: float = 1.0,
    backoff_factor: float = 2.0,
    retryable_status_codes: tuple = (429, 500, 502, 503, 504),
    description: str = "API request"
) -> Any:
    """Execute a function with exponential backoff on HTTP/transient errors."""
    delay = initial_delay
    last_exception = None

    for attempt in range(1, max_attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exception = exc
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            is_retryable = False

            if status_code in retryable_status_codes:
                is_retryable = True
            elif "429" in str(exc) or "rate limit" in str(exc).lower() or "503" in str(exc):
                is_retryable = True
            elif isinstance(exc, (TimeoutError, ConnectionError)):
                is_retryable = True

            if attempt < max_attempts and is_retryable:
                print(f"[RETRY {attempt}/{max_attempts}] {description} failed ({exc}). Retrying in {delay:.1f}s...")
                time.sleep(delay)
                delay *= backoff_factor
            else:
                break

    raise last_exception


# ---------------------------------------------------------------------------
# 5. FFmpeg Resolution & Execution Helper
# ---------------------------------------------------------------------------
_FFMPEG_CMD: Optional[str] = None


def get_ffmpeg_cmd() -> str:
    """Resolve a working ffmpeg binary executable path."""
    global _FFMPEG_CMD
    if _FFMPEG_CMD:
        return _FFMPEG_CMD

    # 1. Check local virtual environment bin
    venv_ffmpeg = BASE_DIR / ".venv" / "bin" / "ffmpeg"
    if venv_ffmpeg.is_file() and os.access(venv_ffmpeg, os.X_OK):
        _FFMPEG_CMD = str(venv_ffmpeg)
        return _FFMPEG_CMD

    # 2. Check imageio_ffmpeg if available
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe) and os.access(exe, os.X_OK):
            _FFMPEG_CMD = exe
            return _FFMPEG_CMD
    except Exception:
        pass

    # 3. Check system PATH
    sys_ffmpeg = shutil.which("ffmpeg")
    if sys_ffmpeg:
        _FFMPEG_CMD = sys_ffmpeg
        return _FFMPEG_CMD

    # Fallback to plain binary name
    _FFMPEG_CMD = "ffmpeg"
    return _FFMPEG_CMD


def run_ffmpeg(args: List[str], check: bool = True) -> subprocess.CompletedProcess:
    """Execute ffmpeg with arguments."""
    ffmpeg_cmd = get_ffmpeg_cmd()
    full_cmd = [ffmpeg_cmd] + args
    result = subprocess.run(
        full_cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if check and result.returncode != 0:
        cmd_str = " ".join(full_cmd)
        raise RuntimeError(f"FFmpeg command failed (exit code {result.returncode}):\n{cmd_str}\n\nSTDERR:\n{result.stderr[-2000:]}")
    return result
