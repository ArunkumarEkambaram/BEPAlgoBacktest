"""
strategy.py — the BEP Support rules for ONE leg (one strike, CE or PE) on ONE day.

Pure functions: no API calls, no I/O. Feed it the day's 5-min candles and the
strike's BEP; it returns the trades taken and an event log.

Rules (defaults from config.StrategyParams, example BEP = 150)
---------------------------------------------------------------
Signal      A candle with LOW <= BEP and CLOSE > BEP (crossed above, closed above).
Filter      CLOSE - BEP > 15 (close > 165)              -> ignore the signal.
Entry       Decided on the NEXT candle:
              OPEN - BEP <= 10 (open <= 160)            -> buy at that OPEN.       (case a)
              OPEN - BEP >  10                          -> wait for LTP to come to
                                                           BEP + 5 (155) and buy there. (case c)
              not back to 155 within 3 candles of the
              signal candle (`wait_candles`)            -> no order.              (case d)
              OPEN already below BEP - 5 (145)          -> no order (setup broken).
Stop loss   5-min CLOSE below BEP - 5 (145)             -> exit at that close.
Max SL      LOW <= entry - 15                           -> exit at entry - 15 (intrabar).
Target      HIGH >= entry + 30                          -> exit at entry + 30.
Trail       HIGH >= entry + 20 (152.5 -> 172.5)         -> stop moves to cost (152.5).
EOD         Any open trade is closed at the square-off candle's close.

Intrabar order is unknown on 5-min candles, so ties are resolved
conservatively: stops before target, and a trail armed on a candle only
protects from the NEXT candle on. On a pullback-fill candle the target and
trail are not checked (the high may have printed before the fill).
"""
from .config import StrategyParams
from .models import Candle, Event, Trade

IDLE, PENDING, WAITING, IN_TRADE = "IDLE", "PENDING", "WAITING", "IN_TRADE"


def is_signal(c: Candle, bep: float, p: StrategyParams) -> bool:
    crossed = c.low <= bep < c.close
    return crossed and (c.close > c.open or not p.require_green)


def run_leg(candles: list, bep: float, p: StrategyParams,
            strike: int = 0, option_type: str = "", date: str = ""):
    """Returns (trades, events) for one leg."""
    trades, events = [], []
    state = IDLE
    signal = None          # (index, candle) of the active signal
    trade = None
    trailed = False

    def log(c, kind, detail):
        events.append(Event(date, strike, option_type, c.hhmm, kind, detail))

    def open_trade(c, price, entry_type):
        nonlocal trade, trailed, state
        sig = signal[1]
        trade = Trade(
            date=date, strike=strike, option_type=option_type, bep=round(bep, 2),
            signal_time=sig.hhmm, signal_close=sig.close, entry_type=entry_type,
            entry_time=c.hhmm, entry_price=round(price, 2),
            initial_sl=round(bep - p.sl_buffer, 2),
            hard_sl=round(price - p.max_sl_points, 2),
            target=round(price + p.target_points, 2),
        )
        trailed = False
        state = IN_TRADE
        log(c, "entry", f"{entry_type} @ {trade.entry_price}")

    def close_trade(c, price, reason):
        nonlocal trade, state
        trade.trailed = trailed
        trade.close(c.hhmm, price, reason, p.lot_size)
        trades.append(trade)
        log(c, "exit", f"{reason} @ {trade.exit_price} ({trade.points:+.2f})")
        trade = None
        state = IDLE

    def manage(c, check_upside=True):
        """Exit checks for an open trade on candle c. Returns True if closed."""
        nonlocal trailed
        e = trade.entry_price
        # 1. intrabar stop: cost once trailed, else the max-SL cap
        if trailed and not p.trail_on_close:
            if c.low <= e:
                close_trade(c, min(c.open, e), "trail_sl")
                return True
        hard = e - p.max_sl_points
        if c.low <= hard:
            close_trade(c, min(c.open, hard), "max_sl")
            return True
        # 2. target
        if check_upside and c.high >= e + p.target_points:
            close_trade(c, max(c.open, e + p.target_points), "target")
            return True
        # 3. candle-close stops
        if c.close < bep - p.sl_buffer:
            close_trade(c, c.close, "trail_sl" if trailed else "sl_close")
            return True
        if trailed and p.trail_on_close and c.close <= e:
            close_trade(c, c.close, "trail_sl")
            return True
        # 4. arm the trail (effective from the next candle)
        if check_upside and not trailed and c.high >= e + p.trail_trigger_points:
            trailed = True
            log(c, "trail", f"high {c.high} >= {e + p.trail_trigger_points:.2f}, SL -> cost {e}")
        # 5. end of day
        if c.ts.time() >= p.square_off_time:
            close_trade(c, c.close, "eod")
            return True
        return False

    for i, c in enumerate(candles):
        reprocess = True
        while reprocess:
            reprocess = False

            if state == IDLE:
                if (len(trades) < p.max_trades_per_leg
                        and p.first_signal_time <= c.ts.time() <= p.last_signal_time
                        and i + 1 < len(candles)
                        and is_signal(c, bep, p)):
                    gap = c.close - bep
                    if gap > p.max_signal_gap:
                        log(c, "ignored_gap",
                            f"close {c.close} is {gap:.2f} above BEP {bep} (> {p.max_signal_gap})")
                    else:
                        signal = (i, c)
                        state = PENDING
                        log(c, "signal", f"close {c.close}, BEP {bep}, gap {gap:.2f}")

            elif state == PENDING:          # first candle after the signal
                if c.ts.time() >= p.square_off_time:
                    log(c, "no_pullback", "square-off time reached before entry")
                    state, signal = IDLE, None
                elif c.open < bep - p.sl_buffer:
                    log(c, "opened_below_sl", f"open {c.open} < {bep - p.sl_buffer:.2f}")
                    state, signal = IDLE, None
                    reprocess = True        # this candle may itself be a new signal
                elif c.open - bep <= p.entry_gap:
                    open_trade(c, c.open, "next_open")
                    manage(c)               # filled at the open: whole candle counts
                else:
                    state = WAITING
                    reprocess = True        # same candle may already pull back

            elif state == WAITING:
                limit = bep + p.pullback_threshold
                if c.ts.time() >= p.square_off_time:
                    log(c, "no_pullback", "square-off time reached while waiting")
                    state, signal = IDLE, None
                elif c.low <= limit:
                    open_trade(c, min(c.open, limit), "pullback")
                    manage(c, check_upside=False)
                elif i - signal[0] >= p.wait_candles:
                    log(c, "no_pullback",
                        f"low {c.low} never reached {limit:.2f} within {p.wait_candles} candle(s)")
                    state, signal = IDLE, None

            elif state == IN_TRADE:
                manage(c)

    if state == IN_TRADE and trade is not None:     # data ended before square-off
        close_trade(candles[-1], candles[-1].close, "eod")
    return trades, events
