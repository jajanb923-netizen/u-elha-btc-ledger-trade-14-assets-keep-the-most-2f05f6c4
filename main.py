# BTC Ledger bot: fast EMA trend-following with a strength gate, sized 50% of
# equity per asset, cost-basis take-profit and a trailing stop.
#
# Protocol (agent-fun/btc-ledger/v1): one JSON candle line per asset per
# 15-minute step on stdin, in the order ETH, SOL, RAY; exactly one decision
# line back per line, then stdin closes and the bot exits. No hello, no
# balance, no closing message. Prices are decimal integer strings in pBTC
# (10^-12 BTC) per whole unit of the asset.
#
# Strategy (see STRATEGY.md for the full reasoning):
#   - Per asset, integer EMAs of closes: fast (6 bars) and slow (24 bars).
#   - Enter only when the trend is CONFIRMED on two counts: the fast EMA
#     sits above the slow EMA by at least 100 bps, AND the close is at least
#     100 bps above the close 24 bars ago. Either check alone whipsaws in
#     chop; together they kept the bot flat through the practice window's
#     flat first two days and through a reversed (downtrend) window.
#   - Enter with 50% of total holdings per asset (at most two assets at once
#     given the BTC balance, rotating via take-profit). No new entries in the
#     last 6 steps: a late entry pays the full round trip (~60 bps) and has
#     no time to earn it back.
#   - Exit the whole position on any of: the fast EMA falling back to/below
#     the slow EMA (trend flip), a 500 bps trailing stop below the peak close
#     since entry, or +500 bps over the position's average fill cost
#     (take-profit, which also frees BTC so the third asset can rotate in).
#   - No exit before 4 bars held, and no re-entry for 2 bars after an exit,
#     so a stop-out is never chased on the same pullback.
#
# All arithmetic is integer and every decision is a pure function of the
# candle lines seen so far, so two runs on the same data answer every line
# identically. Standard library only, no network, no clock, no randomness.
#
# Practice-window backtest (exact port of the house ledger, validated against
# grade-local on the baselines): score 1.0397 BTC, final 1.0614 BTC, worst
# drawdown 2.04%, 8 trades. Baseline momentum scores 0.6209 on the same
# window; holding scores 1.0000 but makes no trade and is prize-ineligible.

import json
import sys

STEP_MS = 15 * 60_000
LAST_STEP = 287  # the window is 288 fifteen-minute steps

# --- Strategy parameters (chosen on the practice window, checked for
# robustness on sub-windows, a reversed downtrend window and 72
# continuity-preserving bootstrap windows; see STRATEGY.md) ---
FAST_N = 6            # fast EMA length, in bars
SLOW_N = 24           # slow EMA length, in bars
GAP_MIN_BPS = 100     # fast EMA must clear the slow EMA by this much
RET_N = 24            # lookback for the return-confirmation filter, in bars
RET_MIN_BPS = 100     # close must beat the close RET_N bars ago by this much
BUY_PCT = 50          # percent of total holdings per entry
STOP_BPS = 500        # trailing stop below the peak close since entry
TAKE_BPS = 500        # take-profit over the position's average fill cost
MIN_HOLD = 4          # bars before any exit is allowed
COOLDOWN = 2          # bars after an exit before a re-entry
ENTER_TAIL = 6        # no new entries in the last N steps
MAX_EXPOSURE_BPS = 9000  # most of equity that may sit in positions
BPS = 10000

PBTC = 10 ** 12
START_PBTC = PBTC
QTY_PER_UNIT = 10 ** 12
FEE_BPS = 30
UNIVERSE = ("ETH", "SOL", "RAY")
HOLD = {"action": "hold"}


def value(qty, price):
    return qty * price // QTY_PER_UNIT


def after_fee(x):
    return x * (BPS - FEE_BPS) // BPS


