"""The 15 swing / positional setups from 'Swing and Positional Trading Setups', as code.

Every setup works on daily or weekly bars (lengths in bars, so the 44 SMA becomes the 44-week SMA on the
weekly chart; calendar lengths like 52 weeks and the trend template's 50/150/200 days switch to their weekly
equal). Stage 2 is a weekly-chart setup, so it always runs on weekly bars.
Each function returns Signals (see backtest.py). Setups that can be 'about to trigger' also return
watch rows through WATCH_FNS.
"""
from __future__ import annotations

import numpy as np

from .backtest import Signal, NAN
from .features import Ctx, RIBBON


def _base(x: Ctx) -> np.ndarray:
    A = x.A
    return (A["market_ok"] > 0.5) & (A["turnover_ok"] > 0.5)


def _green(A, i):
    return A["close"][i] > A["open"][i]


def _rng_pos(A, i):
    r = A["high"][i] - A["low"][i]
    return (A["close"][i] - A["low"][i]) / r if r > 0 else 0.5


def _finite(*vals):
    return all(v == v for v in vals)


def _rng(x: Ctx, start: int, back: int = 0):
    """Bars to test. A scan sets params['from'] so only the last bars are looked at (back = extra history
    a setup needs to rebuild its state)."""
    return range(max(start, x.params.get("from", 0) - back), x.n)


# 1. 44 MA pullback -----------------------------------------------------------------------------
def s01(x: Ctx):
    A, out = x.A, []
    o, h, l, c, v = A["open"], A["high"], A["low"], A["close"], A["volume"]
    m, vm = A["sma44"], A["vma20"]
    ok = _base(x)
    use_macd = x.params.get("macd_filter", False)
    for i in _rng(x, 50):
        if not ok[i] or not _finite(m[i], m[i - 5], vm[i - 1]):
            continue
        if not (m[i] > m[i - 5] and c[i] > m[i] and c[i] > o[i] and abs(l[i] - m[i]) / m[i] <= 0.01):
            continue
        if not (v[i - 3:i] < vm[i - 1]).all():
            continue
        if use_macd and not A["macd"][i] > 0:
            continue
        out.append(Signal(i, "s01", mode="stop", level=h[i], valid=3, stop=l[i] * 0.999,
                          target_r=2, use_target=False, partial=(0.5, "r", 2.0), trail="sma44", trail_from=1))
    return out


# 2. 2MA first pullback ---------------------------------------------------------------------------
def s02(x: Ctx):
    A, out = x.A, []
    o, h, l, c = A["open"], A["high"], A["low"], A["close"]
    m44, m200 = A["sma44"], A["sma200"]
    ok = _base(x)
    tr = x.params.get("s02_target_r", 3.0)
    last_cross, touched = -10**9, False
    for i in _rng(x, 205, back=80):
        if not _finite(m44[i], m200[i], m44[i - 1], m200[i - 1]):
            continue
        if m44[i] > m200[i] and m44[i - 1] <= m200[i - 1]:
            last_cross, touched = i, False
        if i - last_cross > 40 or touched:
            continue
        rising = m44[i] > m44[i - 5] and m200[i] > m200[i - 5]
        if l[i] <= m44[i] and c[i] > m44[i]:
            if c[i] > o[i] and rising and c[i] > m200[i] and ok[i]:
                out.append(Signal(i, "s02", mode="stop", level=h[i], valid=3, stop=l[i] * 0.999,
                                  target_r=tr, max_hold=160))
            touched = True                       # later pullbacks don't count
    return out


# 3. 44 MA Blast (double bottom at the 44 SMA) ------------------------------------------------------
def s03(x: Ctx):
    A, out = x.A, []
    o, h, l, c, v = A["open"], A["high"], A["low"], A["close"], A["volume"]
    m = A["sma44"]
    ok = _base(x)
    tr = x.params.get("s03_target_r", 2.0)
    for i in _rng(x, 60):
        if not ok[i] or not (c[i] > o[i]) or not _finite(m[i], m[i - 5]) or not m[i] > m[i - 5]:
            continue
        b2 = i if l[i] <= l[i - 1] else i - 1
        if abs(l[b2] - m[b2]) / m[b2] > 0.03:
            continue
        found = False
        for k in range(b2 - 30, b2 - 4):
            if k < 3 or not _finite(m[k]):
                continue
            if l[k] != l[k - 3:k + 4].min():
                continue
            if abs(l[k] - l[b2]) / l[k] > 0.02 or abs(l[k] - m[k]) / m[k] > 0.03:
                continue
            mid_hi = h[k + 1:b2].max() if b2 - k > 1 else 0
            mid_lo = l[k + 1:b2].min() if b2 - k > 1 else 0
            if mid_hi >= 1.03 * max(l[k], l[b2]) and mid_lo >= 0.98 * min(l[k], l[b2]):
                found = True
                break
        if found:
            out.append(Signal(i, "s03", mode="stop", level=h[i], valid=3, stop=l[b2] * 0.999, target_r=tr,
                              max_hold=120, info={"second_bottom": float(l[b2])}))
    return out


