"""Honest backtest: Kraken daily closes, 5-day race windows, 2bp turnover cost.

Compares momentum / moving-average / z-reversion lenses at the race's own
horizon (enter, hold five trading days), then the shipped design
(z-reversion top-3, gross 2, cumulative/split locks). Overlapping windows,
signal from completed closes only. Run: python3 backtest.py
"""
from __future__ import annotations

import json
import math
import statistics as st
import subprocess
import sys, os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import PAIRS, compute_weights, lock_decision, zscore_reversion

COST_BP = 2.0


def fetch() -> dict[str, list[float]]:
    closes = {}
    for symbol, pair in PAIRS.items():
        out = subprocess.run(["curl", "-sS", "--max-time", "30",
                              f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=1440"],
                             capture_output=True, text=True, timeout=40)
        result = json.loads(out.stdout).get("result") or {}
        rows = next(v for k, v in result.items() if k != "last")
        closes[symbol] = [float(r[4]) for r in rows[:-1]]
    n = min(len(v) for v in closes.values())
    return {s: v[-n:] for s, v in closes.items()}


def mppm(day_rets: list[float]) -> float:
    return 260 / -9 * math.log(sum((1 + r) ** -9 for r in day_rets) / len(day_rets))


def race_windows(closes, weight_fn, locks: bool):
    symbols = list(closes)
    n = min(len(v) for v in closes.values())
    rets = {s: [math.log(closes[s][i] / closes[s][i - 1]) for i in range(1, n)] for s in symbols}
    out = []
    for t in range(60, n - 5):
        w = weight_fn({s: closes[s][:t] for s in symbols})
        gross = sum(abs(v) for v in w.values())
        if gross == 0:
            continue
        days, cum, active = [], 0.0, True
        for d in range(5):
            if active:
                r = sum(w[s] * rets[s][t + d] for s in symbols)
                if d == 0:
                    r -= gross * COST_BP / 1e4
                cum += r
                if locks and lock_decision(cum, r, max(r, 0.0)):
                    r -= gross * COST_BP / 1e4; cum -= gross * COST_BP / 1e4; active = False
                elif d == 4:
                    r -= gross * COST_BP / 1e4; cum -= gross * COST_BP / 1e4
            else:
                r = 0.0
            days.append(r)
        out.append((cum, days))
    return out


def report(name: str, res) -> None:
    cum = [x[0] for x in res]
    thirds = [cum[i * len(cum) // 3:(i + 1) * len(cum) // 3] for i in range(3)]
    print(f"{name:34s} races={len(cum)} mean={st.mean(cum)*100:+.3f}% sd={st.pstdev(cum)*100:.2f}% "
          f"win={sum(x > 0 for x in cum)/len(cum):.2f} medMPPM={st.median([mppm(x[1]) for x in res]):+.3f} "
          "thirds=" + "/".join(f"{st.mean(x)*100:+.2f}%" for x in thirds))


def scaled(signals: dict[str, float], gross: float = 2.0) -> dict[str, float]:
    total = sum(abs(v) for v in signals.values())
    return {s: (gross * v / total if total else 0.0) for s, v in signals.items()}


def main() -> int:
    closes = fetch()
    print(f"daily closes per pair: {min(len(v) for v in closes.values())}, cost {COST_BP}bp/turnover")
    report("momentum 10d gross2 hold", race_windows(closes, lambda c: scaled(
        {s: math.log(v[-1] / v[-11]) for s, v in c.items()}), locks=False))
    report("z-reversion 10d all gross2 hold", race_windows(closes, lambda c: scaled(
        {s: zscore_reversion(v) for s, v in c.items()}), locks=False))
    report("SHIPPED zrev top3 gross2 + locks", race_windows(
        closes, lambda c: compute_weights(c), locks=True))
    report("shipped design, no locks", race_windows(
        closes, lambda c: compute_weights(c), locks=False))
    print("current weights", {s: round(w, 3) for s, w in compute_weights(closes).items() if w})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
