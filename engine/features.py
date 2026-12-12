"""Builds every indicator column the setups need, for the daily or the weekly timeframe."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import indicators as ind

RIBBON = (10, 20, 30, 40, 50, 60, 70, 80, 90, 100)


@dataclass
class Ctx:
    sym: str
    tf: str                     # daily | weekly
    df: pd.DataFrame            # bars with indicator columns
    A: dict                     # column -> numpy array
    P: dict                     # period lengths for this timeframe
    is_etf: bool = False
    piv3: tuple = ()            # (swing-high indexes, swing-low indexes) with 3 bars each side
    piv5: tuple = ()
    params: dict = field(default_factory=dict)

    @property
    def n(self):
        return len(self.df)


def periods(tf: str) -> dict:
    if tf == "weekly":
        return dict(Y=52, M=4, W=1, tt=(10, 30, 40), m6=26, mo3=13)
    return dict(Y=252, M=21, W=5, tt=(50, 150, 200), m6=126, mo3=63)


def _higher_rsi(close: pd.Series, rule: str, n: int = 14) -> pd.Series:
    """RSI of the last *completed* higher-timeframe bar, put on every lower-timeframe bar (no look-ahead)."""
    hc = close.resample(rule).last().dropna()
    r = ind.rsi(hc, n).shift(1)
    return r.reindex(close.index, method="ffill")


def build(sym: str, daily: pd.DataFrame, bench_daily: pd.DataFrame | None, tf: str, params: dict,
          is_etf: bool = False) -> Ctx | None:
    df = ind.resample_weekly(daily) if tf == "weekly" else daily.copy()
    if len(df) < 60:
        return None
    P = periods(tf)
    c, h, l, v = df["close"], df["high"], df["low"], df["volume"]
    for k in (10, 20, 30, 44, 50, 150, 200):
        df[f"sma{k}"] = ind.sma(c, k)
    for k in sorted(set(RIBBON) | {200}):
        df[f"ema{k}"] = ind.ema(c, k)
    df["rsi"] = ind.rsi(c, 14)
    df["atr"] = ind.atr(df, 14)
    df["vma20"] = ind.sma(v, 20)
    df["vma50"] = ind.sma(v, 50)
    df["macd"], _ = ind.macd(c)
    df["st"], df["st_dir"] = ind.supertrend(df, 10, 3.0)
    t1, t2, t3 = P["tt"]
    df["tt1"], df["tt2"], df["tt3"] = ind.sma(c, t1), ind.sma(c, t2), ind.sma(c, t3)
    df["hi52"] = h.rolling(P["Y"], min_periods=min(P["Y"], 60)).max()
    df["lo52"] = l.rolling(P["Y"], min_periods=min(P["Y"], 60)).min()
    df["chi52"] = c.rolling(P["Y"], min_periods=min(P["Y"], 60)).max()

    # turnover in rupees per day, 20-day (or 4-week) average
    if tf == "weekly":
        per_day = (c * v) / df["days"].clip(lower=1)
        df["turnover"] = per_day.rolling(4, min_periods=2).mean()
    else:
        df["turnover"] = (c * v).rolling(20, min_periods=10).mean()
    min_to = params.get("min_turnover_etf_cr" if is_etf else "min_turnover_cr", 1 if is_etf else 10) * 1e7
    df["turnover_ok"] = df["turnover"] >= min_to

    # market filter: NIFTYBEES close above its 50-day SMA on that day (or the week's last day)
    if bench_daily is not None and len(bench_daily) > 50:
        b = bench_daily["close"]
        mk = (b > ind.sma(b, 50))
        df["market_ok"] = mk.reindex(df.index, method="ffill").fillna(False).astype(bool)
        bret = b.pct_change(P["m6"] * (5 if tf == "weekly" else 1))
        df["bench_ret6"] = bret.reindex(df.index, method="ffill")
        bw = ind.resample_weekly(bench_daily)
        bs30 = ind.sma(bw["close"], 30)
        stage2 = (bw["close"] > bs30) & (bs30 > bs30.shift(1))
        df["bench_stage2"] = stage2.reindex(df.index, method="ffill").fillna(False).astype(bool)
    else:
        df["market_ok"] = True
        df["bench_ret6"] = 0.0
        df["bench_stage2"] = True
    if params.get("ignore_market"):
        df["market_ok"] = True
        df["bench_stage2"] = True
    df["ret6"] = c.pct_change(P["m6"])

    # Minervini trend template
    df["trend_tt"] = ((c > df["tt1"]) & (df["tt1"] > df["tt2"]) & (df["tt2"] > df["tt3"])
                      & (df["tt3"] > df["tt3"].shift(P["M"])) & (c >= 1.3 * df["lo52"])
                      & (c >= 0.75 * df["hi52"]) & (df["ret6"] > df["bench_ret6"]))

    # higher-timeframe RSI for the RSI Highway and the weekly trap levels
    if tf == "daily":
        df["rsi_w"] = _higher_rsi(c, "W-FRI")
        df["rsi_m"] = _higher_rsi(c, "ME")
        grp = pd.Grouper(freq="W-FRI")
    else:
        df["rsi_w"] = df["rsi"]
        df["rsi_m"] = _higher_rsi(c, "ME")
        grp = pd.Grouper(freq="ME")
    ph = h.groupby(grp).max().shift(1)
    plo = l.groupby(grp).min().shift(1)
    key = df.index.to_period("W-FRI" if tf == "daily" else "M")
    ph.index = ph.index.to_period("W-FRI" if tf == "daily" else "M")
    plo.index = plo.index.to_period("W-FRI" if tf == "daily" else "M")
    df["prev_hi"] = ph.reindex(key).to_numpy()
    df["prev_lo"] = plo.reindex(key).to_numpy()
    df["period_low"] = l.groupby(key).cummin().to_numpy()

    A = {col: df[col].to_numpy(dtype=float) for col in df.columns if df[col].dtype != object}
    A["key_period"] = key.asi8 if hasattr(key, "asi8") else np.asarray(key.astype("int64"))
    hh, ll = A["high"], A["low"]
    return Ctx(sym=sym, tf=tf, df=df, A=A, P=P, is_etf=is_etf,
               piv3=ind.pivots(hh, ll, 3), piv5=ind.pivots(hh, ll, 5), params=params)
