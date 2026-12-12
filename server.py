"""Swing dashboard: a small web server on your own computer. Run start_dashboard.bat (or
`python server.py`) and open http://127.0.0.1:8765 in your browser. Nothing is sent anywhere except
the price downloads (Upstox's public candle API, or Yahoo if you pick it)."""
from __future__ import annotations

import datetime as dt
import io
import json
import math
import threading
import traceback
import uuid
import webbrowser
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from engine import data as D
from engine import etf as E
from engine import runner as R

ROOT = Path(__file__).resolve().parent
SCANS = ROOT / "scans"
app = FastAPI(title="Swing dashboard")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

LOCK = threading.Lock()
STATE: dict = {"data": {}, "key": None, "scan": None, "trades": None, "stats": None, "etf": {}}
JOBS: dict[str, dict] = {}

DEFAULTS = {"universe": "nifty50+etf", "custom": "", "source": "upstox", "csv_dir": "", "years": 5,
            "capital": 500000, "risk_pct": 1.0, "max_pos_pct": 20.0, "ignore_market": False,
            "min_turnover_cr": 10.0, "min_turnover_etf_cr": 1.0, "timeframes": "both"}


def clean(o):
    """Makes numpy / pandas values JSON-safe (NaN becomes null)."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return None if not math.isfinite(float(o)) else round(float(o), 4)
    if isinstance(o, (pd.Timestamp, dt.date)):
        return str(o.date()) if isinstance(o, pd.Timestamp) else str(o)
    if o is pd.NaT:
        return None
    return o


def records(df: pd.DataFrame | None, drop=()) -> list[dict]:
    if df is None or not len(df):
        return []
    return clean(df.drop(columns=[c for c in drop if c in df.columns]).to_dict("records"))


def opts(body: dict) -> dict:
    o = dict(DEFAULTS)
    o.update({k: v for k, v in (body or {}).items() if v is not None})
    return o


def tfs(o) -> list[str]:
    t = o.get("timeframes", "both")
    return ["daily", "weekly"] if t == "both" else [t]


def params(o) -> dict:
    return {"capital": float(o["capital"]), "risk_pct": float(o["risk_pct"]), "max_pos_pct": float(o["max_pos_pct"]),
            "ignore_market": bool(o["ignore_market"]), "min_turnover_cr": float(o["min_turnover_cr"]),
            "min_turnover_etf_cr": float(o["min_turnover_etf_cr"])}


def get_data(o, log, symbols=None):
    syms = symbols or D.universe(o["universe"], o.get("custom", ""), log=log)
    if not syms:
        raise ValueError("The symbol list is empty.")
    key = (o["source"], o.get("csv_dir", ""), float(o["years"]))
    with LOCK:
        have = STATE["data"] if STATE["key"] == key else {}
    need = [s for s in syms + [D.BENCH] if s not in have]
    if need or o.get("refresh"):
        log(f"Loading prices for {len(need) if need else len(syms)} symbols from {o['source']} ...")
        got, problems = D.load(need or syms, source=o["source"], years=float(o["years"]), csv_dir=o.get("csv_dir", ""),
                               log=log, refresh=True)
        for p in problems[:40]:
            log("  " + p)
        if len(problems) > 40:
            log(f"  ... and {len(problems) - 40} more problems")
        have = dict(have, **got)
        with LOCK:
            STATE["data"], STATE["key"] = have, key
    if D.BENCH not in have:
        log("NIFTYBEES (the market filter) could not be loaded, so the market rule is switched off.")
        o["ignore_market"] = True
    return have, [s for s in syms if s in have]


def start_job(fn, body) -> str:
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "log": [], "done": False, "error": None, "result": None, "started": dt.datetime.now().isoformat()}
    JOBS[jid] = job

    def log(msg):
        job["log"].append(str(msg))

    def work():
        try:
            job["result"] = fn(opts(body), log)
        except Exception as e:  # noqa: BLE001
            job["error"] = str(e)
            log("Error: " + str(e))
            log(traceback.format_exc())
        finally:
            job["done"] = True

    threading.Thread(target=work, daemon=True).start()
    return jid


# ---------------------------------------------------------------- jobs
def do_scan(o, log):
    data, syms = get_data(o, log)
    ids = o.get("setups") or [c["id"] for c in R.catalog()]
    df = R.scan(data, syms, ids, tfs(o), params(o), log=log)
    with LOCK:
        STATE["scan"] = df
    if len(df):
        SCANS.mkdir(exist_ok=True)
        f = SCANS / f"scan_{dt.date.today():%Y-%m-%d}.csv"
        df.drop(columns=["_info"], errors="ignore").to_csv(f, index=False)
        log(f"Saved {len(df)} rows to {f}")
    else:
        log("No signals today.")
    last = max((d.index[-1] for d in data.values() if len(d)), default=None)
    return {"rows": records(df, drop=("_info",)), "symbols": len(syms), "last_bar": clean(last),
            "market_ok": market_ok(data)}


def market_ok(data):
    b = data.get(D.BENCH)
    if b is None or len(b) < 60:
        return None
    sma = b["close"].rolling(50).mean().iloc[-1]
    return {"close": round(float(b["close"].iloc[-1]), 2), "sma50": round(float(sma), 2),
            "ok": bool(b["close"].iloc[-1] > sma)}


def do_backtest(o, log):
    data, syms = get_data(o, log)
    ids = o.get("setups") or [c["id"] for c in R.catalog()]
    exits = o.get("pattern_exits") or ["target", "trail"]
    T, S = R.backtest(data, syms, ids, tfs(o), params(o), pattern_exits=tuple(exits), log=log)
    with LOCK:
        STATE["trades"], STATE["stats"] = T, S
    log(f"Done: {len(T)} trades.")
    keep = ["symbol", "timeframe", "setup", "setup_name", "signal_date", "entry_date", "entry", "stop", "target",
            "exit_date", "exit", "R", "bars", "status", "reason"]
    return {"stats": records(S), "trades": records(T[[c for c in keep if c in T.columns]] if len(T) else T)}


def do_etf(o, log):
    etfs = D.read_list(D.UNIVERSES / "etfs.txt")
    data, syms = get_data(o, log, symbols=etfs)
    name = o.get("strategy", "etf_shop")
    log(f"Running {E.STRATEGIES.get(name, name)} on {len(syms)} ETFs ...")
    eq, trades, summ = E.run(name, data, syms, float(o["capital"]))
    eq = eq.dropna()
    step = max(1, len(eq) // 600)
    with LOCK:
        STATE["etf"][name] = pd.DataFrame(trades)
    return {"name": E.STRATEGIES.get(name, name), "summary": clean(summ),
            "equity": {"d": [str(t.date()) for t in eq.index[::step]], "v": [round(float(v)) for v in eq.values[::step]]},
            "trades": clean(trades[-300:])}


# ---------------------------------------------------------------- routes
@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/meta")
def meta():
    return {"catalog": R.catalog(), "defaults": DEFAULTS, "etf_strategies": E.STRATEGIES,
            "universes": ["nifty50+etf", "nifty50", "nifty500", "etf", "custom"]}


@app.post("/api/scan")
def api_scan(body: dict):
    return {"job": start_job(do_scan, body)}


@app.post("/api/backtest")
def api_backtest(body: dict):
    return {"job": start_job(do_backtest, body)}


@app.post("/api/etf")
def api_etf(body: dict):
    return {"job": start_job(do_etf, body)}


@app.get("/api/job/{jid}")
def job(jid: str, since: int = 0):
    j = JOBS.get(jid)
    if not j:
        raise HTTPException(404, "No such job")
    out = {"done": j["done"], "error": j["error"], "log": j["log"][since:], "next": len(j["log"])}
    if j["done"]:
        out["result"] = j["result"]
    return JSONResponse(clean(out))


@app.get("/api/chart")
def chart(symbol: str, tf: str = "daily", setup: str = "", row: int = -1, trades: int = 0,
          source: str = "", csv_dir: str = "", years: float = 0):
    symbol = symbol.upper().strip()
    with LOCK:
        data = STATE["data"]
        scan_df, T = STATE["scan"], STATE["trades"]
    if symbol not in data:
        o = opts({"source": source or DEFAULTS["source"], "csv_dir": csv_dir, "years": years or DEFAULTS["years"]})
        data, _ = get_data(o, lambda m: None, symbols=[symbol])
    if symbol not in data:
        raise HTTPException(404, f"No prices for {symbol}")
    level = None
    if row >= 0 and scan_df is not None and row < len(scan_df):
        level = scan_df.iloc[row].to_dict()
        setup = setup or level["setup"]
    tsel = None
    if trades and T is not None and len(T):
        tsel = T[(T["symbol"] == symbol) & (T["timeframe"] == tf) & ((T["setup"] == setup) if setup else True)]
    payload = R.chart(data, symbol, tf, params(opts({})), setup_id=setup or None, trades=tsel, level_row=level)
    if payload is None:
        raise HTTPException(404, f"Not enough bars for {symbol}")
    return JSONResponse(clean(payload))


@app.get("/api/download/{what}")
def download(what: str, strategy: str = ""):
    with LOCK:
        df = {"scan": STATE["scan"], "trades": STATE["trades"], "stats": STATE["stats"],
              "etf": STATE["etf"].get(strategy)}.get(what)
    if df is None or not len(df):
        raise HTTPException(404, "Nothing to download yet")
    buf = io.StringIO()
    df.drop(columns=["_info", "e_idx", "x_idx"], errors="ignore").to_csv(buf, index=False)
    name = f"{what}{'_' + strategy if strategy else ''}_{dt.date.today():%Y-%m-%d}.csv"
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


if __name__ == "__main__":
    import argparse

    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}"
    print(f"Swing dashboard running at {url}  (close this window to stop it)")
    if not a.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
