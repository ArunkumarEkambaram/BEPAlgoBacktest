"""Max profit / max loss per day (net of charges) stop new trades for the day."""
from datetime import datetime, timedelta

from bep_support.config import StrategyParams
from bep_support.engine import run_day
from bep_support.models import Candle, DayData
from bep_support.report import summarize

FLAT = (156, 158, 155, 157)


def bars(*ohlc):
    t0 = datetime(2026, 12, 1, 9, 15)
    return [Candle(t0 + timedelta(minutes=5 * i), *map(float, x)) for i, x in enumerate(ohlc)]


def day(legs):
    d = DayData(date="2026-12-01", expiry="2026-12-08", underlying_open=25500.0)
    for (strike, opt), candles in legs.items():
        d.beps[strike] = 150.0
        d.candles[(strike, opt)] = candles
    return d


# A: 09:15 signal, buy 09:20 @152, 09:25 hits target 182 -> +30 pts (+Rs 1,950 gross)
WIN = bars((148, 153, 146, 152), (152, 160, 151, 158), (158, 185, 157, 180), FLAT, FLAT, FLAT, FLAT)
# A': same but loses: buy 152, 09:25 closes 143 < 145 -> -9 pts
LOSS = bars((148, 153, 146, 152), (152, 153, 147, 148), (148, 149, 140, 143), FLAT, FLAT, FLAT, FLAT)
# B: signals 09:30, would buy 09:35 open 152
LATE = bars((160, 162, 158, 161), (161, 162, 159, 160), (160, 161, 158, 159), (155, 156, 149, 152),
            (152, 156, 151, 155), FLAT, FLAT)


def test_max_profit_stops_new_trades():
    p = StrategyParams(max_profit_per_day=1500)
    trades, events = run_day(day({(25500, "CE"): WIN, (25600, "PE"): LATE}), p)
    assert [t.strike for t in trades] == [25500]
    stop = [e for e in events if e.kind == "day_limit"]
    assert stop and stop[0].time == "09:25" and "max profit" in stop[0].detail
    assert any(e.kind == "blocked" and e.strike == 25600 and "day stopped" in e.detail for e in events)
    assert summarize(trades, events)["days_stopped_max_profit"] == 1


def test_max_loss_stops_new_trades():
    p = StrategyParams(max_loss_per_day=500)
    trades, events = run_day(day({(25500, "CE"): LOSS, (25600, "PE"): LATE}), p)
    assert [t.strike for t in trades] == [25500] and trades[0].net_pnl < -500
    assert any(e.kind == "day_limit" and "max loss" in e.detail for e in events)


def test_limit_not_reached_keeps_trading():
    p = StrategyParams(max_profit_per_day=5000, max_loss_per_day=5000)
    trades, events = run_day(day({(25500, "CE"): WIN, (25600, "PE"): LATE}), p)
    assert sorted(t.strike for t in trades) == [25500, 25600]
    assert not any(e.kind == "day_limit" for e in events)


def test_limits_off_by_default():
    trades, _ = run_day(day({(25500, "CE"): LOSS, (25600, "PE"): LATE}), StrategyParams())
    assert len(trades) == 2


def test_open_trade_runs_to_its_own_exit_after_stop():
    # B is already in trade (09:20) when A's loss hits the limit at 09:25: B keeps running.
    running = bars((148, 153, 146, 152), (152, 156, 151, 155), (155, 158, 154, 157), FLAT, FLAT, FLAT, FLAT)
    p = StrategyParams(max_loss_per_day=500)
    trades, _ = run_day(day({(25500, "CE"): LOSS, (25600, "CE"): running}), p)
    b = [t for t in trades if t.strike == 25600][0]
    assert b.exit_reason == "eod"


RUNNING = bars((148, 153, 146, 152), (152, 156, 151, 155), (155, 158, 154, 157), FLAT, FLAT, FLAT, FLAT)


def test_square_off_closes_open_trades_on_max_loss():
    # LOSS exits 09:25 and hits the limit; RUNNING (in since 09:20) closes at the 09:25 close.
    p = StrategyParams(max_loss_per_day=500, square_off_on_day_limit=True)
    trades, _ = run_day(day({(25500, "CE"): LOSS, (25600, "CE"): RUNNING}), p)
    b = [t for t in trades if t.strike == 25600][0]
    assert (b.exit_reason, b.exit_time, b.exit_price) == ("day_limit", "09:25", 157.0)


def test_square_off_on_max_profit():
    p = StrategyParams(max_profit_per_day=1500, square_off_on_day_limit=True)
    trades, _ = run_day(day({(25500, "CE"): WIN, (25600, "CE"): RUNNING}), p)
    b = [t for t in trades if t.strike == 25600][0]
    assert (b.exit_reason, b.exit_time) == ("day_limit", "09:25")


def test_square_off_uses_last_candle_when_leg_has_a_gap():
    gappy = RUNNING[:2] + RUNNING[3:]          # no 09:25 candle for this leg
    p = StrategyParams(max_loss_per_day=500, square_off_on_day_limit=True)
    trades, _ = run_day(day({(25500, "CE"): LOSS, (25600, "CE"): gappy}), p)
    b = [t for t in trades if t.strike == 25600][0]
    assert (b.exit_reason, b.exit_time, b.exit_price) == ("day_limit", "09:20", 155.0)


def test_square_off_does_nothing_without_a_limit_hit():
    p = StrategyParams(max_loss_per_day=50000, square_off_on_day_limit=True)
    trades, _ = run_day(day({(25500, "CE"): LOSS, (25600, "CE"): RUNNING}), p)
    assert all(t.exit_reason != "day_limit" for t in trades)


def test_max_trades_per_day_caps_all_strikes():
    legs = {(25400 + 50 * k, "CE"): RUNNING for k in range(5)}
    trades, events = run_day(day(legs), StrategyParams(max_trades_per_day=3))
    assert len(trades) == 3
    assert sum(e.kind == "blocked" and "max trades per day" in e.detail for e in events) == 2


def test_max_trades_per_day_zero_means_no_limit():
    legs = {(25400 + 50 * k, "CE"): RUNNING for k in range(5)}
    trades, _ = run_day(day(legs), StrategyParams(max_trades_per_day=0))
    assert len(trades) == 5


def test_default_is_ten_trades_per_day():
    assert StrategyParams().max_trades_per_day == 10
