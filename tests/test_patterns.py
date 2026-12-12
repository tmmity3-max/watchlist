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
    rng = np.random.default_rng(7)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.018, 900)))
    x = ctx(frame(c))
    for i in range(60, x.n + 1):
        g = patterns.g_tline(x, i)
        f = patterns._tline_fit(x, i)
        assert (g is None) == (f is None), i
        if g:
            assert g["start"] == f["a"] and abs(g["line"]["slope"] - f["slope"]) < 1e-12, i


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
