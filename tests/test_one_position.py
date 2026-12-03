"""'One position at a time': no new entry while another trade is running."""
from datetime import datetime, timedelta

from bep_support.config import StrategyParams
from bep_support.engine import run_day
from bep_support.models import Candle, DayData

ON = StrategyParams(one_position_at_a_time=True)
OFF = StrategyParams()
FLAT = (156, 158, 155, 157)


def bars(*ohlc):
    t0 = datetime(2026, 12, 1, 9, 15)
    return [Candle(t0 + timedelta(minutes=5 * i), *map(float, x)) for i, x in enumerate(ohlc)]


def day(legs, underlying_open=25500.0):
    d = DayData(date="2026-12-01", expiry="2026-12-08", underlying_open=underlying_open)
    for (strike, opt), candles in legs.items():
        d.beps[strike] = 150.0
        d.candles[(strike, opt)] = candles
    return d


# A: signal 09:15, in trade from 09:20 to EOD.  B: signal 09:20, would buy 09:25 open.
A = bars((148, 153, 146, 152), (152, 156, 151, 155), FLAT, FLAT, FLAT)
B = bars((145, 149, 144, 148), (148, 153, 146, 152), (152, 156, 151, 155), FLAT, FLAT)


def test_second_order_blocked_while_first_runs():
    trades, events = run_day(day({(25500, "CE"): A, (25600, "PE"): B}), ON)
    assert [(t.strike, t.entry_time) for t in trades] == [(25500, "09:20")]
    assert any(e.kind == "blocked" and e.strike == 25600 for e in events)


def test_checkbox_off_trades_both():
    trades, _ = run_day(day({(25500, "CE"): A, (25600, "PE"): B}), OFF)
    assert sorted(t.strike for t in trades) == [25500, 25600]


def test_same_candle_tie_goes_to_strike_nearest_atm():
    legs = {(25400, "CE"): A, (25500, "PE"): A, (25500, "CE"): A}
    trades, _ = run_day(day(legs, underlying_open=25490), ON)
    assert [(t.strike, t.option_type) for t in trades] == [(25500, "CE")]


def test_waiting_pullback_fills_after_running_trade_exits():
    first = bars((148, 153, 146, 152),      # 09:15 signal
                 (152, 153, 147, 148),      # 09:20 buy 152
                 (148, 149, 140, 143),      # 09:25 close 143 < 145 -> SL exit
                 FLAT, FLAT, FLAT)
    second = bars((145, 149, 144, 148),
                  (147, 162, 146, 161),     # 09:20 signal, close 161 -> wait for 155
                  (161, 162, 154, 158),     # 09:25 reaches 155 but slot busy -> blocked
                  (158, 160, 154, 157),     # 09:30 slot free -> buy 155
                  FLAT, FLAT)
    trades, events = run_day(day({(25500, "CE"): first, (25600, "CE"): second}), ON)
    got = [(t.strike, t.entry_time, t.entry_price) for t in trades]
    assert got == [(25500, "09:20", 152.0), (25600, "09:30", 155.0)]
    assert any(e.kind == "blocked" and e.time == "09:25" for e in events)
