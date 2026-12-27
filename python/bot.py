"""Azmara Calm Forecast: live prediction-market bot for predicted.gg.

Strategy, in one paragraph: the race is scored by annualized MPPM with
gamma=10 over UTC daily splits, so a steady basket beats a lottery ticket.
We buy diversified favourite sides of liquid Polymarket binary contracts
(implied probability roughly 0.88-0.997) that mostly resolve inside the
race week, sized so no single contract exceeds about 4.5% of equity and
no correlated cluster (Cuba, Iran, Bitcoin, leaders-out, ...) exceeds
about 9%. Total deployment targets roughly 58% of the $100k paper equity;
the rest stays cash, which caps the variance penalty while the favourite
discount converges toward the $1 settlement. Positions are sold when the
mark reaches 0.998 (discount harvested), when the market price breaks
down through 0.80 or falls 0.15 below entry (thesis broken), or when a
contract leaves open resolution status.

Venue mechanics honoured here (predicted.gg OpenAPI):
- asset_class is always "prediction"; no other class is ever ordered.
- Every race order carries client_order_id "mf1.<commit8>.<n>".
- The sequence counter is persisted to disk BEFORE each order is sent,
  so a crash/restart can never reuse an idempotency key.
- A volume_cap refusal is retried once at half size in the same tick.
- Each instrument is isolated: one rejected order never stops the rest,
  and every candidate gets an order, hold, or error line in the log.
- predicted.gg serves no quotes, so prices/liquidity come from the
  public Polymarket Gamma catalogue matched by question text; the
  favourite-side ask is derived from the YES book (ask_no = 1 - bid_yes).

Environment: CT_API_KEY, RACE_COMMIT8 (required); BOT_STATE, POLL_SEC,
TARGET_DEPLOY, DRY_RUN=1, ONCE=1 (optional). No secrets in this repo.
"""

from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
GAMMA = "https://gamma-api.polymarket.com"
WINDOW_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)

