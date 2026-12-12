"""Command-line version of the dashboard, for people who like a terminal.
  python cli.py scan                         today's signals (saved to scans/scan_<date>.csv)
  python cli.py backtest --setups s01 p_tline --timeframes daily
  python cli.py etf --strategy rs_rot
Common options: --universe nifty50+etf|nifty50|nifty500|etf|custom  --symbols RELIANCE,TCS
  --source upstox|yahoo|csv  --csv-dir FOLDER  --years 5  --capital 500000  --risk 1  --max-pos 20
  --ignore-market  --timeframes both|daily|weekly"""
import argparse
import datetime as dt
import sys
from pathlib import Path

import pandas as pd

import server as S
from engine import etf as E
from engine import runner as R


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["scan", "backtest", "etf"])
    ap.add_argument("--universe", default="nifty50+etf")
    ap.add_argument("--symbols", default="", help="comma list, used with --universe custom")
    ap.add_argument("--source", default="upstox", choices=["upstox", "yahoo", "csv"])
    ap.add_argument("--csv-dir", default="")
    ap.add_argument("--years", type=float, default=5)
    ap.add_argument("--capital", type=float, default=500000)
    ap.add_argument("--risk", type=float, default=1.0)
    ap.add_argument("--max-pos", type=float, default=20.0)
    ap.add_argument("--ignore-market", action="store_true")
    ap.add_argument("--timeframes", default="both", choices=["both", "daily", "weekly"])
    ap.add_argument("--setups", nargs="*", default=None, help="ids like s01 s07 p_tline (default: all)")
    ap.add_argument("--strategy", default="rs_rot", choices=list(E.STRATEGIES))
    a = ap.parse_args()
    o = S.opts({"universe": "custom" if a.symbols else a.universe, "custom": a.symbols, "source": a.source,
                "csv_dir": a.csv_dir, "years": a.years, "capital": a.capital, "risk_pct": a.risk, "max_pos_pct": a.max_pos,
                "ignore_market": a.ignore_market, "timeframes": a.timeframes, "setups": a.setups, "strategy": a.strategy})
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_rows", 500)
    if a.what == "scan":
        res = S.do_scan(o, print)
        df = pd.DataFrame(res["rows"])
        print(df.drop(columns=["setup_name"], errors="ignore").to_string(index=False) if len(df) else "No signals.")
    elif a.what == "backtest":
        res = S.do_backtest(o, print)
        st = pd.DataFrame(res["stats"])
        print(st.drop(columns=["setup"], errors="ignore").to_string(index=False) if len(st) else "No trades.")
        if len(st):
            out = Path("scans") / f"backtest_trades_{dt.date.today():%Y-%m-%d}.csv"
            out.parent.mkdir(exist_ok=True)
            pd.DataFrame(res["trades"]).to_csv(out, index=False)
            print(f"Trades saved to {out}")
    else:
        res = S.do_etf(o, print)
        print(res["name"])
        for k, v in res["summary"].items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    sys.exit(main())
