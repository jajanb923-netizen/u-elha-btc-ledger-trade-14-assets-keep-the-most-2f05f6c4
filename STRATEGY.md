# STRATEGY.md — BTC Ledger bot

## The game in one paragraph

The bot starts with 1 BTC of paper money and trades ETH, SOL and RAY against
BTC on 15-minute candles. Every trade pays 0.3% and fills at the next
candle's open. The score is **final BTC × (1 − worst drawdown)**, so a
strategy must both gain and avoid giving gains back. The final window (11–14
Dec 2026) is recorded after entries close: it is unseen data, so this bot is
built to be robust to whatever regime shows up, not fitted to the practice
window.

## How the bot decides

Per asset it keeps integer EMAs of closes — fast (6 bars, 90 min) and slow
(24 bars, 6 h) — plus the close history. All arithmetic is integer; there is
no clock, no network and no randomness.

**Enter** (50% of total holdings) only when the trend is confirmed twice:

1. **EMA gap:** the fast EMA sits above the slow EMA by at least **100 bps**.
2. **Return confirmation:** the close is at least **100 bps** above the close
   24 bars ago.

Either check alone whipsaws in chop; together they kept the bot flat through
the practice window's flat first two days and through a fully reversed
(downtrend) copy of the window. The bot never enters in the last 6 steps, and
never re-enters for 2 bars after an exit.

**Exit** the whole position on the first of:

- **Trend flip:** the fast EMA falls back to or below the slow EMA.
- **Trailing stop:** the close falls **500 bps** below the peak close since
  entry.
- **Take-profit:** the close rises **500 bps** above the position's average
  fill cost. Banking the gain also frees BTC, which lets the third asset
  rotate in (entries are 50% each, so at most two assets are held at once).

No exit is allowed before 4 bars held, so a stop-out is never chased on the
same pullback.

**Sizing:** 50% of total holdings per entry, capped so total exposure never
exceeds 90% of equity. The bot tracks its own BTC balance, quantities and
average fill cost from the candle lines alone (it never sees a balance): each
pending order's fill is applied when that asset's next line arrives, exactly
as the house ledger fills it.

## Why this is robust for the unseen final window

- **Few, round parameters, on a plateau:** the neighbours of every parameter
  score nearly as well (e.g. STOP 300–600 bps, MIN_HOLD 2–8 bars and
  ENTER_TAIL 0–12 steps all give the same practice score), so the result does
  not hinge on a knife-edge value.
- **Tested beyond the practice window:** the same parameters score 1.0514 on
  the second half of the practice window alone, 1.0333 on the rally-only last
  third, and exactly 1.0000 (no trades, no loss) on the practice window run
  backwards — a sustained alt/BTC downtrend. On 72 continuity-preserving
  bootstrap windows (random 6-hour blocks re-spliced, regime order shuffled)
  the mean score is 1.0180 with the worst seed-mean 1.0092, beating the
  slower 24-hour-EMA variant (1.0148 / 1.0057) on every seed.
- **Drawdown is a first-class citizen:** the 500 bps trailing stop and the
  trend-flip exit exist because the score multiplies by (1 − drawdown); a
  5% drawdown costs 5% of the score no matter how high the final BTC is.
- **What it does NOT do:** no single-candle momentum (the kit baseline
  scores 0.6209 — one-candle direction has no persistence in this data), no
  mean-reversion against the trend, no leverage, no Martingale-style
  averaging down.

## Practice-window results (exact house-ledger replay)

| Entry | Score | Final BTC | Worst DD | Trades |
|---|---|---|---|---|
| This bot | **1.0397** | 1.0614 | 2.04% | 8 |
| Buy-and-hold (33% each) | 1.0544 | 1.0809 | 2.45% | 3 |
| Momentum baseline (kit) | 0.6209 | 0.7880 | 21.20% | 440 |
| Hold (no trades) | 1.0000 | 1.0000 | 0.00% | 0 |

Buy-and-hold scores higher on the practice window only because the window's
rally happens to fall in its last day; it has no protection at all — on the
reversed window it scores 0.8216 with a 10.06% drawdown, while this bot
scores 1.0000 there. The final window is unseen, so the protected trend
follower is the better bet.

## Entry log (practice window)

- RAY bought step 125, sold step 171: the one false signal in the flat
  regime, exited by the trend flip for −2.2% on the leg.
- RAY bought step 233, ETH bought step 234 (the rally): RAY sold step 248
  (+5.2%), SOL bought step 250, ETH sold step 263 (+4.5%), RAY bought step
  270. The bot ends the window holding SOL and RAY, which the closing sale
  converts at the latest close.
