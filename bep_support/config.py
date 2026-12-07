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
    # BEP must be tested FROM ABOVE (the live BEP Upstox app's rule, user 6 Dec 2026): the previous candle
    # closed above BEP (a pullback touch; the 09:15 candle counts when it OPENED above BEP), or exactly one
    # candle closed at / below BEP and the candle before it closed above BEP (a failed breakdown).
    # A cross up from below (e.g. below BEP all morning, then a close above) is a breakout -> ignored.
    from_above: bool = True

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
    # Stop: an SL candle CLOSES below BEP - sl_buffer -> exit at that close.
    sl_buffer: float = 5.0
    # SL candle size in minutes: 5 (the strategy's own candles) or 3.
    # 3 checks the close stop on 3-min closes (09:18, 09:21, ...), built from
    # 1-min data; the open trade is then managed minute by minute.
    sl_candle_minutes: int = 5
    # Hard cap on loss: exit intrabar at entry - max_sl_points.
    max_sl_points: float = 15.0
    # Once HIGH reaches entry + trail_trigger_points, the stop moves to cost.
    trail_trigger_points: float = 20.0
    # False: cost stop is hit intrabar (LOW <= cost, exit at cost).
    # True : cost stop needs a 5-min CLOSE <= cost (exit at that close).
    trail_on_close: bool = False
    # Signal-candle volatility filter: ignore a signal whose candle range
    # (HIGH - LOW) is more than this many points. 0 = off. A wide signal
    # candle usually means the next candle is wide too, and a 12-15 pt Max SL
    # sits inside its noise.
    max_signal_range: float = 0.0
    # Confirmation entry: instead of buying the next candle's OPEN, wait for
    # that candle to CLOSE above BEP. Close within BEP + entry_gap -> buy at
    # that close; close higher -> wait for the pullback to BEP +
    # pullback_threshold; close at/below BEP -> no trade ("not_confirmed").
    confirm_entry: bool = False
    # True: when one 5-min candle reaches both a stop (Max SL / cost) and the
    # target or trail trigger, fetch that leg's 1-min candles and replay the
    # candle minute by minute to see which came first. Also lets a pullback
    # fill candle reach its target/trail after the fill minute. Off: the stop
    # is assumed to come first (conservative).
    recheck_with_1min: bool = False
    # True: after a Max SL exit, the next signal on that same strike + side
    # is skipped (logged as "skipped_after_max_sl"); the one after can trade.
    skip_after_max_sl: bool = False

    # ---- Session / risk ----
    max_trades_per_leg: int = 2           # per strike+side per day
    max_trades_per_day: int = 10          # all strikes together; 0 = no limit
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
    lot_size: int = 65                    # NIFTY lot size
    lots: int = 1                         # quantity = lots x lot_size

    # ---- Daily limits, in rupees of NET P&L (after charges). 0 = off ----
    # Once the day's realised net P&L reaches +max_profit_per_day or
    # -max_loss_per_day, no new trade is taken that day.
    max_profit_per_day: float = 0.0
    max_loss_per_day: float = 0.0
    # True: when either daily limit is hit, also close every open trade at
    # the close of that candle. False: open trades run to their own exit.
    square_off_on_day_limit: bool = False

    # ---- Trade charges (Indian index options; check your broker's rates) ----
    brokerage_per_order: float = 20.0     # Rs per executed order (2 per trade)
    stt_sell_pct: float = 0.1             # % of SELL premium turnover
    exchange_txn_pct: float = 0.03503     # % of premium turnover, both sides (NSE)
    sebi_fee_per_crore: float = 10.0      # Rs per Rs 1 crore turnover, both sides
    stamp_duty_buy_pct: float = 0.003     # % of BUY premium turnover
    gst_pct: float = 18.0                 # on brokerage + exchange + SEBI fees

    def __post_init__(self):
        if self.sl_candle_minutes not in (3, 5):
            raise ValueError("sl_candle_minutes must be 3 or 5")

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
