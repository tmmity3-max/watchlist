"""Indicators on numpy arrays / pandas Series. Every value at bar i uses bars 0..i only."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(dn != 0, 100.0)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def macd(close: pd.Series, f: int = 12, s: int = 26, sig: int = 9):
    m = ema(close, f) - ema(close, s)
    return m, ema(m, sig)


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0):
    """Returns (line, direction) where direction is +1 (green, up) or -1 (red, down)."""
    a = atr(df, n).to_numpy()
    h, l, c = df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy()
    hl2 = (h + l) / 2
    ub, lb = hl2 + mult * a, hl2 - mult * a
    fu, fl = ub.copy(), lb.copy()
    line = np.full(len(c), np.nan)
    d = np.zeros(len(c), dtype=int)
    for i in range(len(c)):
        if np.isnan(a[i]):
            continue
        if i == 0 or np.isnan(fu[i - 1]):
            fu[i], fl[i], d[i] = ub[i], lb[i], 1
            line[i] = fl[i]
            continue
        fu[i] = ub[i] if (ub[i] < fu[i - 1] or c[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (lb[i] > fl[i - 1] or c[i - 1] < fl[i - 1]) else fl[i - 1]
        if d[i - 1] == 1:
            d[i] = -1 if c[i] < fl[i] else 1
        else:
            d[i] = 1 if c[i] > fu[i] else -1
        line[i] = fl[i] if d[i] == 1 else fu[i]
    return pd.Series(line, index=df.index), pd.Series(d, index=df.index)


def pivots(high: np.ndarray, low: np.ndarray, k: int):
    """Swing highs / lows: highest high (lowest low) of the k bars on each side.
    A pivot at bar p is only known at bar p + k (confirmation), callers must respect that."""
    n = len(high)
    ph, pl = np.zeros(n, bool), np.zeros(n, bool)
    for p in range(k, n - k):
        wh = high[p - k:p + k + 1]
        wl = low[p - k:p + k + 1]
        if high[p] == wh.max() and (wh[:k] < high[p]).all():
            ph[p] = True
        if low[p] == wl.min() and (wl[:k] > low[p]).all():
            pl[p] = True
    return np.flatnonzero(ph), np.flatnonzero(pl)


def resample_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """Daily OHLCV -> weekly bars (week ending Friday), labelled with the week's last trading date."""
    if df.empty:
        return df
    g = df.groupby(pd.Grouper(freq="W-FRI"))
    w = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
        "close": g["close"].last(), "volume": g["volume"].sum(),
        "last_day": g["close"].apply(lambda s: s.index.max() if len(s) else pd.NaT),
        "days": g["close"].count(),
    }).dropna(subset=["close"])
    w = w[w["days"] > 0]
    w.index = pd.DatetimeIndex(w.pop("last_day"))
    w.index.name = "date"
    return w
