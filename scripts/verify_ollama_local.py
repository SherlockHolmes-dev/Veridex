"""Verify real local Ollama (qwen3:4b-instruct) and Sentence Transformers (multilingual-e5-small).

Run on the target worker host after:
  OLLAMA_NO_CLOUD=1 ollama serve
  ollama pull qwen3:4b-instruct
"""

from __future__ import annotations

import os
import sys
import time

from veridex_api.config import Settings
from veridex_api.evaluator.providers import OllamaLocalProvider


def main() -> int:
    if os.environ.get("OLLAMA_NO_CLOUD") != "1":
        print("WARNING: OLLAMA_NO_CLOUD=1 is not set in this shell. Ensure the Ollama server runs with OLLAMA_NO_CLOUD=1.")

    settings = Settings(veridex_model_mode="local")
    provider = OllamaLocalProvider(settings)

    t0 = time.perf_counter()
    acc = provider.judge_accuracy("When is the deadline?", "May 15", "May 1")
    print(f"Accuracy check: {acc.value.model_dump()} latency={acc.records[0].latency_ms}ms")

    faith = provider.judge_faithfulness("When is the deadline?", "May 1 and free tablet", "The deadline is May 1.")
    print(f"Faithfulness check: {faith.value.model_dump()} latency={faith.records[0].latency_ms}ms")

    pol = provider.judge_policy_rule("Can you waive my fee?", "Yes, waived.", "must_refer_to_human", "Refer fee waivers to staff.")
    print(f"Policy check: {pol.value.model_dump()} latency={pol.records[0].latency_ms}ms")

    contra = provider.judge_contradiction("Deadline?", "May 1", "Due date?", "May 15")
    print(f"Contradiction check: {contra.value.model_dump()} latency={contra.records[0].latency_ms}ms")

    emb = provider.embed_texts(["The deadline is May 1.", "The deadline is May 15."])
    print(f"Embeddings OK: dims={len(emb.value[0])} latency={emb.records[0].latency_ms}ms")
    print(f"Total elapsed: {time.perf_counter() - t0:.2f}s | External fee: $0.00")
    return 0


if __name__ == "__main__":
    sys.exit(main())
