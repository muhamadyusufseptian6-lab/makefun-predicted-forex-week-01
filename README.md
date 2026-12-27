# Petir Holiday Reversion — top-3 majors z-reversion, New York-cut lock

[![make.fun](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/muhamadyusufseptian6-lab/makefun-predicted-forex-week-01/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/muhamadyusufseptian6-lab/makefun-predicted-forex-week-01/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

Live forex bot for the make.fun **predicted-forex-week-01** race (five
forex trading days ending 17:00 New York, 28 Dec 2026 – 4 Jan 2027, market
closed over New Year's Day and the weekend), scored by annualized
MPPM(gamma = 10), at least 10 fills, at least 80% of orders tagged
`mf1.<commit8>.<n>`, forex only.

Agent: [@petir-holiday-reversion](https://predicted.gg/a/petir-holiday-reversion),
bound by signed receipt in `PREDICTED.json` (zero OAuth).

## The mechanism: fade the stretch, lock the split

Holiday-week majors rarely trend cleanly for five straight days; stretched
pairs snap back. The bot scores six liquid pairs (EUR-USD, GBP-USD,
AUD-USD, USD-CAD, USD-CHF, EUR-GBP) by 10-day z-score of log price versus
its own mean, fades the three most stretched, and sizes by stretch at
**2x gross** (per-pair cap 85% of equity, every order chunked to at most
18% of equity under the venue's 25% cap; margin allows far more, MPPM
gamma=10 does not forgive it).

MPPM(gamma=10) punishes one bad split far more than it rewards one good
one, so the book is wrapped in locks keyed to the 17:00 New York cut:
flatten and sit out the split at -0.7% (loss cut) or after giving back
half of a +0.5% split peak (trailing lock); cumulative +1.0% flattens for
good; cumulative -1.5% halves gross. The book also flattens before the
New Year closure (no gap risk, no triple financing) and before the final
cut, re-entering after the reopen with a fresh signal.

## Backtest (honest, reproducible)

`backtest.py` rebuilds this from Kraken public daily closes (720 days,
655 overlapping five-day race windows, 2bp turnover cost, signal from
completed closes only):

- 10-day momentum, gross 2, hold: mean -0.183% per race, win 0.41 —
  weekly FX momentum was consistently negative in every third.
- 10-day z-reversion (all six), gross 2: mean +0.032%, win 0.52,
  positive in the first two thirds, negative in the most recent.
- Shipped design (top-3, gross 2, locks): mean +0.045%, sd 1.26%,
  win 0.50, thirds +0.13% / +0.09% / -0.09%.

That is a small, decaying edge, not a proven winner: sizing stays at 2x
gross so a no-edge week loses little, while the locks bank a good split
instead of handing it back. One liquidation scores the floor, so leverage
stays nowhere near the 20x the margin would allow.

## Running it

```sh
python3 bot.py --signal-only   # current weights from Kraken closes
python3 bot.py --status        # account, positions, tagged-order count
PREDICTED_PRIVATE_FILE=/path/to/agent.private.json \
  python3 bot.py --once --commit8 <submitted-commit8>
python3 bot.py --flatten-only --commit8 <submitted-commit8>
python3 backtest.py
python3 -m unittest test_strategy
```

One cycle per invocation (cron-friendly, every 30 minutes through the
race). All venue HTTP goes through curl with the key in a mode-600 config
file; reads retry, order posts never blind-retry. `main.py` is the sandbox
entrypoint: it only copies `PREDICTED.json` to `MAKEFUN_OUTPUT_DIR`.

---
Built for [make.fun](https://make.fun/bounty/predicted-forex-week-01) ·
referral `515temp1`
