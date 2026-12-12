"""Trendline and chart-pattern breakouts (long only), as described in the document's breakout section.

Each geometry function looks at a breakout on bar i using only bars before i and swing points already
confirmed before i (a swing point with k bars each side is known k bars later). It returns the line
(anchor, price, slope) so the line's value can be read on any bar, the pattern stop and the measured target.
The shared breakout-day rules, entries and exits are applied in breakout_signals().
Calling a geometry with i = number of bars asks "is the pattern ready for a breakout tomorrow?",
which is how the scanner's WATCH rows are made.
"""
from __future__ import annotations

import numpy as np

from .backtest import Signal
from .features import Ctx


def _conf(piv: np.ndarray, i: int, k: int) -> np.ndarray:
    """Swing points confirmed by the close of bar i - 1."""
    return piv[piv <= i - 1 - k]


def _line(a0, p0, slope):
    return {"a0": int(a0), "p0": float(p0), "slope": float(slope)}


def lv(g: dict, t: int) -> float:
    return g["p0"] + g["slope"] * (t - g["a0"])


def _no_close_above(c, g, t0, t1, tol=1.0):
    for t in range(t0, t1 + 1):
        if c[t] > lv(g, t) * tol:
            return False
    return True


# ---------------------------------------------------------------- rectangle / ascending triangle
def g_rect(x: Ctx, i: int, asc: bool = False):
    A = x.A
    h, l, c = A["high"], A["low"], A["close"]
    ph, pl = _conf(x.piv3[0], i, 3), _conf(x.piv3[1], i, 3)
    if len(ph) < 2:
        return None
    p = ph[-1]
    if i - p > 60:
        return None
    best = None
    for q in ph[::-1][1:]:
        if i - q > 80:
            break
        if p - q < 10 or i - q < 15:
            continue
        top = max(h[q], h[p])
        if abs(h[q] - h[p]) / top > 0.015:
            continue
        seg_c, seg_h = c[q:i], h[q:i]
        if seg_c.max() > top or seg_h.max() > top * 1.015:
            continue
        low = l[q:i].min()
        height = top - low
        if not 0.03 <= height / top <= 0.30:
            continue
        best = (q, top, low, height)              # keep going: the earliest touch gives the longest base
    if not best:
        return None
    q, top, low, height = best
    lows = pl[(pl > q) & (pl < i)]
    if asc:
        if len(lows) < 2:
            return None
        lw = l[lows]
        if not (np.diff(lw) > 0).all() or lw[-1] < lw[0] * 1.02:
            return None
        return {"line": _line(i, top, 0.0), "stop": float(lw[-1]), "target": float(top + (top - lw[0])),
                "start": int(q), "level": float(top)}
    stop = float(l[lows[-1]]) if len(lows) else float(low)
    return {"line": _line(i, top, 0.0), "stop": stop, "target": float(top + height), "start": int(q), "level": float(top)}


def g_asc(x: Ctx, i: int):
    return g_rect(x, i, asc=True)


# ---------------------------------------------------------------- symmetrical triangle / falling wedge
def _converging(x: Ctx, i: int, kind: str):
    A = x.A
    h, l, c = A["high"], A["low"], A["close"]
    ph, pl = _conf(x.piv3[0], i, 3), _conf(x.piv3[1], i, 3)
    if len(ph) < 2 or len(pl) < 2:
        return None
    a, b = ph[-2], ph[-1]
    cc, d = pl[-2], pl[-1]
    su = (h[b] - h[a]) / (b - a)
    sl = (l[d] - l[cc]) / (d - cc)
    if kind == "sym":
        if not (su < 0 < sl) or max(abs(su), abs(sl)) / min(abs(su), abs(sl)) > 3:
            return None
    else:
        if not (su < 0 and sl < 0 and su < sl):
            return None
    if not max(a, cc) < min(b, d):
        return None
    start = min(a, cc)
    if not 15 <= i - start <= 100:
        return None
    U = _line(a, h[a], su)
    Lo = _line(cc, l[cc], sl)
    widest = lv(U, start) - lv(Lo, start)
    width = lv(U, i) - lv(Lo, i)
    if not (widest > 0 and 0 < width < 0.75 * widest):
        return None
    for t in range(start, i):
        if c[t] > lv(U, t) * 1.01 or c[t] < lv(Lo, t) * 0.99:
            return None
    tgt = lv(U, i) + widest if kind == "sym" else float(h[a])
    return {"line": U, "stop": float(l[d]), "target": float(tgt), "start": int(start), "lower": Lo,
            "level": float(lv(U, i))}