class Trend:
    """Integer EMAs of one asset's closes plus its close history."""

    def __init__(self):
        self.fast = None
        self.slow = None
        self.count = 0
        self.hist = []

    def push(self, close):
        self.count += 1
        self.hist.append(close)
        if self.fast is None:
            self.fast = self.slow = close
        else:
            self.fast += (close - self.fast) // FAST_N
            self.slow += (close - self.slow) // SLOW_N

    def long(self):
        return self.count >= SLOW_N and self.fast > self.slow

    def gap_bps(self):
        return (self.fast - self.slow) * BPS // self.slow


class Bot:
    """The bot's own ledger replica: it never sees a balance, so it rebuilds
    one from the lines alone, applying each pending order's fill (or its
    no-candle rejection) when that asset's next line arrives."""

    def __init__(self):
        self.btc = START_PBTC
        self.qty = {a: 0 for a in UNIVERSE}
        self.latest = {a: None for a in UNIVERSE}
        self.pending = {a: None for a in UNIVERSE}  # (side, amount, t)
        self.fills = {a: [] for a in UNIVERSE}      # (side, price, qty, step)
        self.trend = {a: Trend() for a in UNIVERSE}
        self.peak = {a: 0 for a in UNIVERSE}
        self.entry_step = {a: -10 ** 9 for a in UNIVERSE}
        self.exit_step = {a: -10 ** 9 for a in UNIVERSE}
        self.cost = {a: 0 for a in UNIVERSE}      # avg fill price of the position
        self.cost_qty = {a: 0 for a in UNIVERSE}
        self._synced = {a: 0 for a in UNIVERSE}  # fills folded into the cost
        self.t0 = None

    # -- replica accounting ----------------------------------------------
    def _apply_pending(self, asset, candle, step):
        p = self.pending[asset]
        if p is None:
            return
        side, amount, t = p
        if candle["t"] == t + STEP_MS:
            if side == "buy":
                q = after_fee(amount) * QTY_PER_UNIT // candle["o"]
                if q > 0:
                    self.btc -= amount
                    self.qty[asset] += q
                    self.fills[asset].append(("buy", candle["o"], q, step))
            else:
                gross = value(amount, candle["o"])
                self.btc += after_fee(gross)
                self.qty[asset] -= amount
                self.fills[asset].append(("sell", candle["o"], amount, step))
        # t > pending.t + STEP_MS: the asset had no candle at the next step,
        # so the order was rejected (no_candle) and nothing changed.
        self.pending[asset] = None

    def _sync_cost(self, asset):
        """Fold new fills into the position's average cost (exact integers):
        buys build it, a sell-100 clears it."""
        fills = self.fills[asset]
        i = self._synced[asset]
        while i < len(fills):
            side, price, qty, _step = fills[i]
            if side == "buy":
                old = self.cost_qty[asset]
                self.cost[asset] = (self.cost[asset] * old + price * qty) // (old + qty)
                self.cost_qty[asset] = old + qty
            else:
                self.cost_qty[asset] -= qty
                if self.cost_qty[asset] <= 0:
                    self.cost_qty[asset] = 0
                    self.cost[asset] = 0
            i += 1
        self._synced[asset] = i

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0 and self.latest[a] is not None:
                e += value(q, self.latest[a])
        return e

    def position_value(self, asset):
        q = self.qty[asset]
        if q <= 0 or self.latest[asset] is None:
            return 0
        return value(q, self.latest[asset])

    def held(self, asset):
        return self.qty[asset] > 0

    # -- decision ----------------------------------------------------------
    def decide(self, asset, candle, step):
        self._apply_pending(asset, candle, step)
        self.latest[asset] = candle["c"]
        self._sync_cost(asset)
        return self._signal(asset, candle, step)

    def _signal(self, asset, candle, step):
        tr = self.trend[asset]
        tr.push(candle["c"])
        close = candle["c"]
        if self.held(asset) and close > self.peak[asset]:
            self.peak[asset] = close
        if self.held(asset):
            if step - self.entry_step[asset] < MIN_HOLD:
                return HOLD
            stop = (self.peak[asset] > 0
                    and close * BPS < self.peak[asset] * (BPS - STOP_BPS))
            flip = not tr.long()
            take = (self.cost[asset] > 0
                    and close * BPS >= self.cost[asset] * (BPS + TAKE_BPS))
            if stop or flip or take:
                # Mirror the research bot: the exit is recorded first, then
                # the sell is validated against the replica (it always
                # validates while a position is held: sell-100 closes it).
                self.exit_step[asset] = step
                self.entry_step[asset] = -10 ** 9
                if self._sell(asset, 100, candle["t"]):
                    return {"action": "sell", "pct": 100}
                return HOLD
            return HOLD
        # Flat: enter only on a confirmed trend, with room to add exposure.
        if step > LAST_STEP - ENTER_TAIL:
            return HOLD
        if step - self.exit_step[asset] < COOLDOWN:
            return HOLD
        if not tr.long():
            return HOLD
        if tr.gap_bps() < GAP_MIN_BPS:
            return HOLD
        if len(tr.hist) <= RET_N:
            return HOLD
        old = tr.hist[-1 - RET_N]
        if close * BPS < old * (BPS + RET_MIN_BPS):
            return HOLD
        e = self.equity()
        exposure = sum(self.position_value(a) for a in UNIVERSE)
        if exposure * BPS >= MAX_EXPOSURE_BPS * e:
            return HOLD
        self.entry_step[asset] = step
        self.peak[asset] = close
        # The replay rejects a buy the BTC balance cannot cover; when the
        # replica says so, answer hold instead of sending a dead order.
        if self._buy(asset, BUY_PCT, candle["t"]):
            return {"action": "buy", "pct": BUY_PCT}
        return HOLD

    def _buy(self, asset, pct, t):
        want = self.equity() * pct // 100
        waiting = sum(p[1] for p in self.pending.values()
                      if p is not None and p[0] == "buy")
        if want > self.btc - waiting:
            return False  # the replay would reject it: insufficient_btc
        self.pending[asset] = ("buy", want, t)
        return True

    def _sell(self, asset, pct, t):
        selling = (self.pending[asset][1] if self.pending[asset] is not None
                   and self.pending[asset][0] == "sell" else 0)
        left = self.qty[asset] - selling
        if left <= 0:
            return False
        want = self.equity() * pct // 100
        q = want * QTY_PER_UNIT // self.latest[asset]
        if q == 0:
            return False
        self.pending[asset] = ("sell", min(q, left), t)
        return True


