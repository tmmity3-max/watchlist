"""The Firebase store, against an in-memory stand-in for Firestore's REST API (no real project needed).
Run: python tests/test_cloud.py"""
import datetime as dt
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import cloud, data  # noqa: E402

STORE: dict[str, dict] = {}


def fake_post(path, body):
    if path == "batchGet":
        return [{"found": {"name": n, "fields": STORE[n]}} if n in STORE else {"missing": n} for n in body["documents"]]
    for w in body["writes"]:
        STORE[w["update"]["name"]] = w["update"]["fields"]
    return {}


def setup():
    STORE.clear()
    cloud._info = {"project_id": "demo", "private_key": "x", "client_email": "x@demo"}
    cloud._disabled_reason = None
    cloud._post = fake_post
    data.CACHE = Path(tempfile.mkdtemp())


def bars(n=300, end=None):
    end = end or pd.Timestamp(dt.date.today())
    idx = pd.bdate_range(end=end, periods=n)
    c = 100 + np.cumsum(np.random.default_rng(1).normal(0, 1, n))
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1e6}, index=idx)


def test_prices_round_trip():
    setup()
    df = bars()
    cloud.put_prices("upstox", {"M&M": df}, log=lambda m: None)
    got = cloud.get_prices("upstox", ["M&M", "TCS"], log=lambda m: None)
    assert list(got) == ["M&M"]
    back, checked = got["M&M"]
    assert len(back) == len(df) and abs(back["close"].iloc[-1] - df["close"].iloc[-1]) < 1e-3
    assert checked and checked >= cloud.last_cutoff()


def test_load_uses_fresh_firebase_prices_without_downloading():
    setup()
    cloud.put_prices("upstox", {"AAA": bars(), "NIFTYBEES": bars()}, log=lambda m: None)
    calls = []

    class NoDownload(data.Upstox):
        def keys(self):
            return {}

        def candles(self, sym, frm, to):
            calls.append(sym)
            raise KeyError(sym)

    old = data.Upstox
    data.Upstox = NoDownload
    try:
        out, problems = data.load(["AAA"], source="upstox", years=1, log=lambda m: None)
    finally:
        data.Upstox = old
    assert set(out) == {"AAA", "NIFTYBEES"} and not calls, (calls, problems)
    assert (data.CACHE / "upstox" / "AAA.csv").exists()          # also kept on this computer


def test_stale_firebase_prices_are_topped_up_and_saved_back():
    setup()
    old_df = bars(end=pd.Timestamp(dt.date.today()) - pd.Timedelta(days=10))
    cloud.put_prices("upstox", {"BBB": old_df}, log=lambda m: None)
    name = cloud._doc_name("prices_upstox", "BBB")
    STORE[name]["checked"] = cloud._ts(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=10))
    asked = {}
    new = bars(5)

    class Fake(data.Upstox):
        def keys(self):
            return {"BBB": "k", "NIFTYBEES": "k"}

        def candles(self, sym, frm, to):
            asked[sym] = frm
            return new[new.index.date >= frm] if sym == "BBB" else bars()

    old = data.Upstox
    data.Upstox = Fake
    try:
        out, _ = data.load(["BBB"], source="upstox", years=1, log=lambda m: None)
    finally:
        data.Upstox = old
    assert asked["BBB"] == old_df.index.max().date() + dt.timedelta(days=1), asked    # only the missing days
    assert out["BBB"].index.max() == new.index.max()
    back, checked = cloud.get_prices("upstox", ["BBB"], log=lambda m: None)["BBB"]
    assert pd.Timestamp(back.index.max()) == new.index.max() and checked >= cloud.last_cutoff()


def test_scan_round_trip_and_cutoff():
    setup()
    assert cloud.put_scan("nifty50", {"rows": [{"symbol": "TCS"}], "symbols": 1})
    got = cloud.get_scan("nifty50")
    assert got["rows"][0]["symbol"] == "TCS" and got["saved_at"]
    # cutoffs: Saturday falls back to Friday 16:00, Monday 09:00 to Monday 08:00
    sat = dt.datetime(2026, 12, 12, 12, 0, tzinfo=cloud.IST)
    assert cloud.last_cutoff(sat) == dt.datetime(2026, 12, 11, 16, 0, tzinfo=cloud.IST)
    mon = dt.datetime(2026, 12, 14, 9, 0, tzinfo=cloud.IST)
    assert cloud.last_cutoff(mon) == dt.datetime(2026, 12, 14, 8, 0, tzinfo=cloud.IST)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
