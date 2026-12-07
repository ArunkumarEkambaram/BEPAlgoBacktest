# BEP Support Backtest

Backtests the **BEP Support** strategy on NIFTY weekly options, one leg at a time.
Every strike's CE and PE are traded on their own against the strike's BEP.
There is **no pair (CE+PE) logic** in this project.

```
BEP (per strike) = (CE previous-day close + PE previous-day close) / 2
```

## Strategy rules (defaults)

Example: **25500CE, BEP = 150**, 5-minute candles.

| Step | Rule | Example |
|---|---|---|
| Signal | A candle trades at/below BEP (LOW ≤ BEP) and **closes above** BEP | crosses 150, closes 152 |
| From above | BEP must be tested **from above**: the previous candle stayed **clear above** BEP (low > BEP: a pullback touch; a 09:15 candle counts when it opened above BEP), or exactly one candle closed at/below BEP and the one before it was clear above (a failed breakdown). A cross up from below is a breakout → ignored (`ignored_from_below`), and so is a touch right after it: only a later pullback counts. Same rule as the live BEP Upstox app (6 Dec 2026, tightened 7 Dec). Off with `--from-above false` / the checkbox. | below BEP all morning, then a close above → ignored |
| Gap filter | Signal candle closes **more than 15** above BEP → ignore | close > 165 → ignored *(b)* |
| Entry: near | Next candle OPEN ≤ BEP + 10 → buy at that open | close 152, next open 152.5 → buy 152.5 *(a)* |
| Entry: far | Next candle OPEN > BEP + 10 → wait for price to come back to BEP + 5 and buy there | close 161 → buy at 155 *(c)* |
| No pullback | Price doesn't come back to BEP + 5 within 3 candles of the crossing candle → no order | *(d)* |
| Stop loss | A 5-min candle **closes** below BEP − 5 → exit at that close | close < 145 |
| Max SL | Loss capped at 15 points from entry (intrabar) | entry 152.5 → hard stop 137.5 |
| Target | Entry + 30 | 152.5 → 182.5 |
| Trail | Once HIGH reaches entry + 20, the stop moves to cost | 172.5 reached → SL 152.5 |
| EOD | Open trades are closed at the 15:15 candle close | |

Choices the original spec left open (every one can be changed, see `bep_support/config.py`):

- **Waiting window**: the pullback order lives for 3 candles after the candle that crossed BEP (`--wait-candles`).
- **Next open below BEP − 5**: the setup counts as broken and no order is placed.
- **Trail stop**: hit intrabar (LOW ≤ cost, exit at cost). Use `--trail-on-close true` to need a 5-min close at or below cost instead.
- **Candle colour**: not required. Use `--require-green true` to also need CLOSE > OPEN on the signal candle.
- **Re-entries**: up to 2 trades per strike and side per day (`--max-trades-per-leg`).
- **Trades per day**: at most 10 trades a day across all strikes together (`--max-trades-per-day`, 0 = no limit). A trade counts when it is entered. Signals after the cap are logged as `blocked`.
- **Reset** button (next to *Run backtest*): puts every strategy parameter (entry, exit, session, risk and charges) back to its default and clears the Upstox token box. The data source, CSV folder, dates and strike range are kept.
- **Confirmation entry** (checkbox, `--confirm-entry true`, off by default): after a signal, don't buy the next candle's open. Wait for that candle to close:
  - closes above BEP and within BEP + `entry_gap` (160) → buy at that close (`entry_type = confirm_close`). The trade is managed from the following candle.
  - closes higher → wait for the pullback to BEP + `pullback_threshold`, within the same `wait_candles` window counted from the signal candle.
  - closes at or below BEP → no trade, logged as `not_confirmed`.
  This skips the trades that collapse in the first 5 minutes, at the cost of a later, usually higher, entry on the ones that work.