# 4. RSI Highway -------------------------------------------------------------------------------------
def s04(x: Ctx):
    A, out = x.A, []
    o, h, l, c, r = A["open"], A["high"], A["low"], A["close"], A["rsi"]
    rw, rm = A["rsi_w"], A["rsi_m"]
    ok = _base(x)
    for i in _rng(x, 30):
        if not ok[i] or not _finite(r[i], r[i - 1], rm[i]):
            continue
        htf = rm[i] > 60 and (rw[i] > 60 if x.tf == "daily" else True)
        if not htf:
            continue
        cross = r[i - 1] < 50 <= r[i]
        dip = (45 <= np.nanmin(r[i - 3:i]) <= 55 and r[i] > r[i - 1] and r[i] >= 50
               and np.nanmax(r[i - 15:i - 3]) > 58)
        if not (cross or dip):
            continue
        body, rng = abs(c[i] - o[i]), h[i] - l[i]
        strong = c[i] > o[i] and _rng_pos(A, i) >= 0.7
        hammer = rng > 0 and (min(o[i], c[i]) - l[i]) >= 2 * body and _rng_pos(A, i) >= 0.6
        engulf = c[i] > o[i] and c[i - 1] < o[i - 1] and c[i] >= o[i - 1] and o[i] <= c[i - 1]
        if strong or hammer or engulf:
            out.append(Signal(i, "s04", mode="stop", level=h[i], valid=3, stop=l[i] * 0.999,
                              rsi_exit=50, max_hold=400))
    return out


# 5. Weekly trap (failed breakdown) ------------------------------------------------------------------
def s05(x: Ctx):
    A, out = x.A, []
    h, l, c = A["high"], A["low"], A["close"]
    pl, ph, plow = A["prev_lo"], A["prev_hi"], A["period_low"]
    ok = _base(x)
    idx = x.df.index
    for i in _rng(x, 10):
        if not ok[i] or not _finite(pl[i], ph[i]):
            continue
        if x.tf == "daily" and idx[i].weekday() > 3:          # Monday to Thursday
            continue
        if l[i] < pl[i] and c[i] > pl[i]:
            out.append(Signal(i, "s05", mode="stop", level=h[i], valid=3, stop=plow[i] * 0.999,
                              target=ph[i], min_reward_r=1.0, max_hold=30))
    return out


# 6. Momentum burst ----------------------------------------------------------------------------------
def s06(x: Ctx):
    A, out = x.A, []
    o, l, c, v, vm = A["open"], A["low"], A["close"], A["volume"], A["vma20"]
    tt = A["trend_tt"] > 0.5
    ok = _base(x)
    for i in _rng(x, 25):
        if not (ok[i] and tt[i]) or not _finite(vm[i]):
            continue
        ch, ch1 = c[i] / c[i - 1] - 1, c[i - 1] / c[i - 2] - 1
        if (ch >= 0.04 and c[i] > o[i] and _rng_pos(A, i) >= 0.7 and v[i] > v[i - 1] and v[i] > 1.5 * vm[i]
                and c[i] >= c[i - 19:i + 1].max() and ch1 <= 0.02):
            out.append(Signal(i, "s06", mode="open", stop=l[i] * 0.999, day_exits=((3, 0.5), (5, 0.5)),
                              max_hold=5))
    return out


