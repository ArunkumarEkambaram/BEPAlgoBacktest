"""
config.py — every tunable number of the BEP Support strategy in one place.

All prices are option premium points. Change values here, or override them
per run from the command line (see run_backtest.py --help).
"""
from dataclasses import dataclass, asdict
from datetime import time


@dataclass
class StrategyParams:
    # ---- Signal: a 5-min candle that crosses above BEP and closes above it ----
    # Candle LOW <= BEP and CLOSE > BEP.  Set require_green=True to also
    # demand CLOSE > OPEN.
    require_green: bool = False

    # Ignore the signal when the signal candle closes more than this above BEP.
    #   BEP 150, close 166 -> 16 > 15 -> ignored.
    max_signal_gap: float = 15.0

    # ---- Entry ----
    # Next candle OPEN within this many points above BEP -> buy at that open.
    #   BEP 150, next open 152  -> buy 152.
    entry_gap: float = 10.0
    # Otherwise wait for LTP to come back to BEP + pullback_threshold and buy
    # there (limit order).  BEP 150 -> buy at 155.
    pullback_threshold: float = 5.0
    # How many candles after the signal (BEP-cross) candle the pullback order
    # stays live. 3 = signal at 09:15 -> may fill on 09:20, 09:25 or 09:30;
    # still not back near BEP by then -> no order (case d).
    wait_candles: int = 3

    # ---- Exit ----
    target_points: float = 30.0
    # Stop: a 5-min candle CLOSES below BEP - sl_buffer -> exit at that close.
    sl_buffer: float = 5.0
    # Hard cap on loss: exit intrabar at entry - max_sl_points.
    max_sl_points: float = 15.0
    # Once HIGH reaches entry + trail_trigger_points, the stop moves to cost.
    trail_trigger_points: float = 20.0
    # False: cost stop is hit intrabar (LOW <= cost, exit at cost).
    # True : cost stop needs a 5-min CLOSE <= cost (exit at that close).
    trail_on_close: bool = False

    # ---- Session / risk ----
    max_trades_per_leg: int = 2           # per strike+side per day
    # True: while one trade is running, no other strike/side may enter.
    # Signals that come up meanwhile are logged as "blocked". A pullback
    # order can still fill later in its waiting window once the slot is free.
    one_position_at_a_time: bool = False
    # Signals are only taken from candles starting between these times.
    # Set first_signal_time to 09:20 to skip the 09:15 candle (e.g. on a big
    # gap-up / gap-down open).
    first_signal_time: time = time(9, 15)
    last_signal_time: time = time(15, 0)  # no new signals after this candle start
    square_off_time: time = time(15, 15)  # close any open trade on this candle's close
    lot_size: int = 65                    # NIFTY lot size, for rupee P&L

    def as_dict(self) -> dict:
        d = asdict(self)
        d["first_signal_time"] = self.first_signal_time.strftime("%H:%M")
        d["last_signal_time"] = self.last_signal_time.strftime("%H:%M")
        d["square_off_time"] = self.square_off_time.strftime("%H:%M")
        return d


# ---- Universe ----
STRIKE_INTERVAL = 50          # NIFTY strike spacing
STRIKE_RANGE = 5              # ATM +/- this many strikes are backtested
CANDLE_MINUTES = 5
NIFTY_INDEX_KEY = "NSE_INDEX|Nifty 50"