- **SL candle: 5 min or 3 min** (dropdown, `--sl-candle-minutes 3`, default 5): which candle's close is used for the "close below BEP − 5" stop (and for the cost stop when *Cost stop needs candle close* is ticked). 3-min candles start at 09:15 and close at 09:18, 09:21, …; they are built from 1-minute data (Upstox, one call per traded leg, or `candles_1m.csv`). In 3-min mode the open trade is followed minute by minute, so Max SL, target and trail are also decided by which minute came first. Exits are logged with a `sl_candle` event naming the 3-min close. If no 1-minute data is available, the 5-min rules are used and `recheck_missing` is logged once.
- **Signal candle range** (`max_signal_range`, `--max-signal-range 20`, 0 = off): ignore a signal whose candle range (high − low) is more than this many points, logged as `ignored_range`. A wide signal candle usually means a wide next candle, where a 12–15 point Max SL is inside one candle's noise. `trades.csv` now has `signal_range` and `entry_candle_range` columns so you can pick a value from your own results.
- **1-min re-check** (checkbox, `--recheck-with-1min true`, off by default): when a single 5-min candle reaches both the stop (Max SL, or cost after the trail) and the target or trail trigger, the backtest can't tell which came first and assumes the stop. With this on, it fetches that leg's 1-minute candles (one Upstox call per leg, only when needed) and replays the candle minute by minute: whichever level is hit first wins, and a trail armed in one minute protects from the next minute. On a pullback fill candle the replay starts at the fill minute, so a target hit later in that candle now counts. A minute that hits both is still treated as stop-first. Trades decided this way have `rechecked_1m = True` and a `recheck_1m` event. For CSV data, put 1-minute candles in `<date>/candles_1m.csv` (same columns as `candles.csv`); with no 1-min data the candle falls back to stop-first and a `recheck_missing` event is logged.
- **Skip after Max SL** (checkbox on the page, `--skip-after-max-sl true` on the CLI, off by default): after a trade exits at Max SL, the next valid signal on that same strike and side is skipped and logged as `skipped_after_max_sl`. The signal after that can trade (still within the per-strike trade cap). Other strikes are not affected.
- **One position at a time** (checkbox on the page, `--one-position-at-a-time true` on the CLI, off by default): while a trade is running, no other strike or side may enter. Signals that come up meanwhile are logged as `blocked`. A next-open entry that is blocked is dropped. A pullback order keeps waiting and can still fill later in its 3-candle window if the running trade has closed by then. The slot frees on the candle after the exit. If two legs could enter on the same candle, a next-open entry wins over a pullback fill, then the strike nearest ATM, then CE before PE.
- **Session**: signals are taken from the 09:15 candle onwards (`--first-signal-time`; set 09:20 to skip the opening candle on a big gap up/down). No new signals after 15:00. Square-off is on the 15:15 candle.
- **Same-candle ties**: 5-min candles don't show what happened first inside the candle, so the backtest takes the worse case. Stops are checked before the target. A trail armed on a candle protects only from the next candle on. On a pullback-fill candle the target and trail are not checked.
- **Daily max profit / max loss** (₹, net of charges; 0 = off, the default): after every exit the day's realised net P&L is checked. Once it reaches +max profit or −max loss, no new trade is taken that day, from that candle on. Signals after that are logged as `blocked`. Trades already open at that moment run to their own exit, so the day can finish above or below the limit. Tick **Square off open trades when a daily limit is hit** (`--square-off-on-day-limit true`) to close them at the close of the candle where the limit was hit instead; their exit reason is `day_limit`.
- **P&L**: gross = points × quantity (`--lot-size` × `--lots`, default 65 × 1). Net = gross − trade charges. Win/loss, profit factor and drawdown use net P&L. Slippage is not modelled.

### Trade charges

Every trade is one buy and one sell. Defaults are typical NSE index-option rates; brokers differ, so each rate is a setting:

| Charge | Default | Applied to |
|---|---|---|
| Brokerage | ₹20 per order | 2 orders per trade |
| STT | 0.1% | sell premium × qty |
| Exchange transaction | 0.03503% | buy + sell premium × qty |
| SEBI fee | ₹10 per crore | buy + sell turnover |
| Stamp duty | 0.003% | buy premium × qty |
| GST | 18% | brokerage + exchange + SEBI fee |

