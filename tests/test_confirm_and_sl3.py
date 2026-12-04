"""Confirmation entry and the 3-min SL candle."""
from datetime import datetime, timedelta

import pytest

from bep_support.config import StrategyParams
from bep_support.models import Candle
from bep_support.strategy import LegSim

BEP = 150.0
T0 = datetime(2026, 12, 1, 9, 15)


def bars(*ohlc, start=T0, step=5):
    return [Candle(start + timedelta(minutes=step * i), *map(float, x)) for i, x in enumerate(ohlc)]


def leg(candles, minutes=None, **kw):
    sim = LegSim(candles, BEP, StrategyParams(**kw), 25500, "CE", "2026-12-01",
                 (lambda: minutes) if minutes is not None else None)
    for i in range(len(candles)):
        sim.step(i)
    sim.finish()
    return sim.trades, [e.kind for e in sim.events]


# ------------------------------------------------------------ confirmation entry
def test_confirm_buys_at_close_and_skips_the_entry_candle_range():
    candles = bars((148, 153, 146, 152),    # 09:15 signal
                   (152, 154, 136, 153),    # 09:20 dips to 136 (would be Max SL 15 from 152) but closes 153
                   (153, 175, 152, 170))    # 09:25 target 173
    trades, _ = leg(candles, target_points=20)
    assert trades[0].exit_reason == "max_sl"                   # default: bought the 09:20 open
    trades, _ = leg(candles, confirm_entry=True, target_points=20)
    t = trades[0]
    assert (t.entry_type, t.entry_time, t.entry_price) == ("confirm_close", "09:20", 153.0)
    assert (t.exit_reason, t.exit_price) == ("target", 173.0)


def test_confirm_close_at_or_below_bep_means_no_trade():
    trades, kinds = leg(bars((148, 153, 146, 152), (152, 153, 140, 149), (149, 151, 148, 150)),
                        confirm_entry=True)
    assert trades == [] and "not_confirmed" in kinds


def test_confirm_close_too_high_waits_for_pullback():
    candles = bars((148, 153, 146, 152),    # signal
                   (152, 166, 151, 164),    # closes 164 > 160 -> wait for 155
                   (164, 165, 154, 158),    # pullback fill 155
                   (158, 160, 157, 159))
    trades, _ = leg(candles, confirm_entry=True)
    assert (trades[0].entry_type, trades[0].entry_time, trades[0].entry_price) == ("pullback", "09:25", 155.0)


# ------------------------------------------------------------ 3-min SL candle
FIVE = bars((148, 153, 146, 152),           # 09:15 signal
            (152, 154, 143, 147),           # 09:20 entry 152; 5-min close 147 >= 145 -> holds on 5-min
            (147, 150, 146, 149),
            (149, 150, 148, 149))
# 1-min bars from 09:20; the 3-min candle 09:21-09:24 closes at 144 (< 145)
ONE = bars((152, 154, 151, 153),            # 09:20 (closes the 09:18 3-min candle at 09:21)
           (153, 153, 146, 147),            # 09:21
           (147, 147, 143, 145),            # 09:22
           (145, 146, 143, 144),            # 09:23 -> 3-min close at 09:24 = 144
           (144, 148, 144, 147),            # 09:24
           *[(147, 149, 146, 148)] * 15, start=T0 + timedelta(minutes=5), step=1)


def test_5min_sl_candle_holds():
    trades, _ = leg(FIVE, ONE)
    assert trades[0].exit_reason == "eod"


def test_3min_sl_candle_exits_on_3min_close():
    trades, kinds = leg(FIVE, ONE, sl_candle_minutes=3)
    t = trades[0]
    assert (t.exit_reason, t.exit_price, t.exit_time) == ("sl_close", 144.0, "09:20")
    assert "sl_candle" in kinds


def test_3min_without_1min_data_falls_back_to_5min():
    trades, kinds = leg(FIVE, [], sl_candle_minutes=3)
    assert trades[0].exit_reason == "eod" and kinds.count("recheck_missing") == 1


def test_sl_candle_minutes_must_be_3_or_5():
    with pytest.raises(ValueError):
        StrategyParams(sl_candle_minutes=4)
