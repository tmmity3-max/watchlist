# Swing dashboard

A private web page on your own computer that scans Indian stocks and ETFs for the swing and positional setups in
*Swing_Positional_Setups*, backtests each setup, and shows any signal on the TANMOY chart with its drawing tools
(copied from the trading journal). It only scans and backtests. It does not connect to a broker or place orders.

## What it does

- **Scanner:** every setup and chart pattern on **daily and weekly** bars (weekly bars are built from daily
  prices). Each row says **BUY NEXT OPEN**, **BUY ABOVE** (a price to buy above) or **WATCH**, with entry, stop,
  target, quantity for your capital and risk, and position value. Results are also saved to `scans/scan_<date>.csv`.
- **Backtest:** per setup and timeframe, the number of trades, win rate, average R, total R, profit factor,
  maximum drawdown in R, average bars held, and every trade. Click a trade to see it on the chart.
- **ETF strategies:** ETF Shop, 28 SMA momentum, weekly momentum rotation (2 versions) and relative strength
  rotation, with the account value curve, return by year and the trades.
- **Chart:** the TANMOY chart with your drawing tools (drawings are kept in the browser, per stock). A scanner
  row shows its entry, stop, target and the pattern line; a backtest shows buy and sell marks.

Setups: 44 MA pullback, 2MA first pullback, 44 MA Blast, RSI Highway, Weekly trap, Momentum burst, Qullamaggie
base breakout, O'Neil new high, Stage 2 weekly (weekly only), range contraction after a 6.5% day, delayed episodic
pivot, swing-high break, EMA ribbon pullback, Supertrend + 200 EMA, Darvas box.
Patterns: rectangle, ascending triangle, symmetrical triangle, falling wedge, falling channel, trendline breakout, trendline
breakout with retest, flag, cup with handle, double bottom, inverse head and shoulders. Each pattern is tested
twice: with its measured target, and with a 20 EMA trailing exit.

The down trendline starts from the major high of the fall: the highest swing high of the last year (two years
on weekly bars). It runs to a later, lower swing high, and no close since the major high may be above it. When
several lines fit, the one touching the most swing highs wins. Once a close breaks every line from the major
high, that fall is over: a new line can only start from a swing high made after the break, never from a smaller
high inside the fall that just broke out.

The falling channel has a falling upper line through lower highs and a parallel lower line through lower
lows (a wedge's lines converge; a channel's do not). Each line needs at least two touches, spread over at least
30% of the channel, and the channel must fall by at least half its width. The stop is the last low on the lower
line and the target is the breakout level plus the channel width. On the chart the upper line is orange and,
for channels, wedges and triangles, the lower line is purple. Scanner notes say how many times each line was
touched.

Rules from the document that apply to all setups: NIFTYBEES must close above its 50 SMA (you can switch this
off), average turnover of at least ₹10 crore for stocks and ₹1 crore for ETFs, risk 1% of capital per trade,
and a position no bigger than 20% of capital. You can change all of these on the page.

## Run it on Windows

1. Install **Python 3.10 or newer** from https://www.python.org/downloads/ . On the first installer screen,
   tick **Add python.exe to PATH**.
2. Download this folder (on GitHub: **Code > Download ZIP**, then unzip it), or `git clone` it.
3. Double-click **setup_windows.bat** once. It makes a private `.venv` folder and installs the packages in
   `requirements-local.txt`.
4. Double-click **start_dashboard.bat**. Your browser opens http://127.0.0.1:8765 . Keep the black window
   open while you use the page, and close it to stop.
5. Press **Run scanner**. The first run downloads about 5 years of prices for each stock, so it takes a few
   minutes for Nifty 50 and longer for Nifty 500. Later runs only fetch the new days.

## The website (Vercel)

The repo is linked to Vercel, so every push to main is published at your Vercel address. The website runs the
same code with a few limits, because Vercel runs it as a short-lived server with no disk of its own:

- Prices come from Upstox only. Your CSV folder only works on your PC.
- The server takes up to 120 symbols per request, so the page sends a bigger list (Nifty 500 has about 517
  with the ETFs) in batches of 100, one after another, and joins the results into one table and one CSV. The
  log shows each batch ("Scanning 101–200 of 517"). A batch that fails is tried once more; if it fails again,
  its symbols are listed in the log and the other batches still run. Backtests are batched the same way, and
  the results table is worked out again from all the trades.
- Each run downloads fresh prices unless the server is still warm from a recent run, so the first scan of the
  day takes longer. One batch that takes more than 5 minutes is stopped by Vercel.
- Nothing is kept between visits: use the Download buttons to keep results.
- There is no login yet, so anyone who has the address can open the page and run scans.

`vercel.json` and `api/index.py` set this up; the server runs in Vercel's Mumbai region.

## Where prices come from

- **Upstox (default):** Upstox's free public candle API, the same one your trading journal uses. No login.
- **Yahoo Finance:** a backup.
- **My CSV folder:** point it at a folder of files named `SYMBOL.csv` (for example a Fyers export). Columns can
  be `date, open, high, low, close, volume` in any order, with dates or epoch seconds.

Downloads are kept in `data_cache/`. Tick **Download fresh prices now** to fetch the latest day again.

Lists of stocks are in `universes/`. `nifty50.txt` was typed in by hand, so check it against
https://www.niftyindices.com after an index change. Nifty 500 is downloaded from NSE and cached for a week.
Choose **My own list** to type any symbols.

## Command line (optional)

```
.venv\Scripts\python.exe cli.py scan
.venv\Scripts\python.exe cli.py backtest --setups s01 p_tline --timeframes weekly
.venv\Scripts\python.exe cli.py etf --strategy rs_rot
```

## How the backtest counts

- Results are in R: 1R is the distance from entry to stop. No brokerage, taxes or slippage.
- Entries happen on the next bar's open (or when price trades through the BUY ABOVE level). If a bar opens
  past the level, the entry is that open.
- When the stop and the target are both inside one bar, the stop is counted first.
- One trade at a time per setup per stock. Trades still open at the last bar are marked open and valued at the
  last close.
- Swing points are only used once they are confirmed (3 bars later, 5 for trendlines), and weekly RSI uses the
  last finished week, so the backtest does not peek at the future.

## Files

- `engine/`: indicators, price download, setups, patterns, ETF strategies, the trade simulator.
- `server.py`: the local web server. `static/`: the page. `static/vendor/`: chart and drawing tools copied from
  the trading journal (the chart has one addition for entry, stop and target lines and trade marks).
- `tests/`: `make_test_data.py` writes made-up prices for testing; `test_patterns.py` checks pattern breakouts
  on hand-drawn charts (`python tests/test_patterns.py`).
