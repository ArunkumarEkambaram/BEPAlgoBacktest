"""engine.py — run the BEP Support strategy over every leg of one or more days."""
from .config import StrategyParams
from .models import DayData
from .strategy import run_leg


def run_day(day: DayData, params: StrategyParams):
    """Each strike's CE and PE are traded independently against the strike's BEP."""
    trades, events = [], []
    for (strike, opt), candles in sorted(day.candles.items()):
        bep = day.beps.get(strike)
        if bep is None or len(candles) < 2:
            continue
        t, e = run_leg(candles, bep, params, strike, opt, day.date)
        trades += t
        events += e
    trades.sort(key=lambda t: (t.entry_time, t.strike, t.option_type))
    events.sort(key=lambda e: (e.time, e.strike, e.option_type))
    return trades, events


def run_days(source, dates, params: StrategyParams, strike_range=None, log=print):
    all_trades, all_events, errors = [], [], []
    for date in dates:
        day = source.load_day(date, strike_range=strike_range)
        for err in day.errors:
            errors.append(f"{date}: {err}")
        if not day.candles:
            log(f"{date}: no candles — skipped")
            continue
        trades, events = run_day(day, params)
        pts = sum(t.points for t in trades)
        log(f"{date}: expiry {day.expiry or '-'}, {len(day.beps)} strikes, "
            f"{len(trades)} trade(s), {pts:+.2f} pts")
        all_trades += trades
        all_events += events
    return all_trades, all_events, errors
