"""Bundle storyboard.json and keyframe PNGs for Kaggle dataset upload."""

import glob
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ZIP_PATH = BASE_DIR / "kaggle_inputs.zip"


def create_bundle():
    files = [BASE_DIR / "storyboard.json"]
    kf_pattern = str(BASE_DIR / "outputs" / "keyframes" / "*.png")
    kf_files = [Path(p) for p in sorted(glob.glob(kf_pattern))]
    files.extend(kf_files)

    existing_files = [f for f in files if f.is_file()]
    if not existing_files:
        raise FileNotFoundError("No files found to bundle. Run 'make keyframes' first.")

    print(f"Packaging {len(existing_files)} file(s) into {ZIP_PATH.name}...")
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in existing_files:
            zf.write(f, arcname=f.name)
            print(f"  + {f.name} ({f.stat().st_size / 1024:.1f} KB)")

    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    print(f"\n✓ Kaggle input bundle ready: {ZIP_PATH.name} ({size_mb:.2f} MB)")
    print("Ready to upload as a Kaggle Dataset (e.g., 'heritage-short-inputs').")


if __name__ == "__main__":
    create_bundle()