def g_sym(x, i):
    return _converging(x, i, "sym")


def g_wedge(x, i):
    return _converging(x, i, "wedge")


# ---------------------------------------------------------------- falling (descending) channel
CH_MIN, CH_MAX = 20, 120                    # channel length in bars
CH_TOL = 0.15                               # a touch is within this share of the channel width of its line
CH_SPREAD = 0.3                             # first and last touch on each line this share of the length apart


def g_chan(x: Ctx, i: int):
    """Falling channel: lower highs along a falling upper line and lower lows along a parallel lower line.

    Upper line: through two confirmed swing highs a < b (b one of the last three), falling, with no close
    more than 1% above it from a to bar i - 1. Lower line: the same slope, through the lowest low under the
    upper line since a. Unlike a falling wedge the two lines do not converge: at least two swing lows must sit
    near the lower line (within 15% of the channel width) and at least two swing highs near the upper
    one, and on each line the first and last touch are at least 30% of the channel length apart. The channel
    must fall by at least half its width over its length, or it is a flat range (rectangle).
    Among the fits, the one with the most touches wins, then the longer one.
    Stop: the last swing low near the lower line. Target: the breakout level plus the channel width.
    """
    A = x.A
    h, l, c = A["high"], A["low"], A["close"]
    ph, pl = _conf(x.piv3[0], i, 3), _conf(x.piv3[1], i, 3)
    ph, pl = ph[ph >= i - CH_MAX], pl[pl >= i - CH_MAX]
    if len(ph) < 2 or len(pl) < 2:
        return None
    best, key = None, None
    for b in ph[::-1][:3]:
        for a in ph[ph < b][::-1]:
            if b - a < 8 or not CH_MIN <= i - a <= CH_MAX or h[a] <= h[b]:
                continue
            su = (h[b] - h[a]) / (b - a)
            U = _line(a, h[a], su)
            t = np.arange(a, i)
            uv = h[a] + su * (t - a)
            if (c[a:i] > uv * 1.01).any():
                continue
            off = float((l[a:i] - uv).min())               # lower line = upper line + off (off < 0)
            width = -off
            if not 0.04 <= width / lv(U, i) <= 0.30:
                continue
            if -su * (i - a) < 0.5 * width:
                continue
            lows = pl[(pl > a) & (pl < i)]
            near_lo = lows[l[lows] <= h[a] + su * (lows - a) + off + CH_TOL * width]
            highs = ph[ph >= a]
            near_hi = highs[h[highs] >= h[a] + su * (highs - a) - CH_TOL * width]
            if len(near_lo) < 2 or len(near_hi) < 2:
                continue
            span = CH_SPREAD * (i - a)                 # touches spread out, not one dip counted twice
            if near_lo[-1] - near_lo[0] < span or near_hi[-1] - near_hi[0] < span:
                continue
            k = (len(near_lo) + len(near_hi), i - a)
            if key is None or k > key:
                key = k
                best = (a, U, off, width, int(near_lo[-1]), len(near_hi), len(near_lo))
    if not best:
        return None
    a, U, off, width, last_lo, nh, nl = best
    Lo = _line(a, h[a] + off, U["slope"])
    return {"line": U, "lower": Lo, "stop": float(l[last_lo]), "target": float(lv(U, i) + width),
            "start": int(a), "level": float(lv(U, i)), "touches": nh, "touches_low": nl}


# ---------------------------------------------------------------- down trendline (KedArc)
TL_LOOK = {"daily": 250, "weekly": 104}     # how far back (bars) to look for the high the decline started from
TL_GAP = 5                                  # bars between the two anchors at least


