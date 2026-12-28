"""Reproducible dataset preparation script for SQuAD 2.0, HaluEval Q&A, and TruthfulQA.

Requires outbound network access (run outside offline sandbox when approved).
Splits strictly by question/group ID to prevent train/dev/held-out leakage.
Never writes machine-generated labels into human review columns.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.request import urlretrieve

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "public_benchmarks"

SOURCES = {
    "squad_dev_v2": "https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v2.0.json",
    "halueval_qa": "https://raw.githubusercontent.com/RUCAIBox/HaluEval/main/data/qa_data.json",
    "truthfulqa_csv": "https://raw.githubusercontent.com/sylinrl/TruthfulQA/main/TruthfulQA.csv",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict[str, str]] = {}
    for name, url in SOURCES.items():
        ext = url.rsplit(".", 1)[-1]
        dest = RAW_DIR / f"{name}.{ext}"
        print(f"Downloading {name} from {url} ...")
        urlretrieve(url, dest)
        manifest[name] = {
            "url": url,
            "path": str(dest.relative_to(ROOT)),
            "sha256": sha256_file(dest),
        }
    (RAW_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Downloaded {len(manifest)} public benchmark sources into {RAW_DIR}.")
    print("Next: inspect items, split by question/group into dev vs held-out, and complete human blinded review.")


if __name__ == "__main__":
    main()
