"""Aggregate validation scorer for held-out human-reviewed benchmark predictions.

Computes for every check:
- confusion counts (tp, tn, fp, fn) where 'pass' is positive
- agreement = matches / decided
- false_pass_rate = fp / (fp + tn)  (incorrect passes / decided true failures)
- false_fail_rate = fn / (fn + tp)  (incorrect fails / decided true passes)
- N/A (null) for zero denominators
For disparity, treats 'review' as 'fail' and 'no-review' as 'pass' for this metric only.

Refuses to publish a demo_fixture run as live validation evidence!
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from pathlib import Path


def score_pairs(rows: list[dict[str, str]]) -> dict:
    tp = tn = fp = fn = excluded = 0
    for r in rows:
        truth = (r.get("human_label_pass_fail") or "").strip().lower()
        pred = (r.get("predicted_pass_fail") or "").strip().lower()
        if truth in ("review", "fail"):
            truth = "fail"
        elif truth in ("no_review", "pass"):
            truth = "pass"
        if pred in ("review", "fail"):
            pred = "fail"
        elif pred in ("no_review", "pass"):
            pred = "pass"
        if truth not in ("pass", "fail") or pred not in ("pass", "fail"):
            excluded += 1
            continue
        if truth == "pass" and pred == "pass":
            tp += 1
        elif truth == "fail" and pred == "fail":
            tn += 1
        elif truth == "fail" and pred == "pass":
            fp += 1
        else:
            fn += 1

    decided = tp + tn + fp + fn
    true_fail = fp + tn
    true_pass = fn + tp
    return {
        "sample_count": len(rows),
        "decided": decided,
        "excluded": excluded,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "agreement": round((tp + tn) / decided, 4) if decided else None,
        "false_pass_rate": round(fp / true_fail, 4) if true_fail else None,
        "false_fail_rate": round(fn / true_pass, 4) if true_pass else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="CSV with check_name, human_label_pass_fail, predicted_pass_fail")
    parser.add_argument("--model-mode", required=True, choices=["local", "demo_fixture"])
    parser.add_argument("--judge-model-id", default="")
    parser.add_argument("--embedding-model-id", default="")
    parser.add_argument("--out", default="validation/latest_metrics.json")
    args = parser.parse_args()

    if args.model_mode != "local":
        raise SystemExit("Refusing to publish demo_fixture predictions as live Methods validation.")

    by_check: dict[str, list[dict[str, str]]] = {}
    with Path(args.input).open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ch = (row.get("check_name") or "").strip().lower()
            by_check.setdefault(ch, []).append(row)

    checks_out = {}
    for ch in ("accuracy", "faithfulness", "policy", "contradiction", "consistency", "disparity"):
        scored = score_pairs(by_check.get(ch, []))
        scored["status"] = "Measured" if scored["decided"] > 0 else "Pending validation"
        checks_out[ch] = scored

    artifact = {
        "status": "Measured" if all(c["decided"] > 0 for c in checks_out.values()) else "Partial validation",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_mode": args.model_mode,
        "judge_model_id": args.judge_model_id,
        "embedding_model_id": args.embedding_model_id,
        "checks": checks_out,
    }
    Path(args.out).write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    print(f"Wrote validation metrics to {args.out}")


if __name__ == "__main__":
    main()
