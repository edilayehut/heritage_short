"""Import and merge Kaggle GPU execution logs into local runs.jsonl.

Deduplicates entries based on (stage, shot_id, model, seed, timestamp)
to preserve audit trail without duplication.
"""

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_RUNS_LOG = BASE_DIR / "runs.jsonl"


def find_kaggle_runs_file(explicit_path: str = None) -> Path:
    """Locate kaggle_runs.jsonl from common download paths."""
    if explicit_path:
        p = Path(explicit_path)
        if p.is_file():
            return p
        raise FileNotFoundError(f"Specified Kaggle runs log not found: {p}")

    candidates = [
        BASE_DIR / "kaggle_runs.jsonl",
        BASE_DIR / "outputs" / "kaggle_runs.jsonl",
        BASE_DIR / "outputs" / "video_raw" / "kaggle_runs.jsonl",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def get_entry_key(entry: dict) -> tuple:
    """Generate unique tuple key for an entry."""
    return (
        entry.get("stage"),
        entry.get("shot_id"),
        entry.get("model"),
        entry.get("seed"),
        entry.get("timestamp")
    )


def import_kaggle_runs(source_path: Path, target_path: Path = DEFAULT_RUNS_LOG) -> int:
    """Merge entries from source_path into target_path without duplicates."""
    if not source_path or not source_path.is_file():
        raise FileNotFoundError(f"Source file does not exist: {source_path}")

    # Read existing keys from runs.jsonl
    existing_keys = set()
    if target_path.is_file():
        with open(target_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    existing_keys.add(get_entry_key(data))
                except Exception:
                    pass

    # Read and merge new entries
    imported_count = 0
    with open(source_path, "r", encoding="utf-8") as sf, open(target_path, "a", encoding="utf-8") as tf:
        for line in sf:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                key = get_entry_key(entry)
                if key not in existing_keys:
                    tf.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    existing_keys.add(key)
                    imported_count += 1
                    print(f"  + [IMPORTED] {entry.get('stage')} {entry.get('shot_id')} ({entry.get('model')})")
            except Exception as e:
                print(f"  ⚠️ Skipping invalid line: {e}")

    return imported_count


def main():
    parser = argparse.ArgumentParser(description="Merge kaggle_runs.jsonl into local runs.jsonl.")
    parser.add_argument("--file", help="Explicit path to kaggle_runs.jsonl", default=None)
    args = parser.parse_args()

    source = find_kaggle_runs_file(args.file)
    if not source:
        print("[IMPORT ERROR] Could not find kaggle_runs.jsonl in project root or outputs/.")
        print("Please place kaggle_runs.jsonl in the repository root or outputs/ and re-run.")
        sys.exit(1)

    print(f"Merging Kaggle run logs from: {source}")
    count = import_kaggle_runs(source, DEFAULT_RUNS_LOG)
    print(f"✓ Merge complete. {count} new entry/entries added to runs.jsonl.")


if __name__ == "__main__":
    main()
