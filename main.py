"""Paper-trading bot for pumpfun-replay/v2 (10 SOL, six-hour forward window).

Fresh strategy for this sprint: composite-flow momentum, not price alone.
A coin is buyable only when several independent signals agree over a short
lookback window:
  * price momentum in a sane band (rising, not already vertical, not rolling
    over from its window peak),
  * breadth: several distinct buyers, not one wallet painting the tape,
  * flow: buy quote volume clearly ahead of sell quote volume,
  * depth: real SOL reserves already in the curve (so the 1%-of-reserve order
    cap still clears the 0.01 SOL round-trip guardrail) and growing.
Candidates are ranked by a composite score; stake scales with score and depth
but is hard-capped at ~0.03 SOL with at most 36 entries total: on the dev
window every house pilot and looser variant of this bot lost heavily to fee
drag from overtrading, so selectivity and small probes are the edge.
Exits are mechanical: take-profit, stop-loss, trailing stop once in profit,
reserve-collapse exit (real reserves draining = exits ahead of us), a
stagnation exit, and a time stop. A coin is never re-entered after exit.
If entries fall behind the pace needed for the 20-coin round-trip guardrail,
the momentum/flow floors relax in steps rather than sitting out entirely.
Deterministic: no clock, no randomness, sorted iteration everywhere.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry filters ----------------------------------------------------------
MIN_RESERVE = 10 * SOL          # real quote reserves before a coin is buyable
MAX_RESERVE = 50 * SOL         # beyond this the remaining multiple is thin
LOOKBACK_SLOTS = 375           # ~2.5 min at 2.5 slots/s
MOM_MIN = 1.20                 # price up >= 20% over lookback
MOM_MAX = 1.45                 # ...but not already vertical
PEAK_PROXIMITY = 0.93          # price within 7% of window peak (not rolling over)
MIN_BUYERS = 10                 # distinct buyers in lookback
MIN_FLOW_RATIO = 4.0           # buy quote volume / sell quote volume
MIN_BUY_VOLUME = 3 * SOL      # at least 3 SOL of buys in lookback

# --- sizing -----------------------------------------------------------------
STAKE_CAP = SOL // 33  # ~0.03 SOL: many small probes, fee drag capped
MAX_ENTRIES = 36       # stop opening new coins after this many entries
STAKE_FLOOR = SOL // 50        # 0.02 SOL min (guardrail round trip is 0.01)
SLIPPAGE_BPS = 1200

# --- exits ------------------------------------------------------------------
TAKE_PROFIT = 1.9             # +90% vs entry price
STOP_LOSS = 0.65               # -35%
TRAIL_ARM = 1.35               # trailing stop arms at +35%
TRAIL_GIVEBACK = 0.78          # ...fires 22% below peak
RESERVE_DROP = 0.65            # real reserves down 35% from held peak -> exit
STAGNATION_SLOTS = 1500         # ~10 min with < +2% -> exit, free the slot
STAGNATION_RATIO = 1.02
TIME_STOP_SLOTS = 2400         # ~16 min hard cap per trade

# mint -> deque of (slot, price, real_reserve) samples inside the lookback
samples = {}
# mint -> deque of (slot, is_buy, quote_lamports, user) trade prints
prints = {}
# mint -> {"entry_price", "peak", "peak_reserve", "slot"}
open_trades = {}
exited = set()
pending_buys = set()
first_slot = None
entries_made = 0


def price_of(curve):
    # Guardrail: a drained/degenerate curve (either reserve <= 0) has no
    # meaningful price; returning None keeps it out of entries and exits
    # instead of dividing by zero or trading on a zero/negative quote.
    if curve is None or curve.virtual_token_reserves <= 0:
        return None
    if curve.virtual_quote_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def record(state, batch):
    """Fold this batch's prints + one price sample per touched mint."""
    touched = set()
    for e in batch["events"]:
        mint = e["mint"]
        touched.add(mint)
        if e["event"] == "TradeEvent":
            try:
                quote = int(e.get("quote_amount") or e.get("sol_amount") or 0)
            except (TypeError, ValueError):
                quote = 0
            prints.setdefault(mint, deque()).append(
                (state.slot, bool(e.get("is_buy")), quote, e.get("user") or "")
            )
    cutoff = state.slot - LOOKBACK_SLOTS
    for mint in touched:
        curve = state.curves.get(mint)
        price = price_of(curve)
        if price is not None:
            samples.setdefault(mint, deque()).append(
                (state.slot, price, curve.real_quote_reserves)
            )
        for store in (samples.get(mint), prints.get(mint)):
            if store:
                while len(store) > 2 and store[0][0] < cutoff:
                    store.popleft()


def signals(mint, price):
    """(momentum, buyers, flow_ratio, buy_volume, reserve_growth) or None."""
    hist = samples.get(mint)
    tape = prints.get(mint)
    if not hist or len(hist) < 3 or not tape:
        return None
    base_price = hist[0][1]
    if base_price <= 0:
        return None
    peak = max(p for _, p, _ in hist)
    if price < peak * PEAK_PROXIMITY:
        return None  # rolling over: we would be buying someone else's exit
    buyers = set()
    buy_vol = sell_vol = 0
    for _, is_buy, quote, user in tape:
        if is_buy:
            buy_vol += quote
            if user:
                buyers.add(user)
        else:
            sell_vol += quote
    flow = buy_vol / max(sell_vol, 1)
    base_reserve = max(hist[0][2], 1)
    growth = hist[-1][2] / base_reserve
    return price / base_price, len(buyers), flow, buy_vol, growth


