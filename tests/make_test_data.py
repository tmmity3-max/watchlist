"""Writes made-up daily price files (SYMBOL.csv) for testing the dashboard without a network.
The prices are random walks with trends, quiet bases and breakout days. They are NOT real prices.
Usage: python tests/make_test_data.py OUT_FOLDER [number_of_stocks]"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine.data import read_list, UNIVERSES  # noqa: E402


def walk(seed, n, start_px, vol=0.018, base_vol=2e6):
    rng = np.random.default_rng(seed)
    px, out = start_px, []
    drift, regime_left = 0.0, 0
    for k in range(n):
        if regime_left <= 0:
            drift = rng.choice([0.0015, 0.0008, 0.0, -0.0007, 0.0025], p=[0.25, 0.25, 0.25, 0.15, 0.10])
            regime_left = rng.integers(20, 90)
        regime_left -= 1
        shock = rng.normal(drift, vol * (0.5 if drift == 0 else 1))
        burst = rng.random() < 0.01
        if burst:
            shock += rng.uniform(0.04, 0.09)
        o = px * (1 + rng.normal(0, vol / 3))
        c = px * (1 + shock)
        hi = max(o, c) * (1 + abs(rng.normal(0, vol / 2)))
        lo = min(o, c) * (1 - abs(rng.normal(0, vol / 2)))
        v = base_vol * rng.lognormal(0, 0.35) * (3.5 if burst else 1) * (1.6 if c > o * 1.02 else 1)
        out.append((o, hi, lo, c, v))
        px = c
    return out


def main(folder, n_stocks=20):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    days = pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=1), periods=1250)
    syms = read_list(UNIVERSES / "nifty50.txt")[:n_stocks] + read_list(UNIVERSES / "etfs.txt")
    for k, s in enumerate(syms):
        is_etf = s in read_list(UNIVERSES / "etfs.txt")
        rows = walk(1000 + k, len(days), 100 + 40 * (k % 9), vol=0.009 if is_etf else 0.018,
                    base_vol=8e6 if is_etf else 2.5e6)
        df = pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=days)
        df.index.name = "date"
        df.round(2).to_csv(folder / f"{s}.csv")
    print(f"wrote {len(syms)} files to {folder}")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 20)
