"""Petir Holiday Reversion live bot for predicted-forex-week-01 (stdlib only).

One cycle per invocation (cron-friendly) against https://api.predicted.gg.
Reference prices and daily closes come from Kraken's public API (the venue
serves no quotes). Orders go only to the six fx symbols in strategy.PAIRS,
tagged mf1.<commit8>.<n>, chunked to at most 18% of equity (venue cap 25%).
All HTTP goes through curl: the venue's chunked bodies break urllib reads.

Calendar (America/New_York): trading day ends 17:00; daily pause
16:55-17:15; market closed Thu Dec 31 17:00 to Sun Jan 3 17:00; race ends
Mon Jan 4 17:00. The bot flattens before the New Year close and before the
final cut, and never orders inside a pause/closure.

Environment (never commit keys):
  CT_API_KEY              agent API key, or
  PREDICTED_PRIVATE_FILE  JSON file holding {"api_key": ...}
  BOT_STATE / BOT_LOG     state + append-only order log paths

Usage:
  python3 bot.py --status
  python3 bot.py --signal-only
  python3 bot.py --once --commit8 <8hex>
  python3 bot.py --flatten-only --commit8 <8hex>
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import PAIRS, REBALANCE_BAND, chunk_orders, compute_weights, gross_for, lock_decision

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
NY = ZoneInfo("America/New_York")
START_EQUITY = 100000.0
# UTC instants (EST = UTC-5 in this window)
NY_CLOSE_FLATTEN = datetime(2026, 12, 31, 21, 0, tzinfo=timezone.utc)   # 16:00 NY
MARKET_REOPEN = datetime(2027, 1, 3, 22, 15, tzinfo=timezone.utc)      # 17:15 NY
FINAL_FLATTEN = datetime(2027, 1, 4, 21, 0, tzinfo=timezone.utc)       # 16:00 NY


def log_line(msg: str) -> None:
    line = f"[{datetime.now(timezone.utc).isoformat()}] {msg}"
    print(line, flush=True)
    path = Path(os.environ.get("BOT_LOG", "bot-orders.log"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n"); fh.flush(); os.fsync(fh.fileno())


def _key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    priv = os.environ.get("PREDICTED_PRIVATE_FILE", "").strip()
    if priv:
        return str(json.loads(Path(priv).read_text())["api_key"])
    raise RuntimeError("set CT_API_KEY or PREDICTED_PRIVATE_FILE")


def _curl(url: str, payload: dict | None = None, auth: bool = False) -> dict:
    """One curl call; key travels in a mode-600 config file, never argv."""
    cfg = None
    cmd = ["curl", "-sS", "--max-time", "30", "-H", "Accept: application/json",
           "-H", "User-Agent: petir-holiday-reversion", "-w", "\n%{http_code}"]
    if auth:
        fd, cfg = tempfile.mkstemp()
        with os.fdopen(fd, "w") as fh:
            fh.write(f'header = "Authorization: Bearer {_key()}"\n')
        os.chmod(cfg, 0o600)
        cmd += ["-K", cfg]
    if payload is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(payload)]
    cmd.append(url)
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
    finally:
        if cfg:
            os.unlink(cfg)
    body, _, code = out.stdout.rpartition("\n")
    if out.returncode != 0 or not code.strip().isdigit():
        raise RuntimeError(f"curl {url}: rc={out.returncode} {out.stderr[:200]}")
    if int(code) >= 400:
        raise RuntimeError(f"HTTP {code} {url}: {body[:300]}")
    return json.loads(body)


def api(path: str, payload: dict | None = None) -> dict:
    """Venue call. Reads retry 3x (IncompleteRead-prone); order POSTs never
    blind-retry — a refused/unknown order is logged and the cycle moves on."""
    attempts = 1 if payload is not None else 3
    last: Exception | None = None
    for _ in range(attempts):
        try:
            return _curl(API + path, payload, auth=True)
        except Exception as exc:  # noqa: BLE001 - logged, cycle skips
            last = exc
    raise RuntimeError(str(last))


def fetch_closes() -> tuple[dict[str, list[float]], dict[str, float]]:
    """Completed daily closes (today's live candle excluded) + last price."""
    closes, prices = {}, {}
    for symbol, pair in PAIRS.items():
        doc = _curl(f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=1440")
        result = doc.get("result") or {}
        rows = next((v for k, v in result.items() if k != "last"), [])
        if len(rows) < 15:
            raise RuntimeError(f"Kraken {pair}: only {len(rows)} candles")
        closes[symbol] = [float(r[4]) for r in rows[:-1]]
        prices[symbol] = float(rows[-1][4])
    return closes, prices


def unit_value_usd(symbol: str, prices: dict[str, float]) -> float:
    base, quote = symbol.split(".")[0].split("-")
    if quote == "USD":
        return prices[symbol]
    if base == "USD":
        return 1.0
    return prices["GBP-USD.KRAKEN"]  # EUR-GBP: one EUR worth price GBP


def load_state() -> dict:
    path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
    return json.loads(path.read_text()) if path.exists() else {}


def save_state(state: dict) -> None:
    Path(os.environ.get("BOT_STATE", "bot-state.json")).write_text(json.dumps(state, indent=2))


def split_id(now: datetime) -> str:
    """Trading-day split (ends 17:00 NY): after the cut, next day's split."""
    ny = now.astimezone(NY)
    day = ny.date() + timedelta(days=1) if ny.hour >= 17 else ny.date()
    return day.isoformat()


def market_open(now: datetime) -> bool:
    ny = now.astimezone(NY)
    if NY_CLOSE_FLATTEN + timedelta(hours=1) <= now < MARKET_REOPEN - timedelta(minutes=15):
        return False
    minutes = ny.hour * 60 + ny.minute
    if ny.weekday() == 5:  # Saturday
        return False
    if ny.weekday() == 6 and minutes < 17 * 60 + 15:  # Sunday before reopen
        return False
    if ny.weekday() == 4 and minutes >= 17 * 60:  # Friday after cut
        return False
    return not (16 * 60 + 55 <= minutes < 17 * 60 + 15)


class Trader:
    def __init__(self, commit8: str, state: dict):
        if not re.fullmatch(r"[0-9a-f]{8}", commit8):
            raise RuntimeError("commit8 must be 8 lowercase hex chars")
        self.commit8 = commit8
        self.seq = int(state.get("seq", 0))
        try:  # recover counter from venue tape so ids never repeat
            for item in api("/v1/orders?limit=200").get("items", []):
                m = re.fullmatch(rf"mf1\.{commit8}\.(\d+)", str(item.get("client_order_id", "")))
                if m:
                    self.seq = max(self.seq, int(m.group(1)))
        except Exception as exc:  # noqa: BLE001
            log_line(f"seq recover skipped: {exc}")
        self.increments: dict[str, float] = {}
        try:
            for item in api("/v1/instruments?asset_class=fx").get("items", []):
                if item.get("symbol") in PAIRS:
                    self.increments[item["symbol"]] = float(item.get("qty_increment") or 0.01)
        except Exception as exc:  # noqa: BLE001
            log_line(f"instruments skipped: {exc}")

    def order(self, symbol: str, signed_notional: float, prices: dict[str, float]) -> bool:
        qty = abs(signed_notional) / unit_value_usd(symbol, prices)
        inc = self.increments.get(symbol, 0.01)
        qty = math.floor(qty / inc) * inc
        if qty <= 0:
            return False
        self.seq += 1
        cid = f"mf1.{self.commit8}.{self.seq}"
        payload = {"client_order_id": cid, "symbol": symbol, "asset_class": "fx",
                   "side": "buy" if signed_notional > 0 else "sell", "type": "market",
                   "qty": f"{qty:.8f}".rstrip("0").rstrip("."), "time_in_force": "gtc"}
        try:
            accepted = api("/v1/orders", payload)
        except Exception as exc:  # noqa: BLE001 - refused = recorded skip
            log_line(f"REFUSED {payload['side']} {payload['qty']} {symbol} id={cid}: {exc}")
            return False
        order = accepted.get("order", {})
        log_line(f"{payload['side']} qty={payload['qty']} {symbol} ~${abs(signed_notional):.0f} "
                 f"id={cid} status={order.get('status')} filled={order.get('filled_qty')}")
        return True

    def move_to(self, targets: dict[str, float], equity: float,
                prices: dict[str, float]) -> int:
        held = {s: 0.0 for s in PAIRS}
        for item in api("/v1/positions").get("items", []):
            sym = str(item.get("symbol", ""))
            if sym in held:
                held[sym] = float(item.get("qty") or 0.0) * unit_value_usd(sym, prices)
        placed = 0
        for symbol in PAIRS:
            target = targets.get(symbol, 0.0)
            delta = target - held[symbol]
            if abs(delta) < 50.0:
                continue
            if target != 0.0 and abs(delta) < REBALANCE_BAND * equity:
                continue
            for chunk in chunk_orders(delta, equity):
                if self.order(symbol, chunk, prices):
                    placed += 1
        return placed


def run_once(commit8: str, flatten_only: bool = False) -> int:
    now = datetime.now(timezone.utc)
    state = load_state()
    equity = float(api("/v1/account").get("equity") or 0.0)
    if equity <= 0:
        raise RuntimeError("equity unavailable")
    closes, prices = fetch_closes()
    cum_ret = equity / START_EQUITY - 1
    split = split_id(now)
    if state.get("split") != split:
        state.update(split=split, day_start_equity=equity, day_peak_ret=0.0)
    day_ret = equity / float(state["day_start_equity"]) - 1
    state["day_peak_ret"] = max(float(state.get("day_peak_ret", 0.0)), day_ret)
    log_line(f"cycle split={split} equity={equity:.2f} cum={cum_ret:+.4%} day={day_ret:+.4%}")

    trader = Trader(commit8, state)
    flatten = flatten_only or state.get("locked") or state.get("sit_out_split") == split
    reason = "flatten-only" if flatten_only else ""
    if now >= FINAL_FLATTEN:
        flatten, reason = True, "final cut"
    elif NY_CLOSE_FLATTEN <= now < MARKET_REOPEN:
        flatten, reason = True, "new year close"
    else:
        decision = lock_decision(cum_ret, day_ret, float(state["day_peak_ret"]))
        if decision == "lock":
            state["locked"] = True; flatten, reason = True, "cumulative lock"
        elif decision == "sit_out":
            state["sit_out_split"] = split; flatten, reason = True, "split lock"

    if not market_open(now) and not (NY_CLOSE_FLATTEN <= now < NY_CLOSE_FLATTEN + timedelta(hours=1)):
        log_line("market closed/paused: no orders this cycle")
        state["seq"] = trader.seq; save_state(state); return 0

    if flatten:
        placed = trader.move_to({s: 0.0 for s in PAIRS}, equity, prices)
        log_line(f"flatten ({reason or 'locked'}): {placed} orders")
    else:
        weights = compute_weights(closes, gross=gross_for(cum_ret))
        targets = {s: w * equity for s, w in weights.items()}
        log_line("targets " + json.dumps({s: round(w, 3) for s, w in weights.items() if w}))
        placed = trader.move_to(targets, equity, prices)
        log_line(f"rebalance: {placed} orders")
    state["seq"] = trader.seq
    save_state(state)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--flatten-only", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--signal-only", action="store_true")
    ap.add_argument("--commit8", default=os.environ.get("RACE_COMMIT8", ""))
    args = ap.parse_args()
    if args.signal_only:
        closes, prices = fetch_closes()
        print("prices", json.dumps(prices))
        print("weights", json.dumps(compute_weights(closes), indent=2))
        return 0
    if args.status:
        print("account", json.dumps(api("/v1/account"))[:500])
        print("positions", json.dumps(api("/v1/positions").get("items", []), indent=2)[:2000])
        orders = api("/v1/orders?limit=200").get("items", [])
        print(f"orders {len(orders)} tagged "
              f"{sum(1 for o in orders if str(o.get('client_order_id','')).startswith('mf1.'))}")
        return 0
    if args.once or args.flatten_only:
        return run_once(args.commit8.lower(), flatten_only=args.flatten_only)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
