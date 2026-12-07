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
From above  (from_above, default on) BEP must be tested from above: the previous
            candle stayed clear above BEP (low > BEP; the 09:15 candle: opened
            above), or one candle closed below and the one before it was clear
            above. A cross up from below, or a touch right after one, is a
            breakout -> ignored_from_below (only a later pullback counts).
Range       (max_signal_range) signal candle HIGH - LOW above it -> ignore.
1-min       (recheck_with_1min) a candle that hits both a stop and the
            target/trail trigger is replayed on 1-min candles.
Confirm     (confirm_entry) enter at the CLOSE of the candle after the
            signal, only if it closes above BEP (else no trade).
SL candle   (sl_candle_minutes = 3) the close stop uses 3-min closes,
            replayed from 1-min data.
Skip        (skip_after_max_sl) after a Max SL exit, the next valid signal on
            the same leg is skipped; the one after that can trade.

Intrabar order is unknown on 5-min candles, so ties are resolved
conservatively: stops before target, and a trail armed on a candle only
protects from the NEXT candle on. On a pullback-fill candle the target and
trail are not checked (the high may have printed before the fill).
"""
from datetime import time, timedelta

from .config import CANDLE_MINUTES, StrategyParams
from .charges import trade_charges
from .models import Candle, Event, Trade

SESSION_OPEN = time(9, 15)       # the day's first 5-min candle
IDLE, PENDING, WAITING, IN_TRADE = "IDLE", "PENDING", "WAITING", "IN_TRADE"


def is_signal(c: Candle, bep: float, p: StrategyParams) -> bool:
    crossed = c.low <= bep < c.close
    return crossed and (c.close > c.open or not p.require_green)


def _next_to(a: Candle, b: Candle) -> bool:
    """Candle a is the 5-min candle just before b."""
    return a.ts + timedelta(minutes=CANDLE_MINUTES) == b.ts


def came_from_above(candles: list, i: int, bep: float, first_time) -> bool:
    """The price was above BEP before candle i (from_above rule, the BEP Upstox app's rule of 7 Dec 2026):
    the previous candle stayed clear above BEP (low > BEP: a pullback touch; a candle that broke out from
    below or touched BEP itself does not count), or only that one candle closed at / below BEP and the one
    before it was clear above BEP (failed breakdown). The day's first candle counts when it opened above
    BEP. Gaps in the 5-min sequence count as unknown (False)."""
    c = candles[i]

    def opened_above_first(k):
        return candles[k].ts.time() == first_time and candles[k].open > bep

    if opened_above_first(i):
        return True
    if i < 1 or not _next_to(candles[i - 1], c):
        return False
    prev = candles[i - 1]
    if prev.close > bep:
        return prev.low > bep                 # clear above; a breakout / touch candle is not "above"
    if opened_above_first(i - 1):
        return True
    return i >= 2 and _next_to(candles[i - 2], prev) and candles[i - 2].low > bep


class LegSim:
    """
    One leg (strike + CE/PE) stepped one candle at a time, so the engine can
    run many legs side by side and veto entries (one position at a time).
    """

    def __init__(self, candles: list, bep: float, p: StrategyParams,
                 strike: int = 0, option_type: str = "", date: str = "",
                 minute_loader=None):
        self.candles, self.bep, self.p = candles, bep, p
        self.minute_loader = minute_loader   # () -> [1-min Candle] for this leg
        self._minutes = None
        self._missing_logged = False
        self.strike, self.option_type, self.date = strike, option_type, date
        self.trades, self.events = [], []
        self.state = IDLE
        self.signal = None          # (index, candle) of the active signal
        self.trade = None
        self.trailed = False
        self.blocked_logged = False
        self.skip_next = False      # set by a Max SL exit when skip_after_max_sl is on

    # ------------------------------------------------------------ helpers
    def log(self, c, kind, detail):
        self.events.append(Event(self.date, self.strike, self.option_type, c.hhmm, kind, detail))

    def _cancel(self):
        self.state, self.signal, self.blocked_logged = IDLE, None, False

    def _blocked(self, c, reason):
        if not self.blocked_logged:
            self.log(c, "blocked", reason)
            self.blocked_logged = True

    def _open(self, c, price, entry_type):
        p, bep, sig = self.p, self.bep, self.signal[1]
        self.trade = Trade(
            date=self.date, strike=self.strike, option_type=self.option_type, bep=round(bep, 2),
            signal_time=sig.hhmm, signal_close=sig.close, entry_type=entry_type,
            entry_time=c.hhmm, entry_price=round(price, 2),
            initial_sl=round(bep - p.sl_buffer, 2),
            hard_sl=round(price - p.max_sl_points, 2),
            target=round(price + p.target_points, 2),
            signal_range=round(sig.high - sig.low, 2),
            entry_candle_range=round(c.high - c.low, 2),
        )
        self.trailed = False
        self.blocked_logged = False
        self.state = IN_TRADE
        self.log(c, "entry", f"{entry_type} @ {self.trade.entry_price}")

    def _close(self, c, price, reason):
        t = self.trade
        t.trailed = self.trailed
        qty = self.p.lot_size * self.p.lots
        fees = trade_charges(t.entry_price, round(price, 2), qty, self.p)["total"]
        t.close(c.hhmm, price, reason, qty, fees)
        self.trades.append(t)
        self.log(c, "exit", f"{reason} @ {t.exit_price} ({t.points:+.2f} pts, "
                            f"net Rs {t.net_pnl:+.2f} after Rs {t.charges:.2f} charges)")
        self.trade = None
        self.state = IDLE
        if reason == "max_sl" and self.p.skip_after_max_sl:
            self.skip_next = True

    def _manage(self, c, check_upside=True, fill_level=None):
        """Exit checks for the open trade on candle c.

        check_upside=False on a pullback-fill candle: its high may have printed
        before the fill, so target/trail are not checked (unless the 1-min
        re-check can see the order). fill_level is that pullback price.
        """
        p, e = self.p, self.trade.entry_price
        ambiguous = self._ambiguous(c, check_upside)
        three = p.sl_candle_minutes == 3
        if three or (p.recheck_with_1min and ambiguous):
            walked = self._walk_1m(c, fill_level, close_minutes=3 if three else None,
                                   verbose=ambiguous)
            if walked == "closed":
                return
            if walked == "open":
                if three:                    # close stops already checked on 3-min closes
                    if c.ts.time() >= p.square_off_time:
                        self._close(c, c.close, "eod")
                    return
                return self._close_checks(c)
            # no 1-min data: fall back to the conservative 5-min rules below
        # 1. intrabar stop: cost once trailed, else the max-SL cap
        if self.trailed and not p.trail_on_close and c.low <= e:
            return self._close(c, min(c.open, e), "trail_sl")
        hard = e - p.max_sl_points
        if c.low <= hard:
            return self._close(c, min(c.open, hard), "max_sl")
        # 2. target
        if check_upside and c.high >= e + p.target_points:
            return self._close(c, max(c.open, e + p.target_points), "target")
        # 3-5. candle-close stops, arm the trail, end of day
        self._close_checks(c, arm_trail=check_upside)

    def _close_checks(self, c, arm_trail=False):
        p, e = self.p, self.trade.entry_price
        # 3. candle-close stops
        if c.close < self.bep - p.sl_buffer:
            return self._close(c, c.close, "trail_sl" if self.trailed else "sl_close")
        if self.trailed and p.trail_on_close and c.close <= e:
            return self._close(c, c.close, "trail_sl")
        # 4. arm the trail (effective from the next candle)
        if arm_trail and not self.trailed and c.high >= e + p.trail_trigger_points:
            self.trailed = True
            self.log(c, "trail", f"high {c.high} >= {e + p.trail_trigger_points:.2f}, SL -> cost {e}")
        # 5. end of day
        if c.ts.time() >= p.square_off_time:
            self._close(c, c.close, "eod")

    # ------------------------------------------------------------ 1-min re-check
    def _stop_level(self):
        p, e = self.p, self.trade.entry_price
        if self.trailed and not p.trail_on_close:
            return e, "trail_sl"
        return e - p.max_sl_points, "max_sl"

    def _ambiguous(self, c, check_upside):
        """Does this candle's order of high and low change the result?"""
        p, e = self.p, self.trade.entry_price
        up = e + (p.target_points if self.trailed else min(p.target_points, p.trail_trigger_points))
        if c.high < up:
            return False
        stop, _ = self._stop_level()
        return c.low <= stop or not check_upside

    def _minute_bars(self, c):
        if self._minutes is None:
            try:
                self._minutes = list(self.minute_loader()) if self.minute_loader else []
            except Exception as ex:          # network or file problem: fall back
                self._minutes = []
                self._missing_logged = True
                self.log(c, "recheck_missing", f"1-min data unavailable: {ex}; using 5-min rules")
        end = c.ts + timedelta(minutes=CANDLE_MINUTES)
        return [b for b in self._minutes if c.ts <= b.ts < end]

    def _walk_1m(self, c, fill_level=None, close_minutes=None, verbose=True):
        """Replay candle c minute by minute. Returns "closed", "open" or None (no data).

        close_minutes=3: also apply the candle-close stops on every 3-min close
        (3-min candles start at 09:15, so they close at 09:18, 09:21, ...).
        """
        bars = self._minute_bars(c)
        if not bars:
            if not self._missing_logged:
                self._missing_logged = True
                self.log(c, "recheck_missing", "no 1-min candles; using 5-min rules")
            return None
        p, t, bep = self.p, self.trade, self.bep
        e = t.entry_price
        start, upside = 0, True
        if fill_level is not None:           # pullback: start at the fill minute
            start = next((k for k, b in enumerate(bars) if b.low <= fill_level), 0)
            upside = False                   # the fill minute's high may be before the fill
        if verbose:
            t.rechecked_1m = True
        note = (lambda b, msg: self.log(c, "recheck_1m", f"1-min {b.hhmm}: {msg}")) if verbose \
            else (lambda b, msg: None)
        for b in bars[start:]:
            stop, reason = self._stop_level()
            if b.low <= stop:
                note(b, f"low {b.low} hit {reason} {stop:.2f} first")
                self._close(c, min(b.open, stop), reason)
                return "closed"
            if upside and b.high >= e + p.target_points:
                note(b, f"high {b.high} hit target first")
                self._close(c, max(b.open, e + p.target_points), "target")
                return "closed"
            if close_minutes:
                end = b.ts + timedelta(minutes=1)
                since_open = (end - end.replace(hour=9, minute=15)).seconds // 60
                if since_open % close_minutes == 0:
                    when = f"{close_minutes}-min candle closing {end:%H:%M}"
                    if b.close < bep - p.sl_buffer:
                        self.log(c, "sl_candle", f"{when} closed {b.close} < {bep - p.sl_buffer:.2f}")
                        self._close(c, b.close, "trail_sl" if self.trailed else "sl_close")
                        return "closed"
                    if self.trailed and p.trail_on_close and b.close <= e:
                        self.log(c, "sl_candle", f"{when} closed {b.close} <= cost {e}")
                        self._close(c, b.close, "trail_sl")
                        return "closed"
            if upside and not self.trailed and b.high >= e + p.trail_trigger_points:
                self.trailed = True          # protects from the next minute on
                self.log(c, "trail", f"1-min {b.hhmm}: high {b.high} >= "
                                     f"{e + p.trail_trigger_points:.2f}, SL -> cost {e}")
            upside = True
        if verbose:
            self.log(c, "recheck_1m", "1-min replay: no intrabar exit on this candle")
        return "open"

    # ------------------------------------------------------------ step
    def step(self, i: int, block: str = None):
        """Process candle i. A `block` reason vetoes any new entry on this candle."""
        c, p, bep = self.candles[i], self.p, self.bep
        reprocess = True
        while reprocess:
            reprocess = False

            if self.state == IDLE:
                if (len(self.trades) < p.max_trades_per_leg
                        and p.first_signal_time <= c.ts.time() <= p.last_signal_time
                        and i + 1 < len(self.candles)
                        and is_signal(c, bep, p)):
                    gap = c.close - bep
                    rng = c.high - c.low
                    if p.from_above and not came_from_above(self.candles, i, bep, SESSION_OPEN):
                        self.log(c, "ignored_from_below",
                                 f"close {c.close}, BEP {bep}: crossed up from below (not a test of BEP from "
                                 "above), a breakout - ignored")
                    elif gap > p.max_signal_gap:
                        self.log(c, "ignored_gap",
                                 f"close {c.close} is {gap:.2f} above BEP {bep} (> {p.max_signal_gap})")
                    elif p.max_signal_range > 0 and rng > p.max_signal_range:
                        self.log(c, "ignored_range",
                                 f"candle range {rng:.2f} (high {c.high} - low {c.low}) > {p.max_signal_range}")
                    elif self.skip_next:
                        self.skip_next = False
                        self.log(c, "skipped_after_max_sl",
                                 f"close {c.close}, BEP {bep}: first signal after a Max SL exit, skipped")
                    else:
                        self.signal = (i, c)
                        self.state = PENDING
                        self.log(c, "signal", f"close {c.close}, BEP {bep}, gap {gap:.2f}")

            elif self.state == PENDING:          # first candle after the signal
                if c.ts.time() >= p.square_off_time:
                    self.log(c, "no_pullback", "square-off time reached before entry")
                    self._cancel()
                elif p.confirm_entry:
                    # wait for this candle to CLOSE above BEP; trade starts after it
                    if c.close <= bep:
                        self.log(c, "not_confirmed", f"close {c.close} <= BEP {bep}")
                        self._cancel()
                    elif c.close - bep <= p.entry_gap:
                        if block is None:
                            self._open(c, c.close, "confirm_close")
                        else:
                            self._blocked(c, block)
                            self._cancel()
                    else:
                        self.state = WAITING    # closed too high: pullback from the next candle
                elif c.open < bep - p.sl_buffer:
                    self.log(c, "opened_below_sl", f"open {c.open} < {bep - p.sl_buffer:.2f}")
                    self._cancel()
                    reprocess = True        # this candle may itself be a new signal
                elif c.open - bep <= p.entry_gap:
                    if block is None:
                        self._open(c, c.open, "next_open")
                        self._manage(c)     # filled at the open: whole candle counts
                    else:
                        self._blocked(c, block)
                        self._cancel()      # the open has passed; signal dropped
                else:
                    self.state = WAITING
                    reprocess = True        # same candle may already pull back

            elif self.state == WAITING:
                limit = bep + p.pullback_threshold
                if c.ts.time() >= p.square_off_time:
                    self.log(c, "no_pullback", "square-off time reached while waiting")
                    self._cancel()
                elif c.low <= limit and block is None:
                    self._open(c, min(c.open, limit), "pullback")
                    self._manage(c, check_upside=False, fill_level=limit)
                else:
                    if c.low <= limit:
                        self._blocked(c, block)    # keeps waiting while the window lasts
                    if i - self.signal[0] >= p.wait_candles:
                        self.log(c, "no_pullback",
                                 f"low {c.low} never filled at {limit:.2f} within {p.wait_candles} candle(s)")
                        self._cancel()

            elif self.state == IN_TRADE:
                self._manage(c)

    def force_close(self, i: int, reason: str):
        """Close an open trade at the close of candle i (e.g. daily-limit square-off)."""
        if self.state == IN_TRADE and self.trade is not None:
            c = self.candles[i]
            self._close(c, c.close, reason)

    def finish(self):
        """Close a trade still open when the data ends (before square-off)."""
        if self.state == IN_TRADE and self.trade is not None:
            last = self.candles[-1]
            self._close(last, last.close, "eod")


def run_leg(candles: list, bep: float, p: StrategyParams,
            strike: int = 0, option_type: str = "", date: str = ""):
    """Run one leg on its own. Returns (trades, events)."""
    sim = LegSim(candles, bep, p, strike, option_type, date)
    for i in range(len(candles)):
        sim.step(i)
    sim.finish()
    return sim.trades, sim.events