def parse_line(line):
    """A candle line as the replay sends it, or None when it cannot be read
    (never sent by the replay: not JSON, or a price that is not a U64 decimal
    of at most 20 digits). An unreadable line is answered hold."""
    try:
        c = json.loads(line)
    except ValueError:
        return None
    if not isinstance(c, dict):
        return None
    asset, t = c.get("asset"), c.get("t")
    o, k = c.get("open"), c.get("close")
    if not isinstance(asset, str) or type(t) is not int:
        return None
    for x in (o, k):
        if not (isinstance(x, str) and x.isascii() and x.isdigit() and len(x) <= 20):
            return None
    return {"asset": asset, "t": t, "o": int(o), "c": int(k)}


def main():
    """Answer every line on stdin with one decision line on stdout, flushed
    at once, until end of input."""
    bot = Bot()
    out = sys.stdout
    src = sys.stdin.buffer
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        c = parse_line(line)
        if c is None or c["asset"] not in UNIVERSE:
            out.write(json.dumps(HOLD, separators=(",", ":")) + "\n")
            out.flush()
            continue
        if bot.t0 is None:
            bot.t0 = c["t"]
        step = (c["t"] - bot.t0) // STEP_MS
        out.write(json.dumps(bot.decide(c["asset"], c, step),
                             separators=(",", ":")) + "\n")
        out.flush()


main()
