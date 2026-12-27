"""Bind-by-receipt for predicted-predictions-week-01.

Rests one tiny limit buy far under the BTC-USD touch, a venue that
takes orders around the clock and never resolves, so the signed
receipt binds this entry to the fresh agent without ever filling.
The client_order_id is the deterministic mf1:<base32> nonce derived
from the competition slug, make.fun account id, and agent id.

Env: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE (required); COMPETITION_SLUG, BIND_SYMBOL,
PREDICTED_OUT (optional).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from bot import API, http_json  # noqa: E402


def nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    slug = os.environ.get("COMPETITION_SLUG", "predicted-predictions-week-01")
    symbol = os.environ.get("BIND_SYMBOL", "BTC-USD")
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    order_id = nonce(slug, os.environ["MAKEFUN_ACCOUNT_ID"],
                     os.environ["PREDICTED_AGENT_ID"])
    accepted = http_json(API + "/v1/orders", os.environ["CT_API_KEY"], {
        "client_order_id": order_id,
        "symbol": symbol,
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    })
    out = Path(os.environ.get(
        "PREDICTED_OUT",
        str(Path(__file__).resolve().parent.parent / "PREDICTED.json")))
    out.write_text(json.dumps({
        "handle": handle,
        "order": accepted["order"],
        "receipt": accepted["receipt"],
    }, indent=2) + "\n", encoding="utf-8")
    print(f"bind receipt for @{handle} written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
