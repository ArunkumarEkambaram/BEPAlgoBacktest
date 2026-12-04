"""Skip the next signal on a strike after a Max SL exit (checkbox, off by default)."""
from datetime import datetime, timedelta

from bep_support.config import StrategyParams
from bep_support.models import Candle
from bep_support.strategy import run_leg

BEP = 150.0
SIG = (148, 153, 146, 152)                          # signal, close 152
MAX_SL = [(152, 154, 146, 147), (147, 148, 130, 135)]  # entry 152, max SL at 137
WIN = [(152.5, 165, 151, 164), (164, 185, 163, 180)]   # entry 152.5, target 182.5


def bars(*ohlc):
    t0 = datetime(2026, 12, 1, 9, 15)
    return [Candle(t0 + timedelta(minutes=5 * i), *map(float, x)) for i, x in enumerate(ohlc)]


def run(candles, **kw):
    return run_leg(candles, BEP, StrategyParams(max_trades_per_leg=5, **kw), 25500, "CE", "2026-12-01")


CANDLES = bars(SIG, *MAX_SL, SIG, *WIN, SIG, *WIN, (180, 181, 179, 180))


def test_off_by_default_re_enters_on_next_signal():
    trades, events = run(CANDLES)
    assert [t.exit_reason for t in trades][:2] == ["max_sl", "target"]
    assert trades[1].signal_time == "09:30"
    assert "skipped_after_max_sl" not in [e.kind for e in events]


def test_on_skips_only_the_next_signal():
    trades, events = run(CANDLES, skip_after_max_sl=True)
    assert [t.exit_reason for t in trades] == ["max_sl", "target"]
    assert [e.time for e in events if e.kind == "skipped_after_max_sl"] == ["09:30"]
    assert trades[1].signal_time == "09:45"      # the signal after the skipped one trades


def test_other_exits_do_not_trigger_skip():
    sl_close = [(152, 154, 147, 149), (149, 150, 142, 144)]   # SL on close 144, not max SL
    trades, events = run(bars(SIG, *sl_close, SIG, *WIN, (180, 181, 179, 180)),
                         skip_after_max_sl=True)
    assert [t.exit_reason for t in trades] == ["sl_close", "target"]
    assert "skipped_after_max_sl" not in [e.kind for e in events]
