"""The four ETF strategies: ETF Shop (52-week low), 28 SMA momentum, weekly momentum rotation and
relative strength rotation. Each one is a whole-portfolio backtest on daily closes (no costs) and
returns an equity curve, the trades and summary numbers."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as ind


def _panel(data: dict[str, pd.DataFrame], syms: list[str], col="close") -> pd.DataFrame:
    p = pd.DataFrame({s: data[s][col] for s in syms if s in data and len(data[s]) > 120})
    return p.sort_index().ffill()


def _summary(eq: pd.Series, trades: list[dict], capital: float, extra: dict | None = None) -> dict:
    eq = eq.dropna()
    if eq.empty:
        return {"error": "not enough data"}
    years = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    total = eq.iloc[-1] / capital - 1
    cagr = (eq.iloc[-1] / capital) ** (1 / years) - 1 if eq.iloc[-1] > 0 else -1
    dd = (eq / eq.cummax() - 1).min()
    yearly = eq.resample("YE").last()
    prev = pd.concat([pd.Series([capital], index=[eq.index[0] - pd.Timedelta(days=1)]), yearly])
    yr = (prev.pct_change().dropna() * 100).round(1)
    t = pd.DataFrame(trades)
    out = {
        "start": str(eq.index[0].date()), "end": str(eq.index[-1].date()),
        "final_value": round(float(eq.iloc[-1])), "total_return_pct": round(100 * total, 1),
        "cagr_pct": round(100 * cagr, 1), "max_drawdown_pct": round(100 * float(dd), 1),
        "yearly_return_pct": {str(k.year): float(v) for k, v in yr.items()},
        "closed_trades": int((t["status"] == "closed").sum()) if len(t) else 0,
        "open_positions": int((t["status"] == "open").sum()) if len(t) else 0,
    }
    if len(t) and (t["status"] == "closed").any():
        ct = t[t["status"] == "closed"]
        out["win_rate_pct"] = round(100 * float((ct["ret_pct"] > 0).mean()), 1)
        out["avg_trade_pct"] = round(float(ct["ret_pct"].mean()), 2)
        out["avg_days_held"] = round(float(ct["days"].mean()), 1)
        out["max_days_held"] = int(ct["days"].max())
    if extra:
        out.update(extra)
    return out


# ---------------------------------------------------------------- A. ETF Shop
def etf_shop(data, syms, capital=500000.0, parts=50, target=0.0628, avg_drop=0.0314):
    C = _panel(data, syms)
    lo52 = _panel(data, syms, "low").rolling(252, min_periods=200).min()
    unit = capital / parts
    cash, pos = capital, {}           # sym -> {"qty", "cost", "last_buy", "first_date", "buys"}
    trades, eq, worst_open, max_deployed = [], [], 0.0, 0.0
    for d in C.index:
        px = C.loc[d]
        # sells first: any holding at the target on its average price
        for s in list(pos):
            p = pos[s]
            if px[s] >= p["cost"] / p["qty"] * (1 + target):
                cash += p["qty"] * px[s]
                trades.append({"symbol": s, "entry_date": p["first_date"], "exit_date": d, "buys": p["buys"],
                               "ret_pct": round(100 * (p["qty"] * px[s] / p["cost"] - 1), 2),
                               "days": (d - p["first_date"]).days, "status": "closed"})
                del pos[s]
        dist = (px / lo52.loc[d] - 1).dropna()
        if len(dist) >= 10 and cash >= unit * 0.999:
            top = dist.sort_values().index[:10]
            pick = next((s for s in top if s not in pos), None)
            if pick is None:
                fall = {s: px[s] / pos[s]["last_buy"] - 1 for s in top if s in pos}
                cand = min(fall, key=fall.get) if fall else None
                if cand and fall[cand] <= -avg_drop:
                    pick = cand
            if pick is not None and px[pick] > 0:
                q = unit / px[pick]
                p = pos.setdefault(pick, {"qty": 0.0, "cost": 0.0, "last_buy": px[pick], "first_date": d, "buys": 0})
                p["qty"] += q; p["cost"] += unit; p["last_buy"] = px[pick]; p["buys"] += 1
                cash -= unit
        hold = sum(p["qty"] * px[s] for s, p in pos.items())
        cost = sum(p["cost"] for p in pos.values())
        max_deployed = max(max_deployed, cost)
        for s, p in pos.items():
            worst_open = min(worst_open, p["qty"] * px[s] / p["cost"] - 1)
        eq.append(cash + hold)
    for s, p in pos.items():
        trades.append({"symbol": s, "entry_date": p["first_date"], "exit_date": None, "buys": p["buys"],
                       "ret_pct": round(100 * (p["qty"] * C[s].iloc[-1] / p["cost"] - 1), 2),
                       "days": (C.index[-1] - p["first_date"]).days, "status": "open"})
    eq = pd.Series(eq, index=C.index)
    return eq, trades, _summary(eq, trades, capital, {"worst_open_loss_pct": round(100 * worst_open, 1),
                                                      "max_capital_used_pct": round(100 * max_deployed / capital, 1)})


# ---------------------------------------------------------------- B. 28 SMA momentum
def sma28(data, syms, capital=500000.0, min_profit=0.0314):
    C = _panel(data, syms)
    S = C.rolling(28, min_periods=28).mean()
    first = capital / max(1, len(C.columns)) / 3      # room left to average down
    cash, pos, trades, eq, worst_open = capital, {}, [], [], 0.0
    above = C > S
    for k, d in enumerate(C.index):
        if k < 30:
            eq.append(cash); continue
        px = C.loc[d]
        for s in C.columns:
            if np.isnan(px[s]) or np.isnan(S[s].iloc[k]):
                continue
            two_up = above[s].iloc[k] and above[s].iloc[k - 1] and not above[s].iloc[k - 2]
            two_dn = (not above[s].iloc[k]) and (not above[s].iloc[k - 1])
            p = pos.get(s)
            if p:
                avg = p["cost"] / p["qty"]
                profit = px[s] / avg - 1
                fast = k >= 21 and C[s].iloc[k - 21] > 0 and C[s].iloc[k] / C[s].iloc[k - 21] >= 1.18
                red = px[s] < C[s].iloc[k - 1]
                if (two_dn and profit >= min_profit) or (p.get("fast") and red and profit > 0):
                    cash += p["qty"] * px[s]
                    trades.append({"symbol": s, "entry_date": p["first_date"], "exit_date": d, "buys": p["buys"],
                                   "ret_pct": round(100 * profit, 2), "days": (d - p["first_date"]).days, "status": "closed"})
                    del pos[s]
                    continue
                if fast:
                    p["fast"] = True
                fall = px[s] / p["last_buy"] - 1
                if two_up and fall <= -0.05:
                    amt = min(cash, (abs(fall) * 100 / 2) * (first / 10))
                    if amt > 0:
                        p["qty"] += amt / px[s]; p["cost"] += amt; p["last_buy"] = px[s]; p["buys"] += 1; cash -= amt
            elif two_up and cash >= first:
                pos[s] = {"qty": first / px[s], "cost": first, "last_buy": px[s], "first_date": d, "buys": 1}
                cash -= first
        for s, p in pos.items():
            worst_open = min(worst_open, p["qty"] * px[s] / p["cost"] - 1)
        eq.append(cash + sum(p["qty"] * px[s] for s, p in pos.items()))
    for s, p in pos.items():
        trades.append({"symbol": s, "entry_date": p["first_date"], "exit_date": None, "buys": p["buys"],
                       "ret_pct": round(100 * (p["qty"] * C[s].iloc[-1] / p["cost"] - 1), 2),
                       "days": (C.index[-1] - p["first_date"]).days, "status": "open"})
    eq = pd.Series(eq, index=C.index)
    return eq, trades, _summary(eq, trades, capital, {"worst_open_loss_pct": round(100 * worst_open, 1)})


# ---------------------------------------------------------------- C. weekly momentum rotation
def momentum_rotation(data, syms, capital=500000.0, top_n=1, lookback=60):
    C = _panel(data, syms)
    E = C.ewm(span=20, adjust=False, min_periods=20).mean()
    R = C.pct_change(lookback)
    rebal = set(C.index.to_series().groupby(C.index.to_period("W-FRI")).max().values)
    cash, hold, entry, trades, eq = capital, {}, {}, [], []
    for d in C.index:
        px = C.loc[d]
        value = cash + sum(q * px[s] for s, q in hold.items())
        if d in rebal:
            r = R.loc[d]
            elig = r[(r > 0) & (px > E.loc[d])].dropna().sort_values(ascending=False)
            want = list(elig.index[:top_n])
            for s in list(entry):
                if s not in want:
                    trades.append({"symbol": s, "entry_date": entry[s][0], "exit_date": d,
                                   "ret_pct": round(100 * (px[s] / entry[s][1] - 1), 2),
                                   "days": (d - entry[s][0]).days, "status": "closed"})
                    del entry[s]
            hold, cash = {}, value
            if want:
                w = value / len(want)
                for s in want:
                    hold[s] = w / px[s]
                    entry.setdefault(s, (d, px[s]))
                cash = 0.0
        eq.append(cash + sum(q * px[s] for s, q in hold.items()))
    for s, (d0, p0) in entry.items():
        trades.append({"symbol": s, "entry_date": d0, "exit_date": None, "ret_pct": round(100 * (C[s].iloc[-1] / p0 - 1), 2),
                       "days": (C.index[-1] - d0).days, "status": "open"})
    eq = pd.Series(eq, index=C.index)
    return eq, trades, _summary(eq, trades, capital)


# ---------------------------------------------------------------- D. relative strength rotation
def rs_rotation(data, syms, bench="NIFTYBEES", capital=500000.0, atr_mult=3.0):
    C = _panel(data, [s for s in syms if s != bench] + [bench])
    if bench not in C:
        return pd.Series(dtype=float), [], {"error": f"{bench} is needed as the benchmark"}
    O = _panel(data, list(C.columns), "open")
    rs = C.div(C[bench], axis=0).drop(columns=[bench])
    score = 0
    for n in (20, 50, 100):
        mom = rs / rs.shift(n) - 1
        score = score + mom.rolling(252, min_periods=120).rank(pct=True)
    score = score / 3 * 100
    mans = (rs / rs.rolling(250, min_periods=120).mean() - 1) * 100
    atrs = {s: ind.atr(data[s], 14).reindex(C.index).ffill() for s in rs.columns}
    cash, held, trades, eq, pending = capital, None, [], [], None
    for k, d in enumerate(C.index):
        if pending and held is None:                     # buy at today's open
            s = pending
            px = O[s].iloc[k] if not np.isnan(O[s].iloc[k]) else C[s].iloc[k]
            held = {"s": s, "qty": cash / px, "entry": px, "date": d, "stop": px - atr_mult * atrs[s].iloc[k - 1]}
            cash = 0.0
        pending = None
        if held:
            s = held["s"]
            px = C[s].iloc[k]
            if px <= held["stop"] or score[s].iloc[k] < 50 or mans[s].iloc[k] < 0:
                cash = held["qty"] * px
                trades.append({"symbol": s, "entry_date": held["date"], "exit_date": d,
                               "ret_pct": round(100 * (px / held["entry"] - 1), 2), "days": (d - held["date"]).days,
                               "status": "closed"})
                held = None
        elif k > 0:
            sc, sp = score.iloc[k], score.iloc[k - 1]
            cross = sc[(sc > 70) & (sp <= 70) & (mans.iloc[k] > 0)].dropna()
            if len(cross):
                pending = cross.idxmax()
        eq.append(cash + (held["qty"] * C[held["s"]].iloc[k] if held else 0))
    if held:
        trades.append({"symbol": held["s"], "entry_date": held["date"], "exit_date": None,
                       "ret_pct": round(100 * (C[held["s"]].iloc[-1] / held["entry"] - 1), 2),
                       "days": (C.index[-1] - held["date"]).days, "status": "open"})
    eq = pd.Series(eq, index=C.index)
    return eq, trades, _summary(eq, trades, capital)


ROTATION_ASSETS = ["NIFTYBEES", "GOLDBEES", "SILVERBEES", "MON100"]
STRATEGIES = {
    "etf_shop": "A. ETF Shop (52-week low, averaging, no stop)",
    "sma28": "B. 28 SMA momentum (no stop)",
    "rot_assets": "C1. Weekly momentum rotation: Nifty, gold, silver, Nasdaq (hold 1)",
    "rot_all": "C2. Weekly momentum rotation: all ETFs (hold top 5)",
    "rs_rot": "D. Relative strength rotation (one ETF at a time)",
}


def run(name, data, etfs, capital=500000.0):
    if name == "etf_shop":
        return etf_shop(data, etfs, capital)
    if name == "sma28":
        return sma28(data, etfs, capital)
    if name == "rot_assets":
        return momentum_rotation(data, [s for s in ROTATION_ASSETS if s in data], capital, top_n=1)
    if name == "rot_all":
        return momentum_rotation(data, etfs, capital, top_n=5)
    if name == "rs_rot":
        return rs_rotation(data, etfs, capital=capital)
    raise KeyError(name)