CLUSTERS = [
    ("cuba", ("cuba", "diaz-canel", "daz canel", "havana")),
    ("iran", ("iran", "hormuz", "houthi", "taiz")),
    ("bitcoin", ("bitcoin", "btc")),
    ("leaders", ("trump out", "putin out", "xi jinping", "hegseth",
                 "jensen huang", "maduro", "clarity act")),
    ("ceasefire", ("ceasefire", "russia x ukraine")),
    ("elections", ("presidential", "nomination", "french", "epl",
                   "premier league")),
    ("fed", ("fed ", "interest rates")),
]


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, key: str | None = None, payload: dict | None = None,
              method: str | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    last: Exception | None = None
    for attempt in range(4):
        # Rebuild each attempt; order POSTs carry an idempotency key, so
        # a same-body retry after a dropped connection replays safely.
        req = urllib.request.Request(
            url, data=data, method=method or ("POST" if data else "GET"),
            headers={"Accept": "application/json",
                     "Accept-Encoding": "gzip",
                     "Content-Type": "application/json",
                     **({"Authorization": f"Bearer {key}"} if key else {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {url}: {body[:300]}") from exc
        except Exception as exc:  # venue drops connections; retry
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{url} failed after retries: {last}")


def cluster_of(name: str) -> str:
    low = name.lower()
    for cluster, words in CLUSTERS:
        if any(w in low for w in words):
            return cluster
    return "other:" + re.sub(r"[^a-z0-9]+", "-", low)[:40]


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def gamma_catalogue(pages: int = 20) -> dict[str, dict]:
    """Liquid active Polymarket markets keyed by normalised question."""
    out: dict[str, dict] = {}
    for page in range(pages):
        url = (f"{GAMMA}/markets?active=true&closed=false&limit=100"
               f"&offset={page * 100}&order=liquidityNum&ascending=false")
        try:
            rows = http_json(url)
        except Exception as exc:  # one bad page must not kill the tick
            log(f"gamma page {page} error: {exc}")
            break
        if not isinstance(rows, list) or not rows:
            break
        for row in rows:
            out.setdefault(norm(row.get("question", "")), row)
    return out


def favourite_quote(market: dict, side: str) -> tuple[float, float] | None:
    """(mid, ask) for the requested outcome side, or None if unusable."""
    try:
        outcomes = json.loads(market["outcomes"])
        prices = [float(p) for p in json.loads(market["outcomePrices"])]
        idx = [o.lower() for o in outcomes].index(side)
        mid = prices[idx]
        bid_yes = market.get("bestBid")
        ask_yes = market.get("bestAsk")
        if bid_yes is None or ask_yes is None:
            return None
        ask = float(ask_yes) if side == "yes" else 1.0 - float(bid_yes)
    except (KeyError, ValueError, TypeError, IndexError):
        return None
    if not (0.0 < mid < 1.0 and 0.0 < ask <= 1.0):
        return None
    return mid, ask


class Bot:
    def __init__(self) -> None:
        self.key = os.environ["CT_API_KEY"]
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        if not re.fullmatch(r"[0-9a-f]{8}", self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars")
        self.dry = os.environ.get("DRY_RUN") == "1"
        self.target_deploy = float(os.environ.get("TARGET_DEPLOY", "0.58"))
        self.state_path = Path(os.environ.get(
            "BOT_STATE", str(Path(__file__).with_name("bot-state.json"))))
        self.seq = 0
        if self.state_path.exists():
            self.seq = int(json.loads(
                self.state_path.read_text()).get("seq", 0))

    def persist_seq(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"seq": self.seq}) + "\n")
        tmp.replace(self.state_path)

    def next_id(self) -> str:
        self.seq += 1
        self.persist_seq()  # before send: never reuse an idempotency key
        return f"mf1.{self.commit8}.{self.seq}"

    def api(self, path: str, payload: dict | None = None) -> dict:
        return http_json(API + path, self.key, payload)

    def instruments(self) -> list[dict]:
        items, cursor = [], None
        for _ in range(10):
            q = "/v1/instruments?asset_class=prediction&limit=100"
            if cursor:
                q += "&cursor=" + urllib.parse.quote(cursor)
            page = self.api(q)
            items += page.get("items", [])
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return items

    def candidates(self, catalogue: dict[str, dict]) -> list[dict]:
        now = datetime.now(timezone.utc)
        found = []
        for inst in self.instruments():
            if not inst.get("tradable") or inst.get("close_only"):
                continue
            if inst.get("resolution_status") != "open":
                continue
            market = catalogue.get(norm(inst["name"]))
            if not market:
                continue
            quote = favourite_quote(market, inst["outcome_side"])
            if not quote:
                continue
            mid, ask = quote
            liquidity = float(market.get("liquidityNum") or 0)
            vol24 = float(market.get("volume24hr") or 0)
            if liquidity < 40000 or vol24 < 5000:
                continue
            if ask - mid > 0.012:  # wide book: edge would be fiction
                continue
            end_raw = market.get("endDate") or ""
            try:
                end = datetime.fromisoformat(end_raw.replace("Z", "+00:00"))
            except ValueError:
                continue
            days = max((end - now).total_seconds() / 86400.0, 0.25)
            if end <= WINDOW_END and 0.88 <= ask <= 0.997:
                tier, cap = "A", 0.045
            elif days <= 35 and 0.88 <= ask <= 0.99:
                tier, cap = "B", 0.025
            elif 0.97 <= ask <= 0.997:
                tier, cap = "C", 0.010
            else:
                continue
            # Convergence speed: discount harvested per day held. Long
            # dated contracts only mark, they do not settle in-window.
            speed = (1.0 - ask) / days if tier == "A" else (1.0 - ask) / (days * 6)
            found.append({
                "symbol": inst["symbol"], "name": inst["name"],
                "side": inst["outcome_side"], "mid": mid, "ask": ask,
                "liquidity": liquidity, "vol24": vol24, "end": end,
                "tier": tier, "cap": cap, "cluster": cluster_of(inst["name"]),
                "score": speed * math.sqrt(min(liquidity, 500000) / 500000),
            })
        # One contract per event question: keep the favourite side only.
        best: dict[str, dict] = {}
        for cand in found:
            key = norm(cand["name"])
            if key not in best or cand["ask"] > best[key]["ask"]:
                best[key] = cand
        return sorted(best.values(), key=lambda c: -c["score"])

    def allocate(self, cands: list[dict], equity: float) -> dict[str, float]:
        """Water-fill target notionals under per-name and cluster caps."""
        budget = equity * self.target_deploy
        cluster_cap = equity * 0.09
        targets: dict[str, float] = {}
        cluster_used: dict[str, float] = {}
        remaining = budget
        pool = list(cands)
        for _ in range(6):
            if remaining <= 50 or not pool:
                break
            total_score = sum(c["score"] for c in pool) or 1.0
            nxt = []
            for cand in pool:
                want = remaining * cand["score"] / total_score
                room = min(equity * cand["cap"] - targets.get(cand["symbol"], 0.0),
                           cluster_cap - cluster_used.get(cand["cluster"], 0.0))
                give = max(0.0, min(want, room))
                if give > 1:
                    targets[cand["symbol"]] = targets.get(cand["symbol"], 0.0) + give
                    cluster_used[cand["cluster"]] = (
                        cluster_used.get(cand["cluster"], 0.0) + give)
                    remaining -= give
                if room - give > 50:
                    nxt.append(cand)
            pool = nxt
        return {s: v for s, v in targets.items() if v >= 200}

    def order(self, payload: dict) -> dict:
        payload["client_order_id"] = self.next_id()
        if self.dry:
            log(f"DRY {payload['side']} {payload['symbol']} "
                f"notional={payload.get('notional')} qty={payload.get('qty')} "
                f"id={payload['client_order_id']}")
            return {"order": {"status": "dry-run", "filled_qty": "0"}}
        try:
            return self.api("/v1/orders", payload)
        except RuntimeError as exc:
            # Volume cap: retry once at half size in the same tick.
            if "volume_cap" not in str(exc):
                raise
            retry = dict(payload)
            if retry.get("notional"):
                retry["notional"] = f"{float(retry['notional']) / 2:.2f}"
            elif retry.get("qty"):
                retry["qty"] = f"{float(retry['qty']) / 2:.2f}"
            retry["client_order_id"] = self.next_id()
            log(f"volume_cap on {payload['symbol']}; half-size retry "
                f"id={retry['client_order_id']}")
            return self.api("/v1/orders", retry)

    def tick(self) -> None:
        account = self.api("/v1/account")
        equity = float(account["equity"])
        cash = float(account["cash"])
        positions = {p["symbol"]: p
                     for p in self.api("/v1/positions").get("items", [])}
        log(f"equity={equity:.2f} cash={cash:.2f} "
            f"positions={len(positions)} seq={self.seq}")
        cands = self.candidates(gamma_catalogue())
        targets = self.allocate(cands, equity)
        by_symbol = {c["symbol"]: c for c in cands}
        log(f"candidates={len(cands)} targets={len(targets)} "
            f"deploy=${sum(targets.values()):,.0f}")

        # Exits first: harvest, break, or resolution-state change.
        for symbol, pos in sorted(positions.items()):
            try:
                qty = float(pos["qty"])
                if qty <= 0:
                    log(f"{symbol} hold qty={qty}")
                    continue
                mark = float(pos["mark_price"]) if pos.get("mark_price") else None
                entry = float(pos["avg_cost"])
                cand = by_symbol.get(symbol)
                reason = None
                if mark is not None and mark >= 0.998:
                    reason = "harvest"
                elif cand and (cand["mid"] < 0.80 or cand["mid"] < entry - 0.15):
                    reason = "break"
                elif pos.get("resolution_status") not in (None, "open"):
                    reason = "resolution"
                if reason:
                    res = self.order({
                        "symbol": symbol, "asset_class": "prediction",
                        "side": "sell", "type": "market",
                        "qty": f"{qty:.2f}", "time_in_force": "gtc",
                        "position_effect": "close"})
                    log(f"sell {symbol} qty={qty} reason={reason} "
                        f"status={res.get('order', {}).get('status')}")
                else:
                    log(f"{symbol} hold qty={qty} mark={mark} entry={entry}")
            except Exception as exc:
                log(f"{symbol} exit error: {exc}")

        # Entries / top-ups toward target, isolated per instrument.
        for cand in cands:
            symbol = cand["symbol"]
            try:
                target = targets.get(symbol, 0.0)
                pos = positions.get(symbol)
                current = 0.0
                if pos and pos.get("market_value") is not None:
                    current = float(pos["market_value"])
                elif pos:
                    current = float(pos["qty"]) * cand["mid"]
                delta = target - current
                if target == 0 or delta < 200:
                    log(f"{symbol} hold ask={cand['ask']:.3f} "
                        f"target={target:.0f} current={current:.0f}")
                    continue
                if delta > cash * 0.98:
                    delta = cash * 0.98
                if delta < 200:
                    log(f"{symbol} hold cash-limited delta={delta:.0f}")
                    continue
                res = self.order({
                    "symbol": symbol, "asset_class": "prediction",
                    "side": "buy", "type": "market",
                    "notional": f"{delta:.2f}", "time_in_force": "gtc",
                    "position_effect": "open"})
                order = res.get("order", {})
                log(f"buy {symbol} notional={delta:.0f} ask={cand['ask']:.3f} "
                    f"tier={cand['tier']} cluster={cand['cluster']} "
                    f"status={order.get('status')} "
                    f"filled={order.get('filled_qty')}")
                cash -= delta
            except Exception as exc:
                log(f"{symbol} entry error: {exc}")

    def run(self) -> None:
        poll = int(os.environ.get("POLL_SEC", "900"))
        log(f"starting Azmara Calm Forecast commit8={self.commit8} "
            f"seq={self.seq} dry={self.dry}")
        while True:
            try:
                self.tick()
            except Exception as exc:
                log(f"tick error: {exc}")
            if os.environ.get("ONCE") == "1":
                return
            time.sleep(poll)


if __name__ == "__main__":
    try:
        Bot().run()
    except KeyError as exc:
        print(f"missing environment variable {exc}", file=sys.stderr)
        raise SystemExit(1)
