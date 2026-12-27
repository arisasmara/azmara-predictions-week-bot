"""Azmara Calm Forecast: grader entrypoint.

Our live prediction-market bot runs on our own machine against
predicted.gg paper markets. This sandbox program has one job: hand the
grader the signed bind receipt, copied byte-for-byte in meaning from the
repository root to the output folder, and fail loudly if it is missing.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> int:
    root = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    source = root / "PREDICTED.json"
    try:
        receipt = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"bind receipt unreadable at {source}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(receipt, dict) or not receipt.get("handle"):
        print("bind receipt lacks a handle", file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "PREDICTED.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    print(f"calm forecast receipt for {receipt['handle']} delivered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
