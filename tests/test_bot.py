import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from bind import nonce  # noqa: E402
from bot import cluster_of, favourite_quote  # noqa: E402


def test_nonce_shape():
    value = nonce("predicted-predictions-week-01", "acct", "agt_x")
    assert value.startswith("mf1:") and len(value) == 44


def test_favourite_quote_no_side():
    market = {"outcomes": json.dumps(["Yes", "No"]),
              "outcomePrices": json.dumps(["0.02", "0.98"]),
              "bestBid": 0.019, "bestAsk": 0.021}
    mid, ask = favourite_quote(market, "no")
    assert mid == 0.98 and abs(ask - 0.981) < 1e-9


def test_clusters():
    assert cluster_of("US strike on Cuba by December 31?") == "cuba"
    assert cluster_of("Will Bitcoin dip to $40,000?") == "bitcoin"
