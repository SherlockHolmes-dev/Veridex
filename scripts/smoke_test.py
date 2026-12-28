"""Smoke test against a running Veridex API instance."""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    origin = args.origin.rstrip("/")

    for path in ("/health", "/api/v1/methods", "/api/v1/pricing", "/api/v1/samples"):
        with urllib.request.urlopen(f"{origin}{path}", timeout=10) as resp:
            if resp.status != 200:
                print(f"FAIL {path}: HTTP {resp.status}")
                return 1
            data = json.loads(resp.read().decode("utf-8"))
            print(f"OK   {path} -> keys={list(data.keys())[:5]}")
            if path == "/health" and data.get("external_spend_cap_usd") != 0.0:
                print("FAIL external_spend_cap_usd must be 0.0")
                return 1
    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
