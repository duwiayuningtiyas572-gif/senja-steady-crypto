"""Senja Steady Crypto: live paper crypto bot for predicted-crypto-week-02.

Runs outside the make.fun sandbox against https://api.predicted.gg.
Prices: Kraken public hourly OHLC + ticker (no key). Every race order is
tagged mf1.<commit8>.<n>. No secrets in this file: CT_API_KEY and
RACE_COMMIT8 come from the environment.

Strategy, tuned for annualized MPPM(gamma=10) over eight daily splits:
gamma=10 punishes variance about five times harder than it rewards mean,
so the bot trades spot BTC/ETH/SOL long-or-flat only -- no leverage, no
perpetuals, no shorting, hence no funding and no liquidation floor.
Per coin an hourly score blends slow 168h trend (0.4) with fading the
last 24h move (0.6), divided by 24h realized volatility. A 30-day
Kraken hourly backtest (22 daily splits, 5bp costs) gave +2.8% and
MPPM10 about +0.38 for this blend on three coins, versus -1.6% for pure
trend and a worse result adding XRP/DOGE; buy-and-hold made more raw
return at far higher variance, which gamma=10 penalizes. That is a
sanity check, not a promise. Target per coin is proportional to the
positive part of the score, capped at 0.35x equity, gross capped at
1.2x equity. Rebalance every 15 minutes only when a coin is at least
5% of equity from target, in tranches of at most 20% of equity (under
the venue 25% order cap), so positions build over several fills. A
drawdown brake halves targets past 4% from peak equity and flattens
past 7%. Positions flatten two hours before the deadline so the final
split is locked, not gambled.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "senja-steady-crypto"
COINS = ["BTC-USD", "ETH-USD", "SOL-USD"]
KRAKEN = {"BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD"}
MAX_COIN_FRAC = 0.35
MAX_GROSS_FRAC = 1.2
GAIN = 0.22
TRANCHE_FRAC = 0.20
REBALANCE_FRAC = 0.05
POLL_SEC = int(os.environ.get("POLL_SEC", "900"))
DEADLINE = datetime(2027, 1, 4, 21, 54, tzinfo=timezone.utc)
STATE_PATH = os.environ.get("BOT_STATE", os.path.expanduser(
    "~/workspace/makefun-work/private-predicted/crypto-bot-state.json"))


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, key: str | None = None, payload: dict | None = None):
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": UA,
               "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="GET" if payload is None else "POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def coin_score(closes: list[float]) -> float:
    """Volatility-normalized trend-plus-fade score, roughly -2..2."""
    if len(closes) < 169:
        return 0.0
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(len(closes) - 24, len(closes))]
    vol = math.sqrt(sum(r * r for r in rets) / len(rets)) * math.sqrt(24)
    vol = max(vol, 0.005)
    r24 = math.log(closes[-1] / closes[-25])
    r168 = math.log(closes[-1] / closes[-169])
    raw = (0.4 * r168 - 0.6 * r24) / vol
    return max(-2.0, min(2.0, raw))


def kraken_closes() -> dict[str, list[float]]:
    out = {}
    for sym, pair in KRAKEN.items():
        doc = http_json(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60")
        rows = next(v for k, v in doc["result"].items() if k != "last")
        out[sym] = [float(r[4]) for r in rows]
    return out


def kraken_mids() -> dict[str, float]:
    query = ",".join(KRAKEN.values())
    doc = http_json(f"https://api.kraken.com/0/public/Ticker?assetVersion=1&pair={query}")
    out = {}
    for sym in COINS:
        t = doc["result"].get(sym.replace("-", "/"))
        if t:
            out[sym] = (float(t["a"][0]) + float(t["b"][0])) / 2
    return out


def load_state() -> dict:
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"seq": int(time.time()), "peak": 0.0}


def save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(state, fh)
    os.chmod(tmp, 0o600)
    os.replace(tmp, STATE_PATH)


def targets(equity: float, scores: dict[str, float], brake: float) -> dict[str, float]:
    raw = {s: (min(MAX_COIN_FRAC, GAIN * scores[s]) * equity * brake
               if scores[s] > 0 else 0.0) for s in COINS}
    gross = sum(raw.values())
    if gross > MAX_GROSS_FRAC * equity:
        scale = MAX_GROSS_FRAC * equity / gross
        raw = {s: v * scale for s, v in raw.items()}
    return raw


def step(key: str, commit8: str, state: dict) -> None:
    account = http_json(f"{API}/v1/account", key)
    equity = float(account["equity"])
    state["peak"] = max(state.get("peak", 0.0), equity)
    drawdown = 1 - equity / state["peak"] if state["peak"] else 0.0
    brake = 0.0 if drawdown > 0.07 else 0.5 if drawdown > 0.04 else 1.0
    now = datetime.now(timezone.utc)
    if (DEADLINE - now).total_seconds() < 7200:
        brake = 0.0
    cash = float(account.get("cash") or 0.0)
    positions = {}
    for item in http_json(f"{API}/v1/positions", key).get("items", []):
        positions[item["symbol"]] = item
    closes = kraken_closes()
    mids = kraken_mids()
    # Stale-feed guard: a mid far from the last hourly close means a broken
    # feed, not a tradeable move; hold this cycle rather than trade on it.
    for sym in COINS:
        if sym in mids and closes[sym] and abs(mids[sym] / closes[sym][-1] - 1) > 0.15:
            log(f"{sym} mid {mids[sym]} vs close {closes[sym][-1]}: stale feed, holding")
            return
    scores = {s: coin_score(closes[s]) for s in COINS}
    goal = targets(equity, scores, brake)
    log(f"equity={equity:.2f} dd={drawdown:.3%} brake={brake} " +
        " ".join(f"{s} score={scores[s]:+.2f} goal=${goal[s]:,.0f}" for s in COINS))
    # Sells first: spot is paid in full, so freeing cash before buys keeps
    # a rotation from being refused for insufficient cash.
    ordered = sorted(COINS, key=lambda s: goal[s] - float(
        positions.get(s, {}).get("qty") or 0) * (mids.get(s) or closes[s][-1]))
    for sym in ordered:
        price = mids.get(sym) or closes[sym][-1]
        pos = positions.get(sym, {})
        qty = float(pos.get("qty") or 0)
        current = qty * price
        delta = goal[sym] - current
        if abs(delta) < REBALANCE_FRAC * equity:
            continue
        tranche = max(-TRANCHE_FRAC * equity, min(TRANCHE_FRAC * equity, delta))
        if tranche > 0:
            # Never ask for more cash than the account holds (2% buffer
            # for fees/slippage); a smaller filled tranche beats a refusal.
            tranche = min(tranche, 0.98 * cash)
            if tranche < 0.01 * equity:
                log(f"{sym} buy skipped: cash ${cash:,.0f} too low")
                continue
        state["seq"] += 1
        save_state(state)  # persist seq before sending: a crash must not reuse an id
        cid = f"mf1.{commit8}.{state['seq']}"
        if tranche > 0:
            order = {"client_order_id": cid, "symbol": sym, "asset_class": "crypto",
                     "side": "buy", "type": "market", "notional": f"{tranche:.2f}",
                     "time_in_force": "gtc"}
            desc = f"buy ${tranche:,.0f}"
        else:
            sell_qty = abs(tranche) / price
            if goal[sym] == 0 and abs(delta) <= TRANCHE_FRAC * equity and qty:
                qty_text = str(pos.get("qty"))
            else:
                qty_text = f"{sell_qty:.6f}"
            if float(qty_text) <= 0:
                continue
            order = {"client_order_id": cid, "symbol": sym, "asset_class": "crypto",
                     "side": "sell", "type": "market", "qty": qty_text,
                     "time_in_force": "gtc"}
            desc = f"sell {qty_text}"
        try:
            accepted = http_json(f"{API}/v1/orders", key, order)
            cash -= tranche  # buys spend cash, sells (negative tranche) free it
            o = accepted.get("order", {})
            log(f"{desc} {sym} id={cid} status={o.get('status')} filled_qty={o.get('filled_qty')}")
        except urllib.error.HTTPError as exc:
            log(f"{desc} {sym} refused HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}")
        save_state(state)
    save_state(state)


def main() -> int:
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not key or len(commit8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 1
    state = load_state()
    log(f"Senja Steady Crypto starting, commit8={commit8}, poll={POLL_SEC}s")
    while True:
        try:
            step(key, commit8, state)
        except Exception as exc:  # keep racing through transient failures
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