def pace_relaxation(state):
    """0 = strict, 1/2 = progressively looser floors to hit 20 round trips."""
    elapsed = state.slot - first_slot
    if elapsed > 42000 and entries_made < 20:
        return 2
    if elapsed > 30000 and entries_made < 12:
        return 1
    return 0


def on_batch(state, batch):
    global first_slot, entries_made
    if first_slot is None:
        first_slot = state.slot
    record(state, batch)
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    orders = []

    # Reconcile pending buys: filled -> position; vanished -> never chase.
    still_pending = {
        p.order["mint"] for p in state.pending.values() if p.order["side"] == "buy"
    }
    for mint in sorted(pending_buys - still_pending):
        pending_buys.discard(mint)
        if mint not in state.positions:
            exited.add(mint)

    # --- exits first ---------------------------------------------------------
    for mint in sorted(state.positions):
        curve = state.curves.get(mint)
        price = price_of(curve)
        if price is None or (curve is not None and curve.complete):
            continue
        trade = open_trades.get(mint)
        if trade is None:
            trade = open_trades[mint] = {
                "entry_price": price, "peak": price,
                "peak_reserve": curve.real_quote_reserves, "slot": state.slot,
            }
        trade["peak"] = max(trade["peak"], price)
        trade["peak_reserve"] = max(trade["peak_reserve"], curve.real_quote_reserves)
        if trade["entry_price"] <= 0:
            # Defensive: never divide by a degenerate entry price; re-anchor
            # to the current price so exits stay mechanical from here.
            trade["entry_price"] = price
            trade["peak"] = price
        ratio = price / trade["entry_price"]
        held = state.slot - trade["slot"]
        sell = (
            ratio >= TAKE_PROFIT
            or ratio <= STOP_LOSS
            or (trade["peak"] / trade["entry_price"] >= TRAIL_ARM
                and price <= trade["peak"] * TRAIL_GIVEBACK)
            or (trade["peak_reserve"] > 0
                and curve.real_quote_reserves <= trade["peak_reserve"] * RESERVE_DROP
                and ratio < 1.10)
            or (held >= STAGNATION_SLOTS and ratio < STAGNATION_RATIO)
            or held >= TIME_STOP_SLOTS
        )
        if sell and len(orders) < caps["max_orders_per_batch"]:
            orders.append({
                "side": "sell", "mint": mint,
                "token_amount": state.positions[mint].token_amount,
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            exited.add(mint)
            open_trades.pop(mint, None)

    # --- entries -------------------------------------------------------------
    relax = pace_relaxation(state)
    mom_floor = (MOM_MIN, 1.03, 1.005)[relax]
    buyers_floor = (MIN_BUYERS, 3, 2)[relax]
    flow_floor = (MIN_FLOW_RATIO, 1.25, 1.0)[relax]
    vol_floor = (MIN_BUY_VOLUME, SOL // 4, SOL // 10)[relax]

    slots_free = caps["max_open_positions"] - state.committed_position_count()
    ranked = []
    for mint in sorted(samples):
        if mint in exited or mint in state.positions or mint in pending_buys:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if not (MIN_RESERVE <= curve.real_quote_reserves <= MAX_RESERVE):
            continue
        price = price_of(curve)
        if price is None:
            continue
        sig = signals(mint, price)
        if sig is None:
            continue
        mom, buyers, flow, buy_vol, growth = sig
        if not (mom_floor <= mom <= MOM_MAX):
            continue
        if buyers < buyers_floor or flow < flow_floor or buy_vol < vol_floor:
            continue
        if growth < 1.0 and relax == 0:
            continue  # reserves shrinking while price rises: distribution
        # Composite: momentum dominates, breadth/flow/growth break ties.
        score = (
            (mom - 1.0) * 3.0
            + min(buyers, 20) * 0.02
            + min(flow, 6.0) * 0.05
            + min(growth - 1.0, 1.0) * 0.25
        )
        ranked.append((score, mint))
    ranked.sort(key=lambda item: (-item[0], item[1]))

    for score, mint in ranked:
        if entries_made >= MAX_ENTRIES:
            break
        if slots_free <= 0 or len(orders) >= caps["max_orders_per_batch"]:
            break
        cap = state.max_buy_lamports(mint)
        # Stake tier: stronger score -> nearer the cap; weak qualifiers probe.
        tier = STAKE_CAP if score >= 0.55 else SOL // 50
        amount = min(cap, tier)
        if amount < STAKE_FLOOR or free < amount + tx:
            continue
        orders.append({
            "side": "buy", "mint": mint, "quote_lamports": amount,
            "max_slippage_bps": SLIPPAGE_BPS,
        })
        pending_buys.add(mint)
        entries_made += 1
        curve = state.curves.get(mint)
        price = price_of(curve)
        if price is not None:
            open_trades[mint] = {
                "entry_price": price, "peak": price,
                "peak_reserve": curve.real_quote_reserves, "slot": state.slot,
            }
        free -= amount + tx
        slots_free -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