# 7. Base breakout (Qullamaggie) ---------------------------------------------------------------------
def _qull_base(x: Ctx, i: int, upto: int):
    """Tight base ending at bar upto-1 (2 to 8 weeks). Returns (base_high, start) or None."""
    A = x.A
    h, l, c = A["high"], A["low"], A["close"]
    lens = range(40, 9, -1) if x.tf == "daily" else range(8, 1, -1)
    for L in lens:
        s = upto - L
        if s < 70:
            continue
        bh, bl = h[s:upto].max(), l[s:upto].min()
        if (bh - bl) / bh >= 0.15:
            continue
        pre = l[max(0, s - 3 * x.P["M"]):s - x.P["M"] // 3 + 1]
        if not len(pre) or bh / pre.min() - 1 < 0.30:
            continue
        s10, s20 = A["sma10"], A["sma20"]
        if not (_finite(s10[upto - 1], s20[upto - 1], s20[s]) and s10[upto - 1] > s10[s] and s20[upto - 1] > s20[s]
                and bl >= s20[upto - 1] * 0.95):
            continue
        return bh, s
    return None


def s07(x: Ctx):
    A, out = x.A, []
    l, c, v, vm = A["low"], A["close"], A["volume"], A["vma20"]
    tt = A["trend_tt"] > 0.5
    ok = _base(x)
    for i in _rng(x, 80):
        if not (ok[i] and tt[i]) or not _finite(vm[i]) or v[i] < 1.5 * vm[i]:
            continue
        b = _qull_base(x, i, i)
        if b and c[i] > b[0]:
            out.append(Signal(i, "s07", mode="close", stop=l[i] * 0.999, max_risk_atr=1.5,
                              partial=(1 / 3, "day_profit", 3), be_after_partial=True, trail="sma10", trail_from=2,
                              info={"base_high": float(b[0])}))
    return out


def w07(x: Ctx):
    i = x.n - 1
    A = x.A
    if not (A["trend_tt"][i] > 0.5):
        return None
    b = _qull_base(x, i + 1, i + 1)
    if b and A["close"][i] <= b[0] and A["close"][i] >= 0.97 * b[0]:
        return {"level": float(b[0]), "stop": float(A["low"][i]), "note": "close above the base high on 1.5x volume"}
    return None


# 8. New-high breakout (O'Neil / Minervini) -----------------------------------------------------------
def s08(x: Ctx):
    A, out = x.A, []
    c, v, vm = A["close"], A["volume"], A["vma50"]
    tt = A["trend_tt"] > 0.5
    ok = _base(x)
    Y, B = x.P["Y"], 15 if x.tf == "daily" else 3
    for i in _rng(x, Y + 1):
        if not (ok[i] and tt[i]) or not _finite(vm[i]) or v[i] < 1.4 * vm[i]:
            continue
        prior = c[i - Y:i]
        if c[i] <= prior.max():
            continue
        if Y - 1 - int(np.argmax(prior)) < B:          # last closing high at least 3 weeks ago
            continue
        out.append(Signal(i, "s08", mode="close", stop_pct=0.075, target_pct=0.20, use_target=False,
                          partial=(0.5, "pct", 0.20), trail="sma50", trail_from=2, max_hold=400))
    return out


def w08(x: Ctx):
    A, i, Y = x.A, x.n - 1, x.P["Y"]
    if i < Y or not (A["trend_tt"][i] > 0.5):
        return None
    c = A["close"]
    prior = c[i - Y + 1:i + 1]
    top = prior.max()
    if c[i] < top and c[i] >= 0.97 * top and Y - 1 - int(np.argmax(prior)) >= (15 if x.tf == "daily" else 3):
        return {"level": float(top), "stop": float(top * 0.925), "note": "new 52-week closing high on 1.4x volume"}
    return None


# 9. Stage 2 breakout (weekly) ----------------------------------------------------------------------
def s09(x: Ctx):
    """x must be a weekly context."""
    A, out = x.A, []
    h, l, c, v, m = A["high"], A["low"], A["close"], A["volume"], A["sma30"]
    ok = (A["turnover_ok"] > 0.5) & (A["bench_stage2"] > 0.5)
    for i in _rng(x, 45):
        if not ok[i] or not _finite(m[i], m[i - 5]):
            continue
        if not (m[i] >= m[i - 1] and abs(m[i - 1] - m[i - 6]) / m[i - 6] <= 0.03):
            continue
        for L in (52, 40, 30, 20, 15):
            s = i - L
            if s < 1:
                continue
            bh, bl = h[s:i].max(), l[s:i].min()
            if (bh - bl) / bl > 0.35:
                continue
            if c[i] > bh and c[i - 1] <= bh and v[i] >= 2 * v[s:i].mean():
                stop = max(bl, m[i]) if m[i] < c[i] else bl
                out.append(Signal(i, "s09", mode="close", stop=stop * 0.995, trail="sma30", trail_from=2,
                                  max_hold=104, info={"base_high": float(bh), "base_low": float(bl)}))
            break
    return out


# 10 / 11. Ankur Patel: range contraction after a 6.5% day, delayed episodic pivot ----------------------
def _tight_after(x: Ctx, d: int, i: int) -> bool:
    A = x.A
    o, h, l, c = A["open"], A["high"], A["low"], A["close"]
    e10, e20, at = A["ema10"], A["ema20"], A["atr"]
    if not _finite(e10[i], e20[i], at[i]):
        return False
    if l[d + 1:i + 1].min() <= l[d] or not e10[i] > e20[i]:
        return False
    tight = (h[i] - l[i]) <= 0.7 * at[i] and abs(c[i] - o[i]) <= 0.5 * (h[i] - l[i] + 1e-9)
    near = min(abs(c[i] - e10[i]) / e10[i], abs(c[i] - e20[i]) / e20[i]) <= 0.03
    return tight and near


def _patel(x: Ctx, name: str, is_event):
    A, out = x.A, []
    ok = _base(x)
    h = A["high"]
    events = [d for d in _rng(x, 60, back=20) if is_event(d)]
    lo, hi = (3, 15) if x.tf == "daily" else (1, 4)
    for d in events:
        for i in range(d + lo, min(x.n, d + hi + 1)):
            if ok[i] and _tight_after(x, d, i):
                out.append(Signal(i, name, mode="stop", level=h[i], valid=3, stop_pct=0.025,
                                  target_pct=0.20, use_target=False, partial=(0.5, "pct", 0.20), trail="ema10",
                                  trail_from=2, flat_bars=6, flat_pct=0.05, max_hold=200, info={"event_day": int(d)}))
    return out


def s10(x: Ctx):
    A = x.A
    c, v, vm = A["close"], A["volume"], A["vma50"]
    m6 = x.P["m6"]

    def ev(d):
        return (_finite(vm[d]) and c[d] / c[d - 1] - 1 >= 0.065 and v[d] >= 2 * vm[d]
                and c[d] / np.nanmin(c[max(0, d - m6):d + 1]) < 2.0)
    return _patel(x, "s10", ev)


def s11(x: Ctx):
    A = x.A
    o, c, v, vm = A["open"], A["close"], A["volume"], A["vma50"]
    q = x.P["mo3"]

    def ev(d):
        if d - q < 1 or not _finite(vm[d]):
            return False
        big = c[d] / c[d - 1] - 1 >= 0.08 or (o[d] / c[d - 1] - 1 >= 0.04 and c[d] / c[d - 1] - 1 >= 0.065)
        return big and v[d] >= 3 * vm[d] and c[d - 1] / c[d - 1 - q] - 1 <= 0.15
    return _patel(x, "s11", ev)


# 12. Swing-high break (Vijay Thakkar) ------------------------------------------------------------------
def s12(x: Ctx):
    A, out = x.A, []
    h, l, c, m = A["high"], A["low"], A["close"], A["sma150"]
    hi52 = A["hi52"]
    ok = _base(x)
    ph, pl = x.piv3
    tr = x.params.get("s12_target_r", 2.0)
    for i in _rng(x, 160):
        if not ok[i] or not _finite(m[i], m[i - 20], hi52[i]):
            continue
        if not (c[i] > m[i] and m[i] > m[i - 20] and c[i] >= 0.85 * hi52[i]):
            continue
        hs = ph[ph <= i - 3]
        ls = pl[pl <= i - 3]
        if not len(hs) or not len(ls):
            continue
        sh, sl = h[hs[-1]], l[ls[-1]]
        if c[i] < sh and sl < c[i] and h[hs[-1] + 1:i + 1].max() < sh:
            out.append(Signal(i, "s12", mode="stop", level=sh, valid=1, stop=sl * 0.999, target_r=tr, max_hold=60,
                              max_risk_pct=0.10 if x.tf == "daily" else 0.20))
    return out


# 13. EMA ribbon pullback -------------------------------------------------------------------------------
def s13(x: Ctx):
    A, out = x.A, []
    h, l, c = A["high"], A["low"], A["close"]
    e10, e100 = A["ema10"], A["ema100"]
    rib = np.vstack([A[f"ema{k}"] for k in RIBBON])
    with np.errstate(invalid="ignore"):
        tight = (np.abs(rib - c).max(axis=0) / c) <= 0.03
    ok = _base(x)
    last = -100
    for i in _rng(x, 110):
        if not ok[i] or i - last <= 5 or not _finite(e10[i], e100[i], e10[i - 1]):
            continue
        if not (tight[i - 9:i + 1].any() and c[i] > e100[i]):
            continue
        if not (l[i - 5:i + 1] <= e10[i - 5:i + 1]).any():
            continue
        if c[i - 1] <= e10[i - 1] and c[i] > e10[i]:
            last = i
            out.append(Signal(i, "s13", mode="stop", level=h[i], valid=3, stop=l[i - 5:i + 1].min() * 0.999,
                              target_r=2, max_hold=60))
    return out


# 14. Supertrend + 200 EMA -------------------------------------------------------------------------------
def s14(x: Ctx):
    A, out = x.A, []
    c, st, d, e200 = A["close"], A["st"], A["st_dir"], A["ema200"]
    ok = _base(x)
    for i in _rng(x, 201):
        if ok[i] and d[i] == 1 and d[i - 1] == -1 and _finite(e200[i]) and c[i] > st[i] and c[i] > e200[i]:
            out.append(Signal(i, "s14", mode="open", stop_atr=1.0, target_atr=4.0, max_hold=120))
    return out


# 15. Darvas box breakout ---------------------------------------------------------------------------------
def darvas_boxes(h, l):
    """Completed boxes as (complete_bar, top, bottom). A top is a high not beaten for the next 3 bars;
    the bottom is the lowest low after the top, held for 3 bars."""
    n, out = len(h), []
    i = 0
    while i < n - 4:
        if h[i] >= h[i + 1:i + 4].max() and (i == 0 or h[i] > h[i - 1]):
            top = h[i]
            j, done = i + 1, False
            while j < n - 3:
                if h[j] > top:
                    break
                b = l[j]
                if (l[j + 1:j + 4] > b).all() and h[j:j + 4].max() <= top:
                    out.append((j + 3, top, b))
                    done = True
                    break
                j += 1
            i = j if done else max(j, i + 1)
        else:
            i += 1
    return out


def s15(x: Ctx):
    A, out = x.A, []
    h, l, c, hi52 = A["high"], A["low"], A["close"], A["hi52"]
    ok = _base(x)
    boxes = darvas_boxes(h, l)
    frm = x.params.get("from", 0)
    for k, (cb, top, bot) in enumerate(boxes):
        if k + 1 < len(boxes) and boxes[k + 1][0] < frm:
            continue
        nxt = boxes[k + 1][0] if k + 1 < len(boxes) else x.n
        if (top - bot) / bot < 0.03:
            continue
        for i in range(cb, min(nxt, x.n)):
            if i > cb and h[i] > top:
                break                                     # already broken out
            if l[i] < bot:
                break                                     # box failed
            if ok[i] and _finite(hi52[i]) and c[i] >= 0.9 * hi52[i] and c[i] <= top:
                out.append(Signal(i, "s15", mode="stop", level=top, valid=1, stop=bot * 0.995,
                                  target=top + 2 * (top - bot), max_hold=120,
                                  info={"box_top": float(top), "box_bottom": float(bot)}))
    return out


SETUPS = {
    "s01": ("1. 44 MA pullback", s01),
    "s02": ("2. 2MA first pullback", s02),
    "s03": ("3. 44 MA Blast (double bottom)", s03),
    "s04": ("4. RSI Highway", s04),
    "s05": ("5. Weekly trap (failed breakdown)", s05),
    "s06": ("6. Momentum burst", s06),
    "s07": ("7. Base breakout (Qullamaggie)", s07),
    "s08": ("8. New-high breakout (O'Neil)", s08),
    "s09": ("9. Stage 2 breakout (weekly)", s09),
    "s10": ("10. Range contraction after 6.5% day", s10),
    "s11": ("11. Delayed episodic pivot", s11),
    "s12": ("12. Swing-high break", s12),
    "s13": ("13. EMA ribbon pullback", s13),
    "s14": ("14. Supertrend + 200 EMA", s14),
    "s15": ("15. Darvas box breakout", s15),
}
WATCH_FNS = {"s07": w07, "s08": w08}
WEEKLY_ONLY = {"s09"}
# setups the document marks as not suited to ETFs
NOT_FOR_ETF = {"s06", "s10", "s11"}
