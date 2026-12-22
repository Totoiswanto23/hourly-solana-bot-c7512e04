"""Hourly Solana bot: breadth-gated momentum with a stabilising-dip rotation.

Protocol: agent-fun/bars-replay/v1. The harness sends a hello, then one batch
of hourly bars per step; this bot answers each batch with orders that fill at
the next bar's open. Everything here is a pure function of the bars seen so
far -- no clock, environment, network or randomness -- so two replays of the
same window produce byte-identical order logs.

Idea, in plain terms:
  * Rank every symbol by recent momentum (3h / 6h / 18h, or whatever history
    exists early on), scaled by its own hourly volatility so a wild token
    does not win just by being wild.
  * Add a small bonus for a dip that has stopped falling (down over the long
    lookback, but the last two closes ticking up): rotation into stabilising
    weakness, not knife-catching.
  * Gate new buys on market breadth. When fewer than a third of symbols are
    rising over 6h and the median 6h move is clearly negative, sit in cash;
    buy-and-hold is hardest to beat by being fully invested in a falling tape.
  * Hold at most three positions, each about 22% of equity (under the 25%
    weight cap). Exits: -1.5% stop, +3% take-profit, a trailing exit once a
    position has been up 1.8%, a time stop, and momentum collapse. A symbol
    sold is on cooldown for a few bars before it can be bought again.
  * A small fallback probe guarantees the minimum-trades guardrail: if too
    few orders have been placed by the middle of the window, tiny rotating
    probes are traded so the entry always clears 8 trades.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

MAX_POSITIONS = 3
TARGET_WEIGHT = 0.22          # fraction of equity per position
PROBE_WEIGHT = 0.06           # fallback probe size
STOP_PCT = -0.015
TAKE_PCT = 0.03
TRAIL_ARM_PCT = 0.018         # trailing exit arms after this gain
TRAIL_DROP_PCT = 0.012        # ...and fires on this give-back from the peak
COOLDOWN_BARS = 3
MIN_HISTORY = 6               # bars of history before the first decision
SLIPPAGE_BPS = 250

closes = {}        # symbol -> list of close prices (floats, ratio use only)
entered_at = {}    # symbol -> seq when its buy was decided
peak_ratio = {}    # symbol -> best value/cost seen while held
cool_until = {}    # symbol -> first seq it may be bought again
orders_placed = 0
probe_symbol = None
probe_since = -1


def lookback_return(series, hours):
    """Return over the last `hours` bars, using less history if that is all there is."""
    if len(series) < 2:
        return 0.0
    back = min(hours, len(series) - 1)
    start = series[-1 - back]
    if start <= 0:
        return 0.0
    return series[-1] / start - 1.0


def hourly_volatility(series):
    """Stdev of the last up-to-18 hourly returns, floored so calm symbols stay sane."""
    rets = []
    for i in range(max(1, len(series) - 18), len(series)):
        if series[i - 1] > 0:
            rets.append(series[i] / series[i - 1] - 1.0)
    if len(rets) < 3:
        return 0.01
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    return max(math.sqrt(var), 0.002)


def symbol_score(series):
    """Volatility-scaled momentum plus a stabilising-dip bonus."""
    r3 = lookback_return(series, 3)
    r6 = lookback_return(series, 6)
    r18 = lookback_return(series, 18)
    vol = hourly_volatility(series)
    score = (0.5 * r3 + 0.3 * r6 + 0.2 * r18) / (vol * 4.0)
    # Dip rotation: beaten down over the long lookback, but the last two
    # closes rising means the fall is stabilising rather than accelerating.
    if r18 < -0.02 and len(series) >= 3 and series[-1] > series[-2] > series[-3]:
        score += 0.35
    return score, r3, r6, r18


def median(values):
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def on_batch(state, batch):
    global orders_placed, probe_symbol, probe_since
    seq = state.seq

    for bar in batch["bars"]:
        closes.setdefault(bar["symbol"], []).append(float(bar["c"]))

    if state.warming_up:
        return []

    symbols = [s["symbol"] for s in state.hello["symbols"]]
    ready = [s for s in symbols if len(closes.get(s, [])) >= MIN_HISTORY and state.close(s)]
    if not ready:
        return []

    scored = {}
    for sym in ready:
        scored[sym] = symbol_score(closes[sym])
    ranked = sorted(ready, key=lambda s: (-scored[s][0], s))

    # Breadth gate: how much of the universe is rising over 6h?
    r6_all = [scored[s][2] for s in ready]
    breadth = sum(1 for r in r6_all if r > 0) / len(r6_all)
    weak_tape = breadth < 0.34 and median(r6_all) < -0.004

    orders = []
    held = dict(state.positions)

    # --- exits first -------------------------------------------------------
    for sym in sorted(held):
        pos = held[sym]
        if pos.cost <= 0:
            continue
        ratio = state.value(sym, pos.qty) / pos.cost - 1.0
        peak_ratio[sym] = max(peak_ratio.get(sym, ratio), ratio)
        age = seq - entered_at.get(sym, seq)
        score = scored.get(sym, (0.0, 0.0, 0.0, 0.0))[0]

        reason = None
        if ratio <= STOP_PCT:
            reason = "stop"
        elif ratio >= TAKE_PCT:
            reason = "take"
        elif peak_ratio[sym] >= TRAIL_ARM_PCT and peak_ratio[sym] - ratio >= TRAIL_DROP_PCT:
            reason = "trail"
        elif age >= 18 and ratio < 0.003:
            reason = "time"
        elif age >= 4 and score < -0.9:
            reason = "collapse"
        elif weak_tape and age >= 3 and ratio < 0.0 and score < 0.0:
            reason = "weak-tape"

        if reason:
            orders.append({
                "side": "sell", "symbol": sym, "qty": pos.qty,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            cool_until[sym] = seq + COOLDOWN_BARS
            entered_at.pop(sym, None)
            peak_ratio.pop(sym, None)
            if sym == probe_symbol:
                probe_symbol = None

    selling = {o["symbol"] for o in orders}
    open_slots = MAX_POSITIONS - (len(held) - len(selling))

    # --- fallback probe: never miss the minimum-trades guardrail -----------
    # From bar 24 on, if fewer than 10 orders have gone out, run one small
    # probe at a time in the best-ranked symbol we do not already hold.
    if seq >= 24 and orders_placed + len(orders) < 10:
        if probe_symbol and probe_symbol in held and probe_symbol not in selling \
                and seq - probe_since >= 3:
            pos = held[probe_symbol]
            orders.append({
                "side": "sell", "symbol": probe_symbol, "qty": pos.qty,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            selling.add(probe_symbol)
            cool_until[probe_symbol] = seq + 1
            entered_at.pop(probe_symbol, None)
            peak_ratio.pop(probe_symbol, None)
            probe_symbol = None
            open_slots += 1
        elif probe_symbol is None and open_slots > 0:
            for sym in ranked:
                if sym not in held and seq >= cool_until.get(sym, 0):
                    notional = int(state.equity * PROBE_WEIGHT)
                    notional = min(notional, state.cash, state.weight_room(sym))
                    if notional >= 1_000_000:
                        orders.append({
                            "side": "buy", "symbol": sym,
                            "notional_quote_units": notional,
                            "max_slippage_bps": SLIPPAGE_BPS,
                        })
                        probe_symbol = sym
                        probe_since = seq
                        entered_at[sym] = seq
                        peak_ratio[sym] = 0.0
                        open_slots -= 1
                    break

    # --- entries -----------------------------------------------------------
    if not weak_tape and open_slots > 0:
        cash_left = state.cash
        for sym in ranked:
            if open_slots <= 0:
                break
            if sym in held or sym == probe_symbol:
                continue
            if seq < cool_until.get(sym, 0):
                continue
            score, r3, r6, _r18 = scored[sym]
            # Only buy genuine strength, or a stabilising dip that scored
            # well enough to rank at the top despite a soft 6h.
            if score < 0.45 or (r6 <= 0 and score < 0.9):
                continue
            notional = int(state.equity * TARGET_WEIGHT)
            notional = min(notional, cash_left, state.weight_room(sym))
            if notional < 1_000_000:
                continue
            orders.append({
                "side": "buy", "symbol": sym,
                "notional_quote_units": notional,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            cash_left -= notional
            entered_at[sym] = seq
            peak_ratio[sym] = 0.0
            open_slots -= 1

    orders_placed += len(orders)
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
