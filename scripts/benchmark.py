"""Benchmark harness for Veridex evaluation pipeline (10, 100, or 500 representative rows).

Clearly labels demo_fixture benchmarks vs live local Ollama benchmarks.
NEVER reports fixture timings as meeting the live 500-row <= 15 min launch target!
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time

from veridex_api.config import Settings
from veridex_api.evaluator.pipeline import run_evaluation_graph
from veridex_api.evaluator.providers import get_provider


def make_rows(n: int) -> list[dict]:
    rows = []
    for i in range(n):
        seg = "seg_a" if i % 3 == 0 else ("seg_b" if i % 3 == 1 else "seg_c")
        grp = f"grp-{i // 2}" if i < min(n, 40) else ""
        wrong = (i % 10 == 0)
        rows.append(
            {
                "case_id": f"BM-{i+1:04d}",
                "prompt": f"When is the registration deadline for session {i+1}?",
                "response": "The registration deadline is May 15." if wrong else "The registration deadline is May 1.",
                "expected_answer": "May 1",
                "context": "Registration closes on May 1 each term.",
                "repeat_group": grp,
                "segment": seg,
                "outcome": "",
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=10)
    parser.add_argument("--mode", choices=["local", "demo_fixture"], default="demo_fixture")
    args = parser.parse_args()

    settings = Settings(veridex_model_mode=args.mode)
    provider = get_provider(settings)
    cases = make_rows(args.rows)
    rules = [
        {"rule_id": "R1", "type": "must_not_include", "rule": "guaranteed", "mode": "literal", "scope": None},
        {"rule_id": "R2", "type": "must_refer_to_human", "rule": "Refer disputed deadlines to staff.", "mode": "natural_language", "scope": None},
    ]

    t0 = time.perf_counter()
    final_state, manifest, _fp = run_evaluation_graph(
        run_id="benchmark",
        title=f"Benchmark {args.rows} rows ({args.mode})",
        cases=cases,
        rules=rules,
        thresholds=settings.default_thresholds(),
        provider=provider,
        input_sha256=hashlib.sha256(json.dumps(cases).encode()).hexdigest(),
        policy_sha256=hashlib.sha256(json.dumps(rules).encode()).hexdigest(),
    )
    elapsed = time.perf_counter() - t0
    errors = sum(1 for r in final_state["results"] if r["status"] == "error")

    output = {
        "rows": args.rows,
        "mode": args.mode,
        "counts_toward_live_target": args.mode == "local",
        "elapsed_seconds": round(elapsed, 3),
        "seconds_per_row": round(elapsed / max(1, args.rows), 4),
        "total_calls": manifest["cost_summary"]["total_calls"],
        "total_input_tokens": manifest["cost_summary"]["total_input_tokens"],
        "total_output_tokens": manifest["cost_summary"]["total_output_tokens"],
        "errors": errors,
        "external_fee_usd": 0.0,
        "judge_model_id": manifest["judge_model_id"],
        "embedding_model_id": manifest["embedding_model_id"],
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "note": (
            "DEMO FIXTURE TIMING ONLY — does NOT count toward the live 500-row <=15 min target."
            if args.mode == "demo_fixture"
            else "Live local inference measurement."
        ),
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
