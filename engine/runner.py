"""Runs the scanner and the backtests over a list of symbols, on daily and / or weekly bars."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import features, patterns, setups
from .backtest import plan, run_signals, stats, isnum
from .data import BENCH, read_list, UNIVERSES

ETFS = set(read_list(UNIVERSES / "etfs.txt"))


def catalog() -> list[dict]:
    rows = [{"id": k, "name": v[0], "kind": "setup", "weekly_only": k in setups.WEEKLY_ONLY}
            for k, v in setups.SETUPS.items()]
    rows += [{"id": k, "name": v[0], "kind": "pattern", "weekly_only": False} for k, v in patterns.PATTERNS.items()]
    return rows


def _signals(x, sid: str, trail: bool = False):
    if sid in setups.SETUPS:
        return setups.SETUPS[sid][1](x)
    return patterns.breakout_signals(x, sid, trail=trail)


def _name(sid: str) -> str:
    base = sid.replace("_trail", "")
    n = setups.SETUPS.get(base, patterns.PATTERNS.get(base, (base,)))[0]
    return n + (" (20 EMA trail)" if sid.endswith("_trail") else (" (target)" if base in patterns.PATTERNS else ""))


def contexts(data, syms, tf, params):
    bench = data.get(BENCH)
    out = {}
    for s in syms:
        d = data.get(s)
        if d is None or len(d) < 120:
            continue
        x = features.build(s, d, bench, tf, params, is_etf=s in ETFS)
        if x is not None:
            out[s] = x
    return out


def _tf_list(sid, tfs):
    if sid in setups.WEEKLY_ONLY:
        return ["weekly"]
    return tfs


def qty_for(entry, stop, capital, risk_pct, max_pos_pct):
    r = entry - stop
    if not (r > 0):
        return 0
    q = math.floor(capital * risk_pct / 100 / r)
    return max(0, min(q, math.floor(capital * max_pos_pct / 100 / entry)))


# ---------------------------------------------------------------- scanner
def scan(data, syms, setup_ids, tfs, params, log=print) -> pd.DataFrame:
    rows = []
    cap, risk, mpos = params.get("capital", 500000), params.get("risk_pct", 1.0), params.get("max_pos_pct", 20.0)
    for tf in ("daily", "weekly"):
        ids = [s for s in setup_ids if tf in _tf_list(s, tfs)]
        if not ids:
            continue
        ctxs = contexts(data, syms, tf, params)
        log(f"Scanning {len(ctxs)} symbols on {tf} bars ...")
        for sym, x in ctxs.items():
            n = x.n
            x.params = dict(params, **{"from": n - (25 if tf == "daily" else 8)})
            A = x.A
            for sid in ids:
                if x.is_etf and sid in setups.NOT_FOR_ETF:
                    continue
                found = False
                try:
                    sigs = _signals(x, sid)
                except Exception as e:  # noqa: BLE001
                    log(f"  {sym} {sid}: {e}")
                    continue
                for s in sigs:
                    st = None
                    if s.mode in ("open", "close") and s.i == n - 1:
                        st, entry = "BUY NEXT OPEN", A["close"][n - 1]
                    elif s.mode == "stop" and s.i + s.valid >= n:
                        if s.i < n - 1 and (A["high"][s.i + 1:n] > s.level).any():
                            continue
                        st, entry = "BUY ABOVE", s.level
                    if not st:
                        continue
                    p = plan(s, entry, A["atr"][s.i])
                    if p is None:
                        continue
                    stop, r, tgt = p
                    if not isnum(tgt):
                        tgt = None
                    rows.append(_row(sym, tf, sid, st, x.df.index[s.i], entry, stop, tgt, cap, risk, mpos, A, n, s.info))
                    found = True
                if found:
                    continue
                w = None
                if sid in setups.WATCH_FNS:
                    w = setups.WATCH_FNS[sid](x)
                elif sid in patterns.PATTERNS:
                    w = patterns.watch(x, sid)
                if w and (A["market_ok"][n - 1] > 0.5) and (A["turnover_ok"][n - 1] > 0.5):
                    entry, stop = w["level"], w["stop"]
                    if not (stop < entry):
                        continue
                    tgt = w.get("target") or entry + 2 * (entry - stop)
                    tgt = max(tgt, entry + 2 * (entry - stop))
                    rows.append(_row(sym, tf, sid, "WATCH", x.df.index[n - 1], entry, stop, tgt, cap, risk, mpos, A, n,
                                     {"note": w.get("note", ""), "line": w.get("line"), "lower": w.get("lower"),
                                      "start": w.get("start")}))
    df = pd.DataFrame(rows)
    if len(df):
        order = {"BUY NEXT OPEN": 0, "BUY ABOVE": 1, "WATCH": 2}
        df["_o"] = df["status"].map(order)
        df = df.sort_values(["_o", "timeframe", "setup", "symbol"]).drop(columns="_o").reset_index(drop=True)
    return df


def _row(sym, tf, sid, st, d, entry, stop, tgt, cap, risk, mpos, A, n, info):
    q = qty_for(entry, stop, cap, risk, mpos)
    r = entry - stop
    return {
        "symbol": sym, "timeframe": tf, "setup": sid, "setup_name": _name(sid), "status": st,
        "signal_date": str(pd.Timestamp(d).date()), "close": round(float(A["close"][n - 1]), 2),
        "entry": round(float(entry), 2), "stop": round(float(stop), 2),
        "target": round(float(tgt), 2) if tgt is not None else None,
        "risk_per_share": round(float(r), 2), "risk_pct": round(100 * r / entry, 1),
        "reward_R": round((tgt - entry) / r, 1) if tgt is not None and r > 0 else None,
        "qty": q, "position_value": round(q * entry), "note": (info or {}).get("note", ""),
        "_info": {k: v for k, v in (info or {}).items() if k in ("line", "lower", "start", "level", "box_top", "box_bottom",
                                                                  "base_high", "second_bottom")},
    }


# ---------------------------------------------------------------- backtest
def backtest(data, syms, setup_ids, tfs, params, pattern_exits=("target", "trail"), log=print):
    trades = []
    for tf in ("daily", "weekly"):
        ids = [s for s in setup_ids if tf in _tf_list(s, tfs)]
        if not ids:
            continue
        ctxs = contexts(data, syms, tf, params)
        log(f"Backtesting {len(ids)} setups on {len(ctxs)} symbols, {tf} bars ...")
        for sym, x in ctxs.items():
            for sid in ids:
                if x.is_etf and sid in setups.NOT_FOR_ETF:
                    continue
                variants = [(sid, False)]
                if sid in patterns.PATTERNS:
                    variants = [(sid, False)] * ("target" in pattern_exits) + [(sid, True)] * ("trail" in pattern_exits)
                for base, trail in variants:
                    try:
                        sigs = _signals(x, base, trail=trail)
                        for t in run_signals(x.df, x.A, sigs):
                            t.update(symbol=sym, timeframe=tf)
                            trades.append(t)
                    except Exception as e:  # noqa: BLE001
                        log(f"  {sym} {base}: {e}")
    T = pd.DataFrame(trades)
    if not len(T):
        return T, pd.DataFrame()
    T["setup_name"] = T["setup"].map(_name)
    table = []
    for (sid, tf), g in T.groupby(["setup", "timeframe"]):
        row = {"setup": sid, "setup_name": _name(sid), "timeframe": tf, **stats(g)}
        row["symbols_traded"] = int(g["symbol"].nunique())
        table.append(row)
    S = pd.DataFrame(table)
    order = {k: i for i, k in enumerate(list(setups.SETUPS) + [p + v for p in patterns.PATTERNS for v in ("", "_trail")])}
    S["_o"] = S["setup"].map(order).fillna(999)
    S = S.sort_values(["_o", "timeframe"]).drop(columns="_o").reset_index(drop=True)
    return T, S


# ---------------------------------------------------------------- chart payload
def chart(data, sym, tf, params, setup_id=None, trades=None, level_row=None):
    d = data.get(sym)
    if d is None:
        return None
    x = features.build(sym, d, data.get(BENCH), tf, params, is_etf=sym in ETFS)
    if x is None:
        return None
    df = x.df
    nan2none = lambda a: [None if (v != v) else round(float(v), 2) for v in a]  # noqa: E731
    lines = []
    want = {"s01": ["sma44"], "s02": ["sma44", "sma200"], "s03": ["sma44"], "s07": ["sma10", "sma20"],
            "s08": ["sma50"], "s09": ["sma30"], "s10": ["ema10", "ema20"], "s11": ["ema10", "ema20"],
            "s12": ["sma150"], "s13": ["ema10", "ema100"], "s14": ["st", "ema200"]}
    cols = want.get((setup_id or "").replace("_trail", ""), ["sma44", "ema200"] if not setup_id else ["ema20", "ema200"])
    palette = {"sma44": "#2563EB", "sma200": "#7C3AED", "sma10": "#F59E0B", "sma20": "#16A34A", "sma50": "#DC2626",
               "sma30": "#2563EB", "ema10": "#F59E0B", "ema20": "#16A34A", "sma150": "#7C3AED", "ema100": "#7C3AED",
               "st": "#0EA5E9", "ema200": "#9CA3AF"}
    label = {"st": "Supertrend"}
    for ccol in cols:
        nm = label.get(ccol, ccol.upper().replace("SMA", "SMA ").replace("EMA", "EMA "))
        lines.append({"label": nm, "color": palette.get(ccol, "#888"), "data": nan2none(df[ccol].to_numpy()), "width": 1.6})
    marks, segs, levels = [], [], []
    if trades is not None and len(trades):
        idx = {pd.Timestamp(t): i for i, t in enumerate(df.index)}
        for _, t in trades.iterrows():
            ei = idx.get(pd.Timestamp(t["entry_date"]))
            if ei is not None:
                marks.append({"i": ei, "price": float(t["entry"]), "kind": "buy", "text": f"{t['R']:+.1f}R"})
            if t.get("exit_date") is not None and not pd.isna(t.get("exit_date")):
                xi = idx.get(pd.Timestamp(t["exit_date"]))
                if xi is not None:
                    marks.append({"i": xi, "price": float(t["exit"]), "kind": "sell", "text": str(t["reason"])})
    if level_row:
        n = len(df)
        levels = [{"price": level_row["entry"], "color": "#2563EB", "label": "Entry"},
                  {"price": level_row["stop"], "color": "#DC2626", "label": "Stop"}]
        if isnum(level_row.get("target")):
            levels.append({"price": level_row["target"], "color": "#16A34A", "label": "Target"})
        info = level_row.get("_info") or {}
        if info.get("start") is not None:
            i0, i1 = int(info["start"]), n + 2
            for key, color in (("line", "#F59E0B"), ("lower", "#A855F7")):
                g = info.get(key)
                if g:
                    segs.append({"i0": i0, "p0": g["p0"] + g["slope"] * (i0 - g["a0"]), "i1": i1,
                                 "p1": g["p0"] + g["slope"] * (i1 - g["a0"]), "color": color})
    return {
        "symbol": sym, "interval": "1wk" if tf == "weekly" else "1d",
        "d": [str(t.date()) for t in df.index],
        "o": nan2none(df["open"]), "h": nan2none(df["high"]), "l": nan2none(df["low"]), "c": nan2none(df["close"]),
        "v": [float(v) for v in df["volume"]], "ov": {}, "bases": [],
        "vx": {"ma": nan2none(df["vma20"]), "hv": [], "rv": []},
        "extra": {"lines": lines, "levels": levels, "marks": marks, "segs": segs},
    }
