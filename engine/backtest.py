"""Signals, the trade simulator and the statistics.

A setup turns a price history into Signals. A Signal is decided after the close of bar i and says how to
enter (next open, above a level within N bars, or at the close of bar i), where the stop is, the target,
and which exits apply. The simulator walks the bars after the entry and books the result in R
(1R = entry - stop). No brokerage or slippage. When the stop and the target fall inside the same bar,
the stop is assumed to come first (the cautious reading).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, asdict

import numpy as np
import pandas as pd

NAN = float("nan")


def isnum(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))


@dataclass
class Signal:
    i: int                          # signal bar (decided after its close)
    setup: str
    mode: str = "open"              # open | stop | close
    level: float = NAN              # stop mode: buy when price trades above this
    valid: int = 1                  # stop mode: bars the order stays live
    stop: float = NAN               # absolute stop
    stop_pct: float = NAN           # stop = entry * (1 - stop_pct)
    stop_atr: float = NAN           # stop = entry - stop_atr * ATR
    min_stop_atr: float = NAN       # stop at least this many ATR under the entry
    target: float = NAN             # absolute target
    target_r: float = NAN
    target_pct: float = NAN
    target_atr: float = NAN
    target_min_r: float = NAN       # absolute target, but at least this many R
    use_target: bool = True         # False: the target is only used by a partial of kind "target"
    partial: tuple | None = None    # (fraction, kind, value): kind r | pct | target | day_profit
    be_after_partial: bool = False  # move the stop to the entry after the partial
    day_exits: tuple = ()           # ((bar, fraction of the starting size), ...) sold at that bar's close
    trail: str | None = None        # column: exit on a close below it
    trail_from: int = 1             # bar number (entry bar = 1) from which the trail counts
    rsi_exit: float = NAN           # exit on a close with RSI below this
    fail_level: float = NAN         # failed breakout: a close below this ...
    fail_bars: int = 0              # ... within this many bars exits the trade
    flat_bars: int = 0              # time stop: no close at least flat_pct above entry
    flat_pct: float = 0.0           #   within flat_bars bars -> exit
    time_exit: int = 0              # exit at the close of this bar
    max_hold: int = 250
    max_risk_pct: float = NAN       # skip if the stop is further than this
    max_risk_atr: float = NAN       # skip if entry - stop is more than this many ATR
    gap_skip_atr: float = NAN       # open mode: skip if the open is more than k ATR above the signal close
    min_reward_r: float = NAN       # skip if (target - entry) is less than this many R
    info: dict = field(default_factory=dict)


def plan(sig: Signal, entry: float, atr_i: float):
    """Stop, risk and target for an entry price. Returns None when the trade should be skipped."""
    if isnum(sig.stop_pct):
        stop = entry * (1 - sig.stop_pct)
    elif isnum(sig.stop_atr):
        stop = entry - sig.stop_atr * atr_i
    else:
        stop = sig.stop
    if not isnum(stop):
        return None
    if isnum(sig.min_stop_atr) and isnum(atr_i):
        stop = min(stop, entry - sig.min_stop_atr * atr_i)
    risk = entry - stop
    if not (risk > 0) or stop <= 0:
        return None
    if isnum(sig.max_risk_pct) and risk / entry > sig.max_risk_pct:
        return None
    if isnum(sig.max_risk_atr) and isnum(atr_i) and risk > sig.max_risk_atr * atr_i:
        return None
    tgt = NAN
    if isnum(sig.target):
        tgt = sig.target
        if isnum(sig.target_min_r):
            tgt = max(tgt, entry + sig.target_min_r * risk)
    elif isnum(sig.target_r):
        tgt = entry + sig.target_r * risk
    elif isnum(sig.target_pct):
        tgt = entry * (1 + sig.target_pct)
    elif isnum(sig.target_atr) and isnum(atr_i):
        tgt = entry + sig.target_atr * atr_i
    if isnum(tgt) and tgt <= entry:
        return None
    if isnum(sig.min_reward_r) and (not isnum(tgt) or (tgt - entry) < sig.min_reward_r * risk):
        return None
    return stop, risk, tgt


def simulate(df: pd.DataFrame, A: dict, sig: Signal) -> dict | None:
    """One trade from a signal. Returns a trade dict, or None when the entry never happened / was skipped.
    A trade still running at the last bar comes back with status 'open'."""
    o, h, l, c, at = A["open"], A["high"], A["low"], A["close"], A["atr"]
    n, i = len(c), sig.i
    if sig.mode == "close":
        e, entry = i, c[i]
    elif sig.mode == "open":
        if i + 1 >= n:
            return None
        e, entry = i + 1, o[i + 1]
        if isnum(sig.gap_skip_atr) and entry > c[i] + sig.gap_skip_atr * at[i]:
            return None
    else:
        e = None
        for j in range(i + 1, min(n, i + 1 + sig.valid)):
            if h[j] > sig.level:
                e, entry = j, max(o[j], sig.level)
                break
        if e is None:
            return None
    p = plan(sig, entry, at[i])
    if p is None:
        return None
    stop, risk, tgt = p
    pl = NAN
    if sig.partial:
        frac, kind, val = sig.partial
        pl = {"r": entry + val * risk if kind == "r" else NAN,
              "pct": entry * (1 + val) if kind == "pct" else NAN,
              "target": tgt if kind == "target" else NAN}.get(kind, NAN)
    rem, booked, part_done = 1.0, 0.0, False
    hi_close = entry
    reason, xj = "open", n - 1
    trail = A.get(sig.trail) if sig.trail else None
    rsi = A.get("rsi")
    exits = []

    def sell(frac, px, j, why):
        nonlocal rem, booked
        frac = min(frac, rem)
        if frac <= 0:
            return
        booked += frac * (px - entry)
        rem -= frac
        exits.append((j, px, frac, why))

    for j in range(e, n):
        k = j - e + 1
        intrabar = j > e or sig.mode != "close"
        if intrabar:
            first = j > e
            if l[j] <= stop:
                px = o[j] if (first and o[j] <= stop) else stop
                sell(rem, px, j, "stop" if not part_done or stop < entry else "breakeven")
            if rem > 0 and not part_done and isnum(pl) and h[j] >= pl:
                sell(sig.partial[0], max(o[j], pl) if first else pl, j, "partial")
                part_done = True
                if sig.be_after_partial:
                    stop = max(stop, entry)
            if rem > 0 and sig.use_target and isnum(tgt) and h[j] >= tgt:
                sell(rem, max(o[j], tgt) if first else tgt, j, "target")
        if rem <= 0:
            reason, xj = exits[-1][3], j
            break
        cj = c[j]
        hi_close = max(hi_close, cj)
        for bar, frac in sig.day_exits:
            if k == bar:
                sell(frac, cj, j, f"day {bar}")
        if sig.partial and sig.partial[1] == "day_profit" and not part_done and k == sig.partial[2] and cj > entry:
            sell(sig.partial[0], cj, j, "partial")
            part_done = True
            if sig.be_after_partial:
                stop = max(stop, entry)
        why = None
        if sig.fail_bars and k <= sig.fail_bars and isnum(sig.fail_level) and cj < sig.fail_level:
            why = "failed breakout"
        elif trail is not None and k >= sig.trail_from and isnum(trail[j]) and cj < trail[j]:
            why = "trail"
        elif isnum(sig.rsi_exit) and rsi is not None and isnum(rsi[j]) and rsi[j] < sig.rsi_exit:
            why = "rsi"
        elif sig.flat_bars and k == sig.flat_bars and hi_close < entry * (1 + sig.flat_pct):
            why = "time stop"
        elif sig.time_exit and k >= sig.time_exit:
            why = "time"
        elif k >= sig.max_hold:
            why = "max hold"
        if why and rem > 0:
            sell(rem, cj, j, why)
        if rem <= 1e-9:
            reason, xj = exits[-1][3] if exits else why, j
            break
    status = "closed" if rem <= 1e-9 else "open"
    if status == "open":
        booked += rem * (c[-1] - entry)
    idx = df.index
    avg_exit = entry + booked if True else NAN
    return {
        "setup": sig.setup, "signal_date": idx[i], "entry_date": idx[e], "entry": round(entry, 2),
        "stop": round(stop if not part_done else p[0], 2), "target": round(tgt, 2) if isnum(tgt) else None,
        "exit_date": idx[xj] if status == "closed" else None, "exit": round(avg_exit, 2),
        "R": booked / risk, "bars": xj - e + 1, "status": status, "reason": reason if status == "closed" else "open",
        "e_idx": e, "x_idx": xj,
    }


def run_signals(df: pd.DataFrame, A: dict, signals: list[Signal]) -> list[dict]:
    """Simulate signals in order, one position at a time per setup and symbol."""
    trades, busy_until = [], -1
    for s in sorted(signals, key=lambda z: z.i):
        if s.i <= busy_until:
            continue
        t = simulate(df, A, s)
        if t is None:
            continue
        trades.append(t)
        busy_until = t["x_idx"] if t["status"] == "closed" else len(df)
    return trades


def stats(trades: pd.DataFrame) -> dict:
    t = trades[trades["status"] == "closed"] if len(trades) else trades
    if not len(t):
        return {"trades": 0, "win_rate": None, "avg_R": None, "total_R": 0.0, "profit_factor": None,
                "max_dd_R": 0.0, "avg_bars": None, "open": int((trades["status"] == "open").sum()) if len(trades) else 0}
    r = t["R"].to_numpy()
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    eq = t.sort_values("exit_date")["R"].cumsum().to_numpy()
    dd = float((np.maximum.accumulate(np.concatenate([[0], eq])) - np.concatenate([[0], eq])).max())
    return {
        "trades": int(len(t)), "win_rate": round(100 * (r > 0).mean(), 1), "avg_R": round(float(r.mean()), 2),
        "total_R": round(float(r.sum()), 1), "profit_factor": round(pos / neg, 2) if neg > 0 else None,
        "max_dd_R": round(dd, 1), "avg_bars": round(float(t["bars"].mean()), 1),
        "open": int((trades["status"] == "open").sum()),
    }
