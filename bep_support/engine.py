"""engine.py — run the BEP Support strategy over every leg of one or more days."""
from .config import StrategyParams
from .data_sources import atm_strike
from .models import DayData, Event
from .strategy import IDLE, IN_TRADE, PENDING, WAITING, LegSim

_PRIORITY = {PENDING: 0, WAITING: 1, IDLE: 2}   # next-open fills before intrabar pullbacks


def run_day(day: DayData, params: StrategyParams):
    """Each strike's CE and PE are traded against the strike's BEP."""
    sims = []
    for (strike, opt), candles in sorted(day.candles.items()):
        bep = day.beps.get(strike)
        if bep is not None and len(candles) >= 2:
            loader = None
            if day.minute_loader is not None:
                loader = (lambda s=strike, o=opt: day.minute_loader(s, o))
            sims.append(LegSim(candles, bep, params, strike, opt, day.date, loader))

    day_events = _run(sims, day, params)
    for s in sims:
        s.finish()

    trades = sorted((t for s in sims for t in s.trades),
                    key=lambda t: (t.entry_time, t.strike, t.option_type))
    events = sorted([e for s in sims for e in s.events] + day_events,
                    key=lambda e: (e.time, e.strike, e.option_type))
    return trades, events


def _run(sims, day, p: StrategyParams):
    """
    Step every leg candle by candle, so legs can block each other:

    * Max trades per day: once that many trades have been entered (all
      strikes together), no new entry that day.
    * One position at a time: the slot is busy for a whole candle if any trade
      is open at its start (a trade that exits on a candle frees the slot from
      the next candle).
    * Daily max profit / max loss: checked on realised NET P&L after every
      exit. Once hit, no new entry from that candle on. Trades already open
      run to their own exit, or, with square_off_on_day_limit, are closed at
      that candle's close.

    When several legs could enter on the same candle: next-open entries beat
    pullback fills, then the strike nearest ATM, then CE before PE.
    """
    atm = atm_strike(day.underlying_open) if day.underlying_open else None
    index = [{c.ts: i for i, c in enumerate(s.candles)} for s in sims]
    timeline = sorted({ts for ix in index for ts in ix})
    day_events = []
    stopped = None

    def rank(k):
        s = sims[k]
        return (_PRIORITY.get(s.state, 3),
                abs(s.strike - atm) if atm is not None else 0,
                s.strike, s.option_type)

    def check_limits(ts):
        nonlocal stopped
        if stopped:
            return
        net = sum(t.net_pnl for s in sims for t in s.trades)
        if p.max_profit_per_day > 0 and net >= p.max_profit_per_day:
            stopped = f"max profit per day reached (net Rs {net:,.2f} >= {p.max_profit_per_day:,.0f})"
        elif p.max_loss_per_day > 0 and net <= -p.max_loss_per_day:
            stopped = f"max loss per day reached (net Rs {net:,.2f} <= -{p.max_loss_per_day:,.0f})"
        if stopped:
            day_events.append(Event(day.date, 0, "DAY", ts.strftime("%H:%M"), "day_limit", stopped))

    for ts in timeline:
        busy = any(s.state == IN_TRADE for s in sims)
        here = [k for k in range(len(sims)) if ts in index[k]]
        for k in [k for k in here if sims[k].state == IN_TRADE]:
            sims[k].step(index[k][ts])
        check_limits(ts)
        for k in sorted((k for k in here if sims[k].state != IN_TRADE), key=rank):
            s = sims[k]
            taken = sum(len(x.trades) + (x.state == IN_TRADE) for x in sims)
            if stopped:
                block = "day stopped: " + stopped
            elif p.max_trades_per_day > 0 and taken >= p.max_trades_per_day:
                block = f"max trades per day reached ({p.max_trades_per_day})"
            elif p.one_position_at_a_time and busy:
                block = "another position is open (one position at a time)"
            else:
                block = None
            before = len(s.trades)
            s.step(index[k][ts], block)
            if s.state == IN_TRADE or len(s.trades) > before:
                busy = True
            if len(s.trades) > before:          # entered and exited on this candle
                check_limits(ts)
        if stopped and p.square_off_on_day_limit:
            # close every trade still open at this candle's close
            for k, s in enumerate(sims):
                if s.state != IN_TRADE:
                    continue
                i = index[k].get(ts)
                if i is None:                   # no candle at ts: use the last one before
                    i = max((j for t, j in index[k].items() if t < ts), default=None)
                if i is not None:
                    s.force_close(i, "day_limit")
    return day_events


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
        net = sum(t.net_pnl for t in trades)
        stop = next((e.detail for e in events if e.kind == "day_limit"), "")
        log(f"{date}: expiry {day.expiry or '-'}, {len(day.beps)} strikes, "
            f"{len(trades)} trade(s), {pts:+.2f} pts, net Rs {net:+,.2f}"
            + (f" — {stop}" if stop else ""))
        all_trades += trades
        all_events += events
    return all_trades, all_events, errors
