"""Optional Firebase (Cloud Firestore) store for end-of-day prices and the day's scan results.

With it, prices downloaded once are kept in your Firebase project, so the website (which has no disk of its own)
and your PC open the same day's data in seconds instead of downloading every symbol again. It is off unless a
Firebase service account key is given in one of these ways:
  FIREBASE_SERVICE_ACCOUNT       environment variable holding the key's JSON text (use this on Vercel)
  FIREBASE_SERVICE_ACCOUNT_FILE  environment variable holding the path of the key file
  firebase-key.json              the key file in the dashboard folder (on your PC; never commit it)

Layout in Firestore:
  prices_<source>/<SYMBOL>   data (gzip CSV of the daily bars), first, last, rows, checked (when it was downloaded)
  scans/<list id>            data (gzip JSON of the scan result), day (India date), saved, symbols

Firestore is reached through its REST API with google-auth for the sign-in, so no large SDK is needed.
Every call is best-effort: if Firebase can't be reached, the dashboard carries on without it.
"""
from __future__ import annotations

import base64
import datetime as dt
import gzip
import io
import json
import os
import threading
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
SCOPE = "https://www.googleapis.com/auth/datastore"
CUTOFFS = (8, 16)          # India hours on weekdays after which new end-of-day bars may be out

_lock = threading.Lock()
_creds = None
_info = None
_disabled_reason = None


def _key_info() -> dict | None:
    global _info
    if _info is not None:
        return _info or None
    txt = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    path = os.environ.get("FIREBASE_SERVICE_ACCOUNT_FILE", "").strip()
    if not txt:
        p = Path(path).expanduser() if path else ROOT / "firebase-key.json"
        if p.is_file():
            txt = p.read_text(encoding="utf-8")
    try:
        _info = json.loads(txt) if txt else {}
    except json.JSONDecodeError:
        _info = {}
    if _info and not (_info.get("project_id") and _info.get("private_key") and _info.get("client_email")):
        _info = {}
    return _info or None


def enabled() -> bool:
    return _key_info() is not None and _disabled_reason is None


def status() -> dict:
    info = _key_info()
    return {"enabled": enabled(), "project": info.get("project_id") if info else None, "problem": _disabled_reason}


def _token() -> str:
    global _creds
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account
    with _lock:
        if _creds is None:
            _creds = service_account.Credentials.from_service_account_info(_key_info(), scopes=[SCOPE])
        if not _creds.valid:
            _creds.refresh(Request())
        return _creds.token


def _base() -> str:
    return f"projects/{_key_info()['project_id']}/databases/(default)/documents"


def _post(path: str, body: dict):
    import requests
    r = requests.post(f"https://firestore.googleapis.com/v1/{_base()}:{path}", json=body, timeout=40,
                      headers={"Authorization": f"Bearer {_token()}"})
    if r.status_code in (401, 403, 404):
        global _disabled_reason
        try:
            msg = r.json()["error"]["message"]
        except Exception:  # noqa: BLE001
            msg = r.text[:200]
        _disabled_reason = f"Firebase refused the request ({r.status_code}): {msg}"
        raise RuntimeError(_disabled_reason)
    r.raise_for_status()
    return r.json()


def _doc_name(coll: str, doc: str) -> str:
    return f"{_base()}/{coll}/{doc.replace('/', '_')}"


def _get_many(coll: str, ids: list[str]) -> dict[str, dict]:
    out = {}
    for k in range(0, len(ids), 100):
        part = ids[k:k + 100]
        names = {_doc_name(coll, s): s for s in part}
        for item in _post("batchGet", {"documents": list(names)}):
            f = item.get("found")
            if f:
                out[names.get(f["name"], f["name"].rsplit("/", 1)[-1])] = f.get("fields", {})
    return out