def _tline_fit(x: Ctx, i: int):
    """The down trendline as of bar i (using bars before i), or None.

    First anchor: the major swing high of the decline. Candidates are the confirmed swing highs of the last
    TL_LOOK bars that no later high goes above (the highest of them first, then later and lower ones).
    Second anchor: a later, lower swing high such that no close since the first anchor is above the line.
    Among those lines the one touching the most swing highs wins, then the longer one, then the flatter one.
    If every line from the major high has already been broken by a close, that decline is over: only a swing
    high made after the break can start a new trendline. Highs from inside the broken decline are never used,
    so a short-term high is not picked up right after the real breakout.
    """
    A = x.A
    h, c, at = A["high"], A["close"], A["atr"]
    lo = max(0, i - TL_LOOK.get(x.tf, 250))
    ph = _conf(x.piv5[0], i, 5)
    ph = ph[ph >= lo]
    if len(ph) < 2:
        return None
    # highest high after each swing high, up to bar i - 1
    seg = h[lo:i]
    after = np.r_[np.maximum.accumulate(seg[::-1])[::-1][1:], -np.inf]
    anchors = [a for a in ph if h[a] >= after[a - lo]]
    broken_at = -1
    for a in anchors:
        if a <= broken_at:
            continue
        bs = ph[(ph > a) & (ph - a >= TL_GAP)]
        if not len(bs):
            continue
        t = np.arange(a + 1, i)
        rise = (c[a + 1:i] - h[a]) / (t - a) if len(t) else np.empty(0)
        s_min = np.max(rise) if len(rise) else -np.inf
        sl = (h[bs] - h[a]) / (bs - a)
        ok = (sl < 0) & (sl >= s_min - 1e-12)
        if not ok.any():
            # first close above every line from this high: the decline from it ended there
            above = np.flatnonzero(rise > sl.max() + 1e-12)
            if len(above):
                broken_at = max(broken_at, int(a + 1 + above[0]))
            continue
        later = ph[ph > a]
        tol = np.where(at[later] == at[later], 0.25 * at[later], 0.01 * h[later])
        best, key = None, None
        for s in np.unique(sl[ok]):
            near = h[later] >= h[a] + s * (later - a) - tol
            k = (int(near.sum()), int(later[near].max() - a) if near.any() else 0, float(s))
            if key is None or k > key:
                best, key = s, k
        return {"a": int(a), "slope": float(best), "touches": key[0] + 1}
    return None


def g_tline(x: Ctx, i: int):
    A = x.A
    h, c = A["high"], A["close"]
    # The fit only changes when a new swing high is confirmed, a swing high leaves the look-back window,
    # the line is broken or a new high goes above its first anchor, so it is kept between bars to keep
    # backtests fast.
    cache = x.__dict__.setdefault("_tline", {})
    piv = x.piv5[0]
    npiv = int(np.searchsorted(piv, i - 1 - 5, side="right"))
    nlo = int(np.searchsorted(piv, max(0, i - TL_LOOK.get(x.tf, 250)), side="left"))
    hit = cache.get("i") == i - 1 and cache.get("npiv") == npiv and cache.get("nlo") == nlo
    if hit and cache["fit"] is not None:
        f = cache["fit"]
        lvl = h[f["a"]] + f["slope"] * (i - 1 - f["a"])
        hit = c[i - 1] <= lvl and h[i - 1] <= h[f["a"]]
    fit = cache["fit"] if hit else _tline_fit(x, i)
    cache.update(i=i, npiv=npiv, nlo=nlo, fit=fit)
    if fit is None:
        return None
    a = fit["a"]
    g = _line(a, h[a], fit["slope"])
    return {"line": g, "stop": float("nan"), "target": float("nan"), "start": int(a), "level": float(lv(g, i)),
            "touches": fit["touches"]}


# ---------------------------------------------------------------- bull flag / pennant
def g_flag(x: Ctx, i: int):
    A = x.A
    h, l, v, at = A["high"], A["low"], A["volume"], A["atr"]
    if i < 35:
        return None
    w = h[i - 15:i]
    t = i - 15 + int(np.argmax(w))
    if not 3 <= i - t <= 15:
        return None
    seg = l[t - 15:t]
    if not len(seg):
        return None
    p0 = t - 15 + int(np.argmin(seg))
    pole = h[t] - l[p0]
    if not (at[t] == at[t] and pole >= 5 * at[t]):
        return None
    fl = l[t + 1:i]
    if fl.min() < l[p0] + 0.5 * pole:
        return None
    if v[t + 1:i].mean() >= v[p0:t + 1].mean():
        return None
    slope = max((h[j] - h[t]) / (j - t) for j in range(t + 1, i))
    g = _line(t, h[t], min(slope, 0.0) if slope <= 0 else slope)
    return {"line": g, "stop": float(fl.min()), "target": float(lv(g, i) + pole), "start": int(p0),
            "level": float(lv(g, i))}


