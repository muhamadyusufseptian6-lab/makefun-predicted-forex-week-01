# AGENT.md — predicted-forex-week-01 entry

- `main.py` is the only sandbox entrypoint; it copies `PREDICTED.json` to
  `MAKEFUN_OUTPUT_DIR`. Never add a second entrypoint.
- `bot.py` runs live cycles outside the sandbox; `strategy.py` holds the
  pure signal/sizing/lock logic; `backtest.py` reproduces the numbers in
  the README; `test_strategy.py` covers the gates that can be tested offline.
- Never commit keys. The agent key lives outside the repo; the bot reads it
  via `CT_API_KEY` or `PREDICTED_PRIVATE_FILE`.
- Every race order is tagged `mf1.<commit8>.<n>` with the submitted
  commit's first 8 hex chars. Freeze HEAD before the first order; any later
  commit requires updating the bot's `--commit8`.
- Forex only (`asset_class: "fx"`), chunks at most 18% of equity, no orders
  in the 16:55–17:15 New York pause or the New Year closure.
