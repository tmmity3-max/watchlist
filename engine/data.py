"""Daily price data for NSE stocks and ETFs.

Sources (pick one in the dashboard):
  upstox  - Upstox's public historical-candle API, no login or token needed. This is the same source the
            trading journal (tradingjournalwithtanmoy, tools/market-strength/ms/upstox.py) uses: it matches
            NSE's own data and is split / bonus adjusted. History ends at the previous session.
  yahoo   - Yahoo Finance through the yfinance package (symbol + ".NS"). Can arrive late or with gaps.
  csv     - A folder of your own daily CSV files, one per symbol (for example a Fyers export), named
            SYMBOL.csv, with columns for date, open, high, low, close and volume.

Downloads are cached in data_cache/<source>/SYMBOL.csv and only the missing days are fetched again.
"""
from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.parse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
# On Vercel only /tmp can be written, and it is wiped when the server goes cold.
CACHE = Path("/tmp/swing_cache") if os.environ.get("VERCEL") else ROOT / "data_cache"
UNIVERSES = ROOT / "universes"
COLS = ["open", "high", "low", "close", "volume"]
BENCH = "NIFTYBEES"            # market filter and relative strength benchmark

UPSTOX_MASTER = "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
UPSTOX_CANDLES = "https://api.upstox.com/v2/historical-candle/{key}/day/{to}/{frm}"
UPSTOX_CANDLES_V3 = "https://api.upstox.com/v3/historical-candle/{key}/days/1/{to}/{frm}"
NIFTY500_URLS = ["https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
                 "https://niftyindices.com/IndexConstituent/ind_nifty500list.csv"]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept": "application/json, text/csv, */*"}


# ---------------------------------------------------------------- universes
def read_list(path: Path) -> list[str]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = line.split("#", 1)[0].strip().upper()
        if s:
            out.append(s.replace(".NS", ""))
    return list(dict.fromkeys(out))


def nifty500(log=print) -> list[str]:
    """Nifty 500 constituents from NSE's own list (cached for a week); empty list if it can't be fetched."""
    import requests
    f = CACHE / "nifty500.csv"
    f.parent.mkdir(parents=True, exist_ok=True)
    if not f.exists() or time.time() - f.stat().st_mtime > 7 * 86400:
        for url in NIFTY500_URLS:
            try:
                r = requests.get(url, headers=UA, timeout=20)
                if r.ok and b"Symbol" in r.content[:500]:
                    f.write_bytes(r.content)
                    break
            except Exception as e:  # noqa: BLE001
                log(f"Nifty 500 list: {url} failed ({e})")
    if not f.exists():
        return []
    df = pd.read_csv(f)
    return [s.strip().upper() for s in df["Symbol"].dropna()]


def universe(name: str, custom: str = "", log=print) -> list[str]:
    """name: nifty50, nifty500, etf, nifty50+etf, custom (custom = text with one symbol per line or comma)."""
    etfs = read_list(UNIVERSES / "etfs.txt")
    if name == "etf":
        syms = etfs
    elif name == "nifty500":
        syms = nifty500(log) or read_list(UNIVERSES / "nifty50.txt")
        syms = syms + etfs
    elif name == "custom":
        syms = [s.strip().upper().replace(".NS", "") for s in custom.replace(",", "\n").splitlines() if s.strip()]
    elif name == "nifty50":
        syms = read_list(UNIVERSES / "nifty50.txt")
    else:  # nifty50+etf
        syms = read_list(UNIVERSES / "nifty50.txt") + etfs
    syms = [s for s in dict.fromkeys(syms) if s]
    return syms


# ---------------------------------------------------------------- csv helpers
def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[COLS].apply(pd.to_numeric, errors="coerce").dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0)
    df = df[(df["close"] > 0) & (df["high"] >= df["low"])]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df.index = pd.DatetimeIndex(df.index).normalize()
    df.index.name = "date"
    return df


def parse_any_csv(path: Path) -> pd.DataFrame:
    """Read a daily OHLCV CSV with flexible column names (Fyers, Upstox, Yahoo, TradingView exports)."""
    raw = pd.read_csv(path)
    low = {c: str(c).strip().lower() for c in raw.columns}
    raw = raw.rename(columns=low)
    alias = {"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume", "vol": "volume",
             "adj close": "adj_close", "timestamp": "date", "datetime": "date", "time": "date", "day": "date"}
    raw = raw.rename(columns={k: v for k, v in alias.items() if k in raw.columns and v not in raw.columns})
    if "date" not in raw.columns:
        raw = raw.rename(columns={raw.columns[0]: "date"})
    if "volume" not in raw.columns:
        raw["volume"] = 0
    d = raw["date"]
    if pd.api.types.is_numeric_dtype(d):            # epoch seconds or milliseconds
        unit = "ms" if d.dropna().iloc[0] > 1e11 else "s"
        idx = pd.to_datetime(d, unit=unit, utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    else:
        idx = pd.to_datetime(d.astype(str).str.slice(0, 19), errors="coerce", dayfirst=False)
        if idx.isna().mean() > 0.5:
            idx = pd.to_datetime(d.astype(str), errors="coerce", dayfirst=True)
    raw.index = idx
    raw = raw[raw.index.notna()]
    return _clean(raw)


def _read_cache(f: Path) -> pd.DataFrame:
    if not f.exists():
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(f, index_col=0, parse_dates=True)
    return _clean(df) if not df.empty else pd.DataFrame(columns=COLS)


def _write_cache(f: Path, df: pd.DataFrame) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(f, index_label="date")


def _fresh(df: pd.DataFrame, f: Path) -> bool:
    """Cached file already has the latest session (checked again after 30 minutes)."""
    if df.empty or not f.exists():
        return False
    if time.time() - f.stat().st_mtime < 1800:
        return True
    today = pd.Timestamp(dt.date.today())
    last = df.index.max()
    return (today - last).days == 0 or (today.weekday() >= 5 and (today - last).days <= today.weekday() - 4)


# ---------------------------------------------------------------- upstox
class Upstox:
    def __init__(self, log=print):
        import requests
        self.s = requests.Session()
        self.s.headers.update(UA)
        self.log = log
        self._keys = None

    def keys(self) -> dict:
        if self._keys is not None:
            return self._keys
        f = CACHE / "upstox" / "NSE.json.gz"
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists() or time.time() - f.stat().st_mtime > 86400:
            r = self.s.get(UPSTOX_MASTER, timeout=60)
            r.raise_for_status()
            f.write_bytes(r.content)
        master = json.loads(gzip.decompress(f.read_bytes()))
        keys: dict[str, str] = {}
        for m in master:
            if m.get("segment") != "NSE_EQ":
                continue
            sym = (m.get("trading_symbol") or "").upper()
            if not sym:
                continue
            if m.get("instrument_type") == "EQ" or sym not in keys:
                keys[sym] = m["instrument_key"]
        self._keys = keys
        return keys

    def _get(self, url):
        """GET with patient retries when Upstox says too many requests (HTTP 429)."""
        import requests
        r = None
        for attempt in range(6):
            try:
                r = self.s.get(url, timeout=30)
            except requests.RequestException:
                r = None
                time.sleep(1 + attempt)
                continue
            if r.status_code == 429:
                time.sleep(min(10, 1.5 * (attempt + 1)) + random.random())
                continue
            return r
        return r

    def candles(self, sym: str, frm: dt.date, to: dt.date) -> pd.DataFrame:
        key = self.keys().get(sym)
        if not key:
            raise KeyError(f"{sym}: not in Upstox's NSE instrument list")
        q = urllib.parse.quote(key, safe="")
        # The v3 address gives up to ten years of daily bars in one request, so a
        # 5-year download is one call instead of five. The v2 yearly loop is the fallback.
        rows, a, use_v3 = [], frm, True
        while a <= to:
            span = 3650 if use_v3 else 364
            b = min(to, a + dt.timedelta(days=span))
            url = (UPSTOX_CANDLES_V3 if use_v3 else UPSTOX_CANDLES).format(key=q, to=b, frm=a)
            r = self._get(url)
            if use_v3 and (r is None or r.status_code not in (200, 429)):
                use_v3 = False                  # try the old address for this symbol
                continue
            if r is None or r.status_code != 200:
                raise RuntimeError(f"{sym}: Upstox HTTP {getattr(r, 'status_code', '?')}")
            rows += r.json().get("data", {}).get("candles", [])
            a = b + dt.timedelta(days=1)
        if not rows:
            return pd.DataFrame(columns=COLS)
        df = pd.DataFrame([x[:6] for x in rows], columns=["ts"] + COLS)
        df.index = pd.to_datetime(df.pop("ts").str[:10])
        return _clean(df)


# ---------------------------------------------------------------- yahoo
def _yahoo(symbols: list[str], start: dt.date, log=print) -> dict[str, pd.DataFrame]:
    try:
        import yfinance as yf
    except ImportError:
        log("Yahoo needs the yfinance package (pip install yfinance). Use Upstox instead.")
        return {}
    out: dict[str, pd.DataFrame] = {}
    tick = [s + ".NS" for s in symbols]
    for k in range(0, len(tick), 50):
        part = tick[k:k + 50]
        try:
            raw = yf.download(part, start=start.isoformat(), interval="1d", auto_adjust=True,
                              group_by="ticker", threads=True, progress=False)
        except Exception as e:  # noqa: BLE001
            log(f"Yahoo download failed: {e}")
            continue
        for t in part:
            try:
                d = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                d = d.rename(columns=str.lower)
                if d.dropna(how="all").empty:
                    continue
                out[t[:-3]] = _clean(d)
            except Exception:  # noqa: BLE001
                continue
    return out


# ---------------------------------------------------------------- public
def load(symbols: list[str], source: str = "upstox", years: float = 5, csv_dir: str = "",
         log=print, refresh: bool = True) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """Returns ({symbol: daily DataFrame}, [problems]). The benchmark (NIFTYBEES) is always included."""
    syms = list(dict.fromkeys([s.upper() for s in symbols] + [BENCH]))
    start = dt.date.today() - dt.timedelta(days=int(years * 365.25) + 10)
    data: dict[str, pd.DataFrame] = {}
    problems: list[str] = []

    if source == "csv":
        folder = Path(csv_dir).expanduser()
        if not folder.is_dir():
            return {}, [f"CSV folder not found: {folder}"]
        files = {p.stem.upper().replace(".NS", ""): p for p in folder.glob("*.csv")}
        for s in syms:
            p = files.get(s)
            if p is None:
                problems.append(f"{s}: no {s}.csv in the folder")
                continue
            try:
                df = parse_any_csv(p)
                data[s] = df[df.index >= pd.Timestamp(start)]
            except Exception as e:  # noqa: BLE001
                problems.append(f"{s}: could not read {p.name} ({e})")
        return data, problems

    folder = CACHE / source
    todo: dict[str, dt.date] = {}
    for s in syms:
        f = folder / f"{s}.csv"
        df = _read_cache(f)
        if not df.empty and df.index.min() > pd.Timestamp(start) + pd.Timedelta(days=10):
            df = pd.DataFrame(columns=COLS)          # cache is shorter than asked: fetch it all again
        data[s] = df
        if refresh and not _fresh(df, f):
            todo[s] = (df.index.max().date() + dt.timedelta(days=1)) if not df.empty else start

    if todo:
        log(f"Downloading {len(todo)} symbols from {source} ...")
    if source == "upstox" and todo:
        try:
            up = Upstox(log)
            up.keys()
        except Exception as e:  # noqa: BLE001
            problems.append(f"Upstox instrument list could not be downloaded ({e}). Try the Yahoo source.")
            up = None
        if up:
            end = dt.date.today()

            def one(item):
                s, frm = item
                try:
                    return s, (up.candles(s, frm, end) if frm <= end else pd.DataFrame(columns=COLS)), None
                except Exception as e:  # noqa: BLE001
                    return s, None, str(e)

            with ThreadPoolExecutor(max_workers=4) as pool:          # a few downloads at a time
                for n, (s, new, err) in enumerate(pool.map(one, todo.items()), 1):
                    if err:
                        problems.append(err)
                    else:
                        df = pd.concat([data[s], new]) if not data[s].empty else new
                        df = _clean(df) if not df.empty else df
                        data[s] = df
                        _write_cache(folder / f"{s}.csv", df)
                    if n % 25 == 0:
                        log(f"  {n}/{len(todo)}")
    elif source == "yahoo" and todo:
        first = min(todo.values())
        got = _yahoo(list(todo), min(first, start) if any(data[s].empty for s in todo) else first, log)
        for s in todo:
            new = got.get(s)
            if new is None or new.empty:
                problems.append(f"{s}: no Yahoo data")
                continue
            df = _clean(pd.concat([data[s], new])) if not data[s].empty else new
            data[s] = df
            _write_cache(folder / f"{s}.csv", df)

    data = {s: d[d.index >= pd.Timestamp(start)] for s, d in data.items() if d is not None and not d.empty}
    for s in syms:
        if s not in data and not any(p.startswith(s + ":") for p in problems):
            problems.append(f"{s}: no data")
    return data, problems