# ---------------------------------------------------------------- cup with handle
def g_cup(x: Ctx, i: int):
    A = x.A
    h, l, c = A["high"], A["low"], A["close"]
    ph = _conf(x.piv3[0], i, 3)
    for L in ph[::-1]:
        age = i - L
        if age < 35:
            continue
        if age > 160:
            break
        R = L + 1 + int(np.argmax(h[L + 1:i]))
        if not (h[L] * 0.95 <= h[R] <= h[L] * 1.03):
            continue
        if R - L < 25 or not 5 <= i - R <= 26:
            continue
        b = L + int(np.argmin(l[L:R + 1]))
        low = l[b]
        depth = (h[L] - low) / h[L]
        if not 0.08 <= depth <= 0.35 or not 0.2 <= (b - L) / (R - L) <= 0.8:
            continue
        if i - R < 2:
            continue
        hl = l[R + 1:i].min()
        if hl < low + 0.5 * (h[R] - low) or (h[R] - hl) / h[R] >= 0.15:
            continue
        if c[R + 1:i].max() > h[R]:
            continue
        top = float(h[R])
        return {"line": _line(i, top, 0.0), "stop": float(hl), "target": float(top + (top - low)), "start": int(L),
                "level": top}
    return None


# ---------------------------------------------------------------- double bottom
def g_dbot(x: Ctx, i: int):
    A = x.A
    h, l, c, at = A["high"], A["low"], A["close"], A["atr"]
    pl = _conf(x.piv3[1], i, 3)
    if len(pl) < 2:
        return None
    b = pl[-1]
    if i - b > 40:
        return None
    for a in pl[-2::-1]:
        if b - a < 10:
            continue
        if b - a > 60:
            break
        if abs(l[a] - l[b]) / l[a] > 0.03:
            continue
        lo = min(l[a], l[b])
        if l[a + 1:b].min() < lo:
            continue
        neck = h[a:b + 1].max()
        if neck < 1.05 * lo or neck - lo < 3 * at[b]:
            continue
        if c[b + 1:i].max() > neck if i > b + 1 else False:
            continue
        return {"line": _line(i, neck, 0.0), "stop": float(l[b]), "target": float(neck + (neck - lo)),
                "start": int(a), "level": float(neck)}
    return None


# ---------------------------------------------------------------- inverse head and shoulders
def g_ihs(x: Ctx, i: int):
    A = x.A
    h, l, c = A["high"], A["low"], A["close"]
    pl = _conf(x.piv3[1], i, 3)
    if len(pl) < 3:
        return None
    ls, hd, rs = pl[-3], pl[-2], pl[-1]
    if not (l[hd] <= 0.98 * l[ls] and l[hd] <= 0.98 * l[rs]):
        return None
    if abs(l[ls] - l[rs]) / min(l[ls], l[rs]) > 0.06:
        return None
    if not 0.5 <= (rs - hd) / (hd - ls) <= 2:
        return None
    if i - rs > 30:
        return None
    n1 = ls + int(np.argmax(h[ls:hd + 1]))
    n2 = hd + int(np.argmax(h[hd:rs + 1]))
    if n2 == n1:
        return None
    g = _line(n1, h[n1], (h[n2] - h[n1]) / (n2 - n1))
    if not _no_close_above(c, g, n2 + 1, i - 1):
        return None
    depth = lv(g, hd) - l[hd]
    return {"line": g, "stop": float(l[rs]), "target": float(lv(g, i) + depth), "start": int(ls),
            "level": float(lv(g, i))}


PATTERNS = {
    "p_rect": ("Horizontal resistance (rectangle)", g_rect),
    "p_asc": ("Ascending triangle", g_asc),
    "p_sym": ("Symmetrical triangle", g_sym),
    "p_wedge": ("Falling wedge", g_wedge),
    "p_chan": ("Falling channel", g_chan),
    "p_tline": ("Down trendline breakout (KedArc)", g_tline),
    "p_tline_rt": ("Down trendline breakout, retest entry", g_tline),
    "p_flag": ("Bull flag / pennant", g_flag),
    "p_cup": ("Cup with handle", g_cup),
    "p_dbot": ("Double bottom", g_dbot),
    "p_ihs": ("Inverse head and shoulders", g_ihs),
}


