#!/usr/bin/env python3
"""
run_backtest.py — command-line runner for the BEP Support backtest.

Offline (CSV):
    python run_backtest.py --csv sample_data
Upstox:
    export UPSTOX_ACCESS_TOKEN=...
    python run_backtest.py --upstox --from 2026-11-03 --to 2026-11-28

Any strategy parameter can be overridden, e.g. --target-points 25 --wait-candles 2
"""
import argparse
import os
import sys
from dataclasses import fields
from datetime import date, datetime, time, timedelta

from bep_support import config
from bep_support.config import StrategyParams
from bep_support.data_sources import CsvSource, UpstoxSource
from bep_support.engine import run_days
from bep_support.report import export, print_summary, run_info_rows, signal_funnel, summarize


def _weekdays(frm: str, to: str):
    d = datetime.strptime(frm, "%Y-%m-%d").date()
    end = datetime.strptime(to, "%Y-%m-%d").date()
    while d <= end:
        if d.weekday() < 5:
            yield d.isoformat()
        d += timedelta(days=1)


def _hhmm(s: str) -> time:
    return datetime.strptime(s, "%H:%M").time()


def _bool(s: str) -> bool:
    return s.lower() in ("1", "true", "yes", "y")


def build_parser():
    ap = argparse.ArgumentParser(description="Backtest the BEP Support strategy (single legs).")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", metavar="DIR", help="folder of <YYYY-MM-DD>/ CSV day folders")
    src.add_argument("--upstox", action="store_true", help="fetch data from Upstox")
    ap.add_argument("--token", default=os.environ.get("UPSTOX_ACCESS_TOKEN", ""),
                    help="Upstox access token (default: $UPSTOX_ACCESS_TOKEN)")
    ap.add_argument("--dates", nargs="*", help="explicit dates YYYY-MM-DD")
    ap.add_argument("--from", dest="frm", help="first date (weekdays only)")
    ap.add_argument("--to", help="last date (default: --from)")
    ap.add_argument("--strike-range", type=int, default=config.STRIKE_RANGE,
                    help=f"ATM +/- N strikes (default {config.STRIKE_RANGE})")
    ap.add_argument("--out", default="results", help="output folder for trades.csv / events.csv")

    g = ap.add_argument_group("strategy parameters")
    defaults = StrategyParams()
    for f in fields(StrategyParams):
        val = getattr(defaults, f.name)
        conv = {bool: _bool, int: int, float: float, time: _hhmm}[type(val)]
        shown = val.strftime("%H:%M") if isinstance(val, time) else val
        g.add_argument("--" + f.name.replace("_", "-"), type=conv, default=val,
                       help=f"default {shown}")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    params = StrategyParams(**{f.name: getattr(args, f.name) for f in fields(StrategyParams)})

    if args.csv:
        source = CsvSource(args.csv)
        dates = args.dates or (list(_weekdays(args.frm, args.to or args.frm))
                               if args.frm else source.dates())
    else:
        if not args.token:
            sys.exit("Upstox needs --token or $UPSTOX_ACCESS_TOKEN")
        source = UpstoxSource(args.token)
        if args.dates:
            dates = args.dates
        elif args.frm:
            dates = list(_weekdays(args.frm, args.to or args.frm))
        else:
            dates = [date.today().isoformat()]

    print("Parameters:", params.as_dict())
    trades, events, errors = run_days(source, dates, params, strike_range=args.strike_range)
    for e in errors:
        print("  warning:", e)

    print_summary(summarize(trades, events), signal_funnel(events))
    src = f"CSV {args.csv}" if args.csv else "Upstox"
    tpath, epath = export(trades, events, args.out, params,
                          run_info_rows(dates, src, args.strike_range))
    print(f"\nTrades -> {tpath}\nEvents -> {epath}")


if __name__ == "__main__":
    main()