Example: buy 152.5, sell 182.5, 65 qty → gross ₹1,950, charges ₹68.39, net ₹1,881.61.

## Project layout

```
bep_support/
  config.py        all strategy parameters (StrategyParams) + universe settings
  strategy.py      the rules: pure state machine for one leg on one day
  engine.py        runs every leg of every day
  data_sources.py  CsvSource (offline) and UpstoxSource (API)
  charges.py       brokerage, STT, exchange, SEBI, stamp duty, GST per trade
  report.py        summary stats, signal funnel, CSV export
  models.py        Candle / Trade / Event / DayData
run_backtest.py    command-line runner
webapp.py          browser UI server (Flask); page files in web/
tests/             scenario tests for examples (a)-(d), SL, max SL, trail, target, EOD
tools/make_sample_data.py   writes SYNTHETIC demo data into sample_data/
```

## Install

```bash
pip install -r requirements.txt
```

## View in the browser

```bash
python webapp.py
```

Open **http://127.0.0.1:8050** in a browser. To open it from another computer on your network, run `python webapp.py --host 0.0.0.0` and use this machine's IP address.

The page has:

- **Run form**: pick CSV folder or Upstox (paste the token; it is used for that run only and never saved), the date range, ATM ± strikes, and every strategy parameter under *Strategy parameters*.
- **Summary tiles**: net P&L after charges (with gross and charges), total points, trades, win rate, average win/loss, profit factor, max drawdown, days stopped by max profit / max loss.
- **Cumulative net P&L chart**: hover to see each trade.
- **Day by day** table: points, gross, charges, net, and whether the day was stopped.
- **Trades** table: filter by date, CE/PE and exit reason; click a header to sort. Click a trade to open its **candle chart**, with BEP, BEP+5, the SL close level, entry, target, max SL and trail level drawn on it, and that leg's signal log beneath.
- **Signal log**: every signal, including ignored, no-pullback and opened-below-SL ones.
- **trades.csv / events.csv** download buttons.

## Run from the command line

Offline, on the bundled **synthetic** sample (made-up prices, only for trying the tool; 25500CE shows example (c) on 2026-12-01 and (d) on 2026-12-02):

```bash
python run_backtest.py --csv sample_data
```

With Upstox data (pre-generated access token):

```bash
export UPSTOX_ACCESS_TOKEN=your_token
```

```bash
python run_backtest.py --upstox --from 2026-11-03 --to 2026-11-28 --strike-range 5
```

Strikes are ATM ± `--strike-range` around the NIFTY 09:15 open of each day. The expiry is the nearest one on or after the date. Past (expired) contracts are read through Upstox's expired-instruments API, which needs an Upstox plan that includes it.

Override any rule from the command line, for example:

```bash
python run_backtest.py --csv sample_data --wait-candles 2 --trail-on-close true
```

The run prints a summary to the terminal and writes these files to `--out` (default `results/`):

- `trades.csv`: one row per trade, with signal, entry type, entry, SL levels, target, exit, reason, points and P&L.
- `events.csv`: starts with a **Rules used for this run** block (dates, data source, strikes, and every entry, exit, session, risk and charge setting with its value), then a blank row, then the signal log. The log includes signals that were ignored (`ignored_gap`), never filled (`no_pullback`), broken (`opened_below_sl`) or `blocked`, and `day_limit` stops. To load only the log in pandas or Excel, start reading at the row after the blank line.

## CSV format

One folder per trading day: `<root>/<YYYY-MM-DD>/`

`candles.csv`
```
timestamp,strike,option_type,open,high,low,close
2026-12-01 09:15,25500,CE,148,153,146,152
```

`bep.csv` takes either form:
```
strike,bep
25500,150
```
```
strike,ce_prev_close,pe_prev_close
25500,140.5,159.5
```

`meta.csv` is optional. With `underlying_open` set, `--strike-range` is applied.
```
key,value
expiry,2026-12-08
underlying_open,25510
```

## Tests

```bash
python -m pytest -q
```
