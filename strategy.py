"""Petir Holiday Reversion strategy core (pure functions, stdlib only).

Mechanism: 10-day z-score mean reversion across six liquid majors.
Weekly-horizon FX momentum was consistently negative in backtest while
10-day reversion was the only lens positive in a majority of windows, so
the book fades the three most stretched pairs, vol-aware, at 2x gross,
wrapped in a New York-cut daily lock for MPPM(gamma=10).
"""
from __future__ import annotations

import math
import statistics

# venue symbol -> Kraken public pair (reference prices / daily closes)
PAIRS = {
    "EUR-USD.KRAKEN": "EURUSD",
    "GBP-USD.KRAKEN": "GBPUSD",
    "AUD-USD.KRAKEN": "AUDUSD",
    "USD-CAD.KRAKEN": "USDCAD",
    "USD-CHF.KRAKEN": "USDCHF",
    "EUR-GBP.MASSIVE_FX": "EURGBP",
}
GROSS = 2.0
TOP_K = 3
Z_WINDOW = 10
PER_PAIR_CAP = 0.85
CHUNK_FRAC = 0.18          # venue cap is 25% of equity per order
REBALANCE_BAND = 0.03      # ignore drift under 3% of equity
LOCK_GAIN = 0.010          # cumulative +1.0% -> flatten for good
DAY_STOP = -0.007          # one split -0.7% -> flatten, sit out the split
DAY_PEAK_ARM = 0.005       # trailing lock arms at +0.5% split peak
GIVEBACK = 0.5
DE_RISK_CUM = -0.015       # cumulative -1.5% -> halve gross


def zscore_reversion(closes: list[float], window: int = Z_WINDOW) -> float:
    """Fade signal: negative when price sits above its window mean."""
    if len(closes) < window + 1:
        return 0.0
    seg = closes[-window - 1:-1]
    mean = sum(seg) / len(seg)
    if mean <= 0:
        return 0.0
    logs = [math.log(c / mean) for c in seg]
    sd = statistics.pstdev(logs)
    if sd <= 1e-9:
        return 0.0
    return -math.log(closes[-1] / mean) / sd


def compute_weights(closes_by_symbol: dict[str, list[float]],
                    gross: float = GROSS) -> dict[str, float]:
    """Signed target weights (fraction of equity), top-K stretched pairs."""
    signals = {s: zscore_reversion(c) for s, c in closes_by_symbol.items()}
    keep = sorted(signals, key=lambda s: -abs(signals[s]))[:TOP_K]
    total = sum(abs(signals[s]) for s in keep)
    if total <= 0:
        return {s: 0.0 for s in closes_by_symbol}
    weights = {s: 0.0 for s in closes_by_symbol}
    for s in keep:
        w = gross * signals[s] / total
        weights[s] = max(-PER_PAIR_CAP, min(PER_PAIR_CAP, w))
    return weights


def chunk_orders(delta_notional: float, equity: float) -> list[float]:
    """Split a signed delta into chunks of at most CHUNK_FRAC of equity."""
    if equity <= 0 or delta_notional == 0:
        return []
    cap = CHUNK_FRAC * equity
    chunks, remaining = [], delta_notional
    while abs(remaining) > cap:
        chunks.append(math.copysign(cap, remaining))
        remaining -= chunks[-1]
    if abs(remaining) >= 50.0:
        chunks.append(remaining)
    return chunks


def lock_decision(cum_ret: float, day_ret: float, day_peak: float) -> str:
    """Return 'lock' (flatten for good), 'sit_out' (flatten this split) or ''."""
    if cum_ret >= LOCK_GAIN:
        return "lock"
    if day_ret <= DAY_STOP:
        return "sit_out"
    if day_peak >= DAY_PEAK_ARM and day_ret <= day_peak * (1 - GIVEBACK):
        return "sit_out"
    return ""


def gross_for(cum_ret: float) -> float:
    return GROSS / 2 if cum_ret <= DE_RISK_CUM else GROSS
