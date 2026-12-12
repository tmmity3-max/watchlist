"""Hand-drawn charts that check the pattern breakouts fire on the breakout day and not before.
Run: python -m pytest tests  (or python tests/test_patterns.py)"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import features, patterns  # noqa: E402

P = {"ignore_market": True, "min_turnover_cr": 0, "min_turnover_etf_cr": 0, "from": 0}


def frame(closes, big=()):
    """Bars around a close path; days in `big` are wide green bars on 3x volume closing near the high."""
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * 1.004
    lo = np.minimum(o, c) * 0.996
    v = np.full(len(c), 1e6)
    for i in big:
        o[i] = c[i - 1]
        lo[i] = o[i] * 0.998
        h[i] = c[i] * 1.002
        v[i] = 4e6
    idx = pd.bdate_range("2020-01-01", periods=len(c))
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": v}, index=idx)


def ctx(df):
    x = features.build("TEST", df, df, "daily", P, is_etf=False)
    x.params = dict(P)
    return x


def uptrend(n=260, start=100.0, end=200.0):
    return list(np.linspace(start, end, n) * (1 + 0.004 * np.sin(np.arange(n) / 2)))


def test_rectangle_breakout_fires_on_breakout_day():
    base = uptrend()
    top = base[-1] * 1.02
    # a flat range for 40 days: two touches of the top, lows about 10% under it
    wave = [top * (0.92 + 0.07 * (0.5 + 0.5 * np.cos(2 * np.pi * k / 20))) for k in range(41)]
    pre = base + wave
    bo = len(pre)
    closes = pre + [top * 1.04, top * 1.05, top * 1.06]
    df = frame(closes, big=[bo])
    sigs = patterns.breakout_signals(ctx(df), "p_rect")
    days = [s.i for s in sigs]
    assert bo in days, days
    assert all(d >= bo for d in days), days


def test_falling_trendline_breakout_fires_once_on_the_cross():
    base = uptrend(260, 100, 200)
    # three falling swing highs (each a 7-bar hump), then a close above the line through them
    seg = []
    peak = 200.0
    for k in range(4):
        hump = [peak * (0.95 + 0.05 * np.sin(np.pi * t / 8)) for t in range(9)]
        seg += hump
        peak *= 0.97
    pre = base + seg
    bo = len(pre)
    closes = pre + [pre[-1] * 1.06, pre[-1] * 1.07, pre[-1] * 1.08]
    df = frame(closes, big=[bo])
    x = ctx(df)
    sigs = patterns.breakout_signals(x, "p_tline")
    days = [s.i for s in sigs if s.i >= 260]
    assert days and days[0] == bo, days


def path(points):
    """Closes through (bar, price) way points, straight lines in between."""
    out = []
    for (b0, p0), (b1, p1) in zip(points, points[1:]):
        out += list(np.linspace(p0, p1, b1 - b0, endpoint=False))
    return out + [points[-1][1]]


def test_trendline_starts_from_the_major_high():
    # like CGCL early 2026: a peak near 285, a fall, then lower highs along one line
    # (265, 245, 232) and a close above it. The line must start at the 285 peak,
    # not at the two most recent small highs.
    pre = uptrend(260, 60, 230) + path([(0, 230), (25, 285), (40, 245), (55, 265), (70, 228),
                                          (85, 245), (95, 222), (105, 232), (120, 212), (126, 216)])[1:]
    peak = 260 + 25 - 1
    x0 = ctx(frame(pre))
    g = patterns.g_tline(x0, len(pre))
    assert g and abs(g["start"] - peak) <= 1, (g, peak)
    lvl = patterns.lv(g["line"], len(pre))
    closes = pre + [lvl * 1.02, lvl * 1.03, lvl * 1.04]
    x = ctx(frame(closes))
    sigs = [s for s in patterns.breakout_signals(x, "p_tline") if s.i >= 260]
    assert sigs and sigs[0].i == len(pre), [s.i for s in sigs]
    assert abs(sigs[0].info["start"] - peak) <= 1, sigs[0].info


def test_trendline_cache_matches_a_fresh_fit():
    for seed in (7, 11, 23, 42):
        rng = np.random.default_rng(seed)
        c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.018, 900)))
        x = ctx(frame(c))
        for i in range(60, x.n + 1):
            g = patterns.g_tline(x, i)
            f = patterns._tline_fit(x, i)
            assert (g is None) == (f is None), (seed, i)
            if g:
                assert g["start"] == f["a"] and abs(g["line"]["slope"] - f["slope"]) < 1e-12, (seed, i)


def test_cgcl_no_second_breakout_from_a_lower_high():
    # Real CGCL bars. The line from the 287.45 high of Sep 2026 was broken on Dec 10 (close 239.97).
    # On Dec 11 the old code drew a new line from the 258.8 high of late October, inside the same fall,
    # and gave a second breakout. After a break only a high made later may start a new line.
    import types
    from engine.indicators import pivots
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from cgcl_daily_tail import HIGH, CLOSE
    h, c = np.array(HIGH), np.array(CLOSE)
    n = len(h)
    x = types.SimpleNamespace(A={"high": h, "close": c, "atr": np.full(n, np.nan)}, tf="daily",
                              piv5=pivots(h, h, 5), n=n)
    dec10 = n - 2
    f = patterns._tline_fit(x, dec10)
    assert f and h[f["a"]] == 287.45, f
    lvl = h[f["a"]] + f["slope"] * (dec10 - f["a"])
    assert c[dec10] > lvl and c[dec10 - 1] <= h[f["a"]] + f["slope"] * (dec10 - 1 - f["a"])
    assert patterns._tline_fit(x, n - 1) is None
    assert patterns._tline_fit(x, n) is None


def channel(top0=220.0, drop=0.15, width=0.08, legs=4, leg=12):
    """Uptrend, then a falling channel: zig-zag between two parallel falling lines, ending near the bottom."""
    pts, b = [(0, top0)], 0
    n = 2 * legs * leg
    for k in range(1, 2 * legs + 1):
        b += leg
        up = top0 * (1 - drop * b / n)
        pts.append((b, up * (1 - width) if k % 2 else up))
    pre = uptrend(260, 100, top0)[:-1] + path(pts)
    return pre


def test_falling_channel_found_with_parallel_lines():
    pre = channel()
    g = patterns.g_chan(ctx(frame(pre)), len(pre))
    assert g, "no channel"
    su, sl = g["line"]["slope"], g["lower"]["slope"]
    assert su < 0 and su == sl, g
    assert g["touches"] >= 2 and g["touches_low"] >= 2, g
    assert abs(g["start"] - 259) <= 2, g
    assert g["target"] > g["level"] > g["stop"], g


def test_falling_channel_breakout_fires_on_breakout_day():
    pre = channel()
    g = patterns.g_chan(ctx(frame(pre)), len(pre))
    lvl = patterns.lv(g["line"], len(pre))
    bo = len(pre)
    closes = pre + [lvl * 1.03, lvl * 1.04, lvl * 1.05]
    x = ctx(frame(closes, big=[bo]))
    sigs = [s for s in patterns.breakout_signals(x, "p_chan") if s.i >= 260]
    assert sigs and sigs[0].i == bo, [s.i for s in sigs]
    assert "lower" in sigs[0].info and "touched" in sigs[0].info["note"], sigs[0].info


def test_falling_channel_not_found_in_wedge_or_flat_range():
    # wedge: highs fall fast, lows almost flat, lines converge
    w = uptrend(260, 100, 220)[:-1] + path([(0, 220), (12, 180), (24, 205), (36, 178), (48, 192), (60, 176),
                                            (72, 184), (84, 175)])
    g = patterns.g_chan(ctx(frame(w)), len(w))
    assert g is None or abs(g["lower"]["slope"]) > 0.5 * abs(g["line"]["slope"]), g
    # flat range: no fall at all
    r = uptrend(260, 100, 220)[:-1] + path([(0, 220), (12, 195), (24, 220), (36, 195), (48, 220), (60, 195),
                                            (72, 219), (84, 196)])
    assert patterns.g_chan(ctx(frame(r)), len(r)) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