def _momentum_day(A, i) -> bool:
    o, h, l, c, v, vm, at = A["open"], A["high"], A["low"], A["close"], A["volume"], A["vma20"], A["atr"]
    r = h[i] - l[i]
    return (c[i] > o[i] and r > 0 and (c[i] - l[i]) / r >= 2 / 3 and r >= at[i]
            and vm[i] == vm[i] and v[i] >= 1.5 * vm[i])


def _touch_note(g) -> str:
    s = f"line touched {g['touches']}x"
    if g.get("touches_low"):
        s = f"upper line touched {g['touches']}x, lower {g['touches_low']}x"
    return s


def _make(name, i, g, trail: bool, x: Ctx):
    lvl = lv(g["line"], i)
    info = {"level": round(lvl, 2), "start": g.get("start"), "line": g["line"]}
    if g.get("lower"):
        info["lower"] = g["lower"]
    if g.get("touches"):
        info["note"] = _touch_note(g)
    common = dict(mode="open", gap_skip_atr=1.0, fail_level=lvl, fail_bars=5, info=info)
    if name.startswith("p_tline"):
        s = Signal(i, name, stop_atr=2.0, target_r=2.0, time_exit=60, **common)
    else:
        s = Signal(i, name, stop=g["stop"] * 0.995, min_stop_atr=0.5, max_risk_pct=0.10,
                   target=g["target"], target_min_r=2.0, time_exit=60, **common)
    if trail:
        s.setup = name + "_trail"
        s.use_target = False
        s.partial = (0.5, "target", 0)
        s.trail, s.trail_from, s.time_exit, s.max_hold = "ema20", 6, 0, 120
    return s


def breakout_signals(x: Ctx, name: str, trail: bool = False) -> list[Signal]:
    A = x.A
    c, o, l, at, e200 = A["close"], A["open"], A["low"], A["atr"], A["ema200"]
    ok = (A["market_ok"] > 0.5) & (A["turnover_ok"] > 0.5)
    geo = PATTERNS[name][1]
    out = []
    start = max(60, x.params.get("from", 0) - (12 if name == "p_tline_rt" else 0))
    for i in range(start, x.n):
        if not ok[i] or not (e200[i] == e200[i] and c[i] > e200[i]):
            continue
        if name.startswith("p_tline"):
            pass
        elif not _momentum_day(A, i):
            continue
        g = geo(x, i)
        if not g:
            continue
        L = g["line"]
        if name.startswith("p_tline"):
            if not (c[i] > lv(L, i) and c[i - 1] <= lv(L, i - 1)):
                continue
        elif not (c[i] >= lv(L, i) * 1.005 and c[i - 1] < lv(L, i - 1)):
            continue
        if name == "p_tline_rt":
            for j in range(i + 1, min(x.n, i + 11)):
                lj = lv(L, j)
                if c[j] < lj:
                    break
                if l[j] <= lj + 0.5 * at[j] and c[j] > lj and c[j] > o[j]:
                    s = _make(name, j, g, trail, x)
                    s.fail_level = lv(L, i)
                    out.append(s)
                    break
            continue
        out.append(_make(name, i, g, trail, x))
    return out


def watch(x: Ctx, name: str):
    """Pattern ready for a breakout on the next bar: close within 3% under the line."""
    if name == "p_tline_rt":
        return None
    g = PATTERNS[name][1](x, x.n)
    if not g:
        return None
    A, i = x.A, x.n - 1
    nxt = lv(g["line"], x.n)
    c = A["close"][i]
    if not (c < nxt and c >= 0.97 * nxt):
        return None
    if not (A["ema200"][i] == A["ema200"][i] and c > A["ema200"][i]):
        return None
    lvl = nxt * (1.0 if name == "p_tline" else 1.005)
    stop = g["stop"] * 0.995 if g["stop"] == g["stop"] else lvl - 2 * A["atr"][i]
    return {"level": float(lvl), "stop": float(min(stop, lvl - 0.5 * A["atr"][i])),
            "target": float(g["target"]) if g["target"] == g["target"] else None,
            "line": g["line"], "lower": g.get("lower"), "start": g.get("start"),
            "note": "close above the line" + ("" if name == "p_tline" else " on 1.5x volume, strong green candle")
                    + (f" ({_touch_note(g)})" if g.get("touches") else "")}
