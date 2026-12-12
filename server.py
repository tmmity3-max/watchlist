"""Swing dashboard: a small web server on your own computer. Run start_dashboard.bat (or
`python server.py`) and open http://127.0.0.1:8765 in your browser. Nothing is sent anywhere except
the price downloads (Upstox's public candle API, or Yahoo if you pick it), and your own Firebase project
if you set one up (see engine/cloud.py)."""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import math
import os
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

from engine import cloud as C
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
# On Vercel each request may land on a different short-lived server, so work runs inside the request
# (no background jobs), downloads go to /tmp, and one run is capped at MAX_HOSTED symbols.
HOSTED = bool(os.environ.get("VERCEL"))
MAX_HOSTED = int(os.environ.get("SWING_MAX_SYMBOLS", "120"))
# The website page splits a bigger list into batches of this size and runs them one after another.
BATCH_HOSTED = min(MAX_HOSTED, int(os.environ.get("SWING_BATCH_SYMBOLS", "100")))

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


def clean_symbols(lst) -> list[str]:
    return [s for s in dict.fromkeys(str(x).strip().upper().replace(".NS", "") for x in (lst or [])) if s]


def get_data(o, log, symbols=None):
    # "symbols" in the request is one batch of a bigger list that the website page splits up.
    syms = symbols or clean_symbols(o.get("symbols")) or D.universe(o["universe"], o.get("custom", ""), log=log)
    if not syms:
        raise ValueError("The symbol list is empty.")
    if HOSTED:
        if o["source"] == "csv":
            raise ValueError("The website can't read a folder on your computer. Pick Upstox or Yahoo, or run the dashboard on your PC.")
        if len(syms) > MAX_HOSTED:
            raise ValueError(f"The website version takes up to {MAX_HOSTED} symbols per request (this one had {len(syms)}). "
                             "Reload the page so it can split the list into batches.")
    key = (o["source"], o.get("csv_dir", ""), float(o["years"]))
    with LOCK:
        have = STATE["data"] if STATE["key"] == key else {}
    need = [s for s in syms + [D.BENCH] if s not in have]
    if need or o.get("refresh"):
        log(f"Loading prices for {len(need) if need else len(syms)} symbols from {o['source']} ...")
        got, problems = D.load(need or syms, source=o["source"], years=float(o["years"]), csv_dir=o.get("csv_dir", ""),
                               log=log, refresh=True, force=bool(o.get("refresh")))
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


def start_job(fn, body):
    if HOSTED:                                   # run now and answer with the result
        lines = []
        try:
            res, err = fn(opts(body), lines.append), None
        except Exception as e:  # noqa: BLE001
            res, err = None, str(e)
            lines.append("Error: " + str(e))
        return {"done": True, "error": err, "log": lines, "result": res}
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
    return {"job": jid}


# ---------------------------------------------------------------- jobs
def do_scan(o, log):
    data, syms = get_data(o, log)
    ids = o.get("setups") or [c["id"] for c in R.catalog()]
    df = R.scan(data, syms, ids, tfs(o), params(o), log=log)
    with LOCK:
        STATE["scan"] = df
    if len(df) and not HOSTED:
        SCANS.mkdir(exist_ok=True)
        f = SCANS / f"scan_{dt.date.today():%Y-%m-%d}.csv"
        df.drop(columns=["_info"], errors="ignore").to_csv(f, index=False)
        log(f"Saved {len(df)} rows to {f}")
    elif not len(df):
        log("No signals today.")
    last = max((d.index[-1] for d in data.values() if len(d)), default=None)
    rows = records(df.rename(columns={"_info": "info"}) if len(df) else df)
    return {"rows": rows, "symbols": len(syms), "last_bar": clean(last),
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
    return {"stats": records(S), "trades": records(T[[c for c in keep if c in T.columns]] if len(T) else T),
            "symbols": len(syms), "market_ok": market_ok(data)}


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
            "hosted": HOSTED, "max_symbols": MAX_HOSTED if HOSTED else None,
            "batch_size": BATCH_HOSTED if HOSTED else None,
            "universes": D.universe_options(), "firebase": C.status()}


