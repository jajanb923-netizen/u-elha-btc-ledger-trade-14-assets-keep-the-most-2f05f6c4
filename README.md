# BTC Ledger Bot — Trade ETH, SOL, RAY vs BTC

[![make.fun](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/jajanb923-netizen/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/jajanb923-netizen/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A bot for the make.fun competition
`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`
("BTC Ledger: Trade 14 Assets, Keep the Most BTC"):
it starts with 1 BTC of paper money, trades ETH, SOL and RAY against BTC on
15-minute candles, and is scored on final BTC × (1 − worst drawdown).

## Strategy

Fast EMA trend-following with a double confirmation gate: enter with 50% of
total holdings only when the 6-bar EMA clears the 24-bar EMA by ≥100 bps
**and** the close beats the close 24 bars ago by ≥100 bps. Exit the whole
position on a trend flip, a 500 bps trailing stop, or +500 bps over the
average fill cost. See [STRATEGY.md](STRATEGY.md) for the full reasoning,
robustness tests and the practice-window entry log.

All decisions are pure functions of the candle lines: integer arithmetic
only, no clock, no network, no randomness, so two runs on the same data
answer every line identically.

## Files

- `main.py` — the bot (Python 3.13, standard library only; run as
  `python3 -P -s main.py`)
- `STRATEGY.md` — how the bot decides
- `LICENSE` — MIT

## Local grade

From the kit directory:

```
node cli/makefun.mjs grade-local --kit . --bot <this repository> --driver docker
```

Practice-window result (exact house-ledger replay, confirmed with
`grade-local`): **score 1.0397 BTC, final 1.0614 BTC, worst drawdown 2.04%,
8 trades**. Kit momentum baseline on the same window: score 0.6209.