def _put_many(coll: str, docs: dict[str, dict]) -> None:
    items = list(docs.items())
    k = 0
    while k < len(items):                       # keep each request well under Firestore's 10 MB limit
        writes, size = [], 0
        while k < len(items) and len(writes) < 200 and size < 6_000_000:
            doc, fields = items[k]
            writes.append({"update": {"name": _doc_name(coll, doc), "fields": fields}})
            size += sum(len(v.get("bytesValue", "")) for v in fields.values())
            k += 1
        _post("commit", {"writes": writes})


def _s(v):
    return {"stringValue": str(v)}


def _ts(t: dt.datetime):
    return {"timestampValue": t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")}


def _b(raw: bytes):
    return {"bytesValue": base64.b64encode(gzip.compress(raw, 6)).decode()}


def _unb(v) -> bytes:
    return gzip.decompress(base64.b64decode(v["bytesValue"]))


def _when(v) -> dt.datetime | None:
    s = (v or {}).get("timestampValue")
    if not s:
        return None
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


# ---------------------------------------------------------------- freshness
def last_cutoff(now: dt.datetime | None = None) -> dt.datetime:
    """The latest weekday time (8:00 or 16:00 India time) before now. Data saved after it is today's data."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(IST)
    day = now.date()
    for _ in range(8):
        if day.weekday() < 5:
            for h in sorted(CUTOFFS, reverse=True):
                t = dt.datetime.combine(day, dt.time(h), IST)
                if t <= now:
                    return t
        day -= dt.timedelta(days=1)
    return now - dt.timedelta(days=7)


# ---------------------------------------------------------------- prices
def get_prices(source: str, symbols: list[str], log=print) -> dict[str, tuple[pd.DataFrame, dt.datetime | None]]:
    """{symbol: (daily bars, when they were downloaded)} for the symbols Firebase has."""
    if not enabled() or not symbols:
        return {}
    try:
        docs = _get_many(f"prices_{source}", symbols)
    except Exception as e:  # noqa: BLE001
        log(f"Firebase: could not read prices ({e}). Carrying on without it.")
        return {}
    out = {}
    for s, f in docs.items():
        try:
            df = pd.read_csv(io.BytesIO(_unb(f["data"])), index_col=0, parse_dates=True)
            out[s] = (df, _when(f.get("checked")))
        except Exception:  # noqa: BLE001
            continue
    return out


def put_prices(source: str, frames: dict[str, pd.DataFrame], log=print) -> None:
    if not enabled() or not frames:
        return
    now = dt.datetime.now(dt.timezone.utc)
    docs = {}
    for s, df in frames.items():
        if df is None or df.empty:
            continue
        buf = io.StringIO()
        df.to_csv(buf, index_label="date", float_format="%.4f")
        docs[s] = {"data": _b(buf.getvalue().encode()), "first": _s(df.index.min().date()),
                   "last": _s(df.index.max().date()), "rows": {"integerValue": str(len(df))}, "checked": _ts(now)}
    try:
        _put_many(f"prices_{source}", docs)
        log(f"Firebase: saved prices for {len(docs)} symbols.")
    except Exception as e:  # noqa: BLE001
        log(f"Firebase: could not save prices ({e}).")


# ---------------------------------------------------------------- scan results
def get_scan(key: str) -> dict | None:
    if not enabled():
        return None
    try:
        f = _get_many("scans", [key]).get(key)
    except Exception:  # noqa: BLE001
        return None
    if not f:
        return None
    res = json.loads(_unb(f["data"]))
    res["saved_at"] = (_when(f.get("saved")) or dt.datetime.now(dt.timezone.utc)).isoformat()
    return res


def put_scan(key: str, result: dict) -> bool:
    if not enabled():
        return False
    now = dt.datetime.now(dt.timezone.utc)
    try:
        _put_many("scans", {key: {"data": _b(json.dumps(result).encode()), "saved": _ts(now),
                                  "day": _s(now.astimezone(IST).date()),
                                  "symbols": {"integerValue": str(int(result.get("symbols") or 0))}}})
        return True
    except Exception:  # noqa: BLE001
        return False