@app.post("/api/universe")
def api_universe(body: dict):
    """The symbols in a list (Nifty 500 comes from NSE), so the website page can scan it in batches."""
    o = opts(body)
    try:
        syms = D.universe(o["universe"], o.get("custom", ""), log=lambda m: None)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Could not get the list of symbols: {e}")
    if not syms:
        raise HTTPException(400, "The symbol list is empty.")
    return {"symbols": syms}


# ---------------------------------------------------------------- the day's scan, kept to open again
def scan_key(o) -> str:
    u = str(o.get("universe") or "nifty50+etf")
    if u == "custom":
        syms = sorted(clean_symbols(str(o.get("custom", "")).replace(",", "\n").splitlines()))
        u = "custom_" + hashlib.sha1(",".join(syms).encode()).hexdigest()[:12]
    return "".join(ch if ch.isalnum() or ch in "_+-" else "_" for ch in u)


def _local_scan_file(key: str) -> Path:
    return D.CACHE / "saved_scans" / f"{key}.json"


@app.post("/api/saved_scan")
def save_scan(body: dict):
    """body: {universe, custom, result}. Kept in Firebase if it is set up, else in a file on this computer."""
    key, res = scan_key(body), body.get("result") or {}
    if not res.get("rows") and not res.get("symbols"):
        raise HTTPException(400, "Nothing to save")
    if C.put_scan(key, res):
        return {"saved": "firebase"}
    f = _local_scan_file(key)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(dict(res, saved_at=dt.datetime.now(dt.timezone.utc).isoformat())), encoding="utf-8")
    return {"saved": "local"}


@app.post("/api/saved_scan/get")
def get_saved_scan(body: dict):
    """The last saved scan of this list and whether it is still today's (no newer end-of-day bars since)."""
    key = scan_key(body)
    res = C.get_scan(key)
    where = "firebase"
    if res is None:
        f = _local_scan_file(key)
        if not f.exists():
            return {"found": False}
        res, where = json.loads(f.read_text(encoding="utf-8")), "local"
    saved = dt.datetime.fromisoformat(res.get("saved_at"))
    return JSONResponse(clean({"found": True, "where": where, "saved_at": saved.isoformat(),
                               "current": saved >= C.last_cutoff(), "result": res}))


@app.post("/api/scan")
def api_scan(body: dict):
    return JSONResponse(clean(start_job(do_scan, body)))


@app.post("/api/backtest")
def api_backtest(body: dict):
    return JSONResponse(clean(start_job(do_backtest, body)))


@app.post("/api/etf")
def api_etf(body: dict):
    return JSONResponse(clean(start_job(do_etf, body)))


@app.get("/api/job/{jid}")
def job(jid: str, since: int = 0):
    j = JOBS.get(jid)
    if not j:
        raise HTTPException(404, "No such job")
    out = {"done": j["done"], "error": j["error"], "log": j["log"][since:], "next": len(j["log"])}
    if j["done"]:
        out["result"] = j["result"]
    return JSONResponse(clean(out))


@app.post("/api/chart")
def chart(body: dict):
    """body: {symbol, tf, setup, level (a scanner row), trades (backtest trades for this symbol), source, csv_dir, years}.
    Everything the chart needs comes with the request, so it also works on Vercel."""
    symbol = str(body.get("symbol", "")).upper().strip()
    tf = body.get("tf") or "daily"
    setup = body.get("setup") or ""
    with LOCK:
        data = STATE["data"]
    if symbol not in data:
        o = opts({k: body.get(k) for k in ("source", "csv_dir", "years")})
        data, _ = get_data(o, lambda m: None, symbols=[symbol])
    if symbol not in data:
        raise HTTPException(404, f"No prices for {symbol}")
    level = body.get("level") or None
    if level:
        level = dict(level, _info=level.get("info") or {})
        setup = setup or level.get("setup", "")
    tsel = pd.DataFrame(body.get("trades") or [])
    if len(tsel):
        tsel = tsel[(tsel["symbol"] == symbol) & (tsel["timeframe"] == tf)]
        if setup:
            tsel = tsel[tsel["setup"] == setup]
    payload = R.chart(data, symbol, tf, params(opts({})), setup_id=setup or None, trades=tsel if len(tsel) else None,
                      level_row=level)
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
