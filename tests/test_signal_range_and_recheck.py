"""Signal-candle range filter and the 1-min re-check of stop-vs-target candles."""
import os
from datetime import datetime, timedelta

from bep_support.config import StrategyParams
from bep_support.data_sources import CsvSource
from bep_support.engine import run_day
from bep_support.models import Candle
from bep_support.strategy import run_leg, LegSim

BEP = 150.0
T0 = datetime(2026, 12, 1, 9, 15)


def bars(*ohlc, start=T0, step=5):
    return [Candle(start + timedelta(minutes=step * i), *map(float, x)) for i, x in enumerate(ohlc)]


def kinds(ev):
    return [e.kind for e in ev]


def leg(candles, minutes=None, **kw):
    p = StrategyParams(**kw)
    sim = LegSim(candles, BEP, p, 25500, "CE", "2026-12-01",
                 (lambda: minutes) if minutes is not None else None)
    for i in range(len(candles)):
        sim.step(i)
    sim.finish()
    return sim.trades, sim.events


# ------------------------------------------------------------ range filter
def test_wide_signal_candle_is_ignored():
    candles = bars((148, 170, 140, 152), (152, 156, 151, 155), (155, 158, 154, 157))  # range 30
    trades, events = run_leg(candles, BEP, StrategyParams(max_signal_range=20))
    assert trades == [] and "ignored_range" in kinds(events)
    trades, _ = run_leg(candles, BEP, StrategyParams())       # off by default
    assert len(trades) == 1 and trades[0].signal_range == 30.0


# ------------------------------------------------------------ 1-min re-check
# signal 09:15, entry 09:20 at 152.5; the 09:20 candle reaches both 140.5 (Max SL 12) and 172.5 (target 20)
FIVE = bars((148, 153, 146, 152), (152.5, 175, 139, 160), (160, 161, 159, 160))
RULES = dict(max_sl_points=12, target_points=20, trail_trigger_points=20)


def minutes(*ohlc):
    return bars(*ohlc, start=T0 + timedelta(minutes=5), step=1)


def test_without_recheck_stop_is_assumed_first():
    trades, _ = leg(FIVE, **RULES)
    assert trades[0].exit_reason == "max_sl"


def test_recheck_target_first():
    m = minutes((152.5, 160, 152, 159), (159, 175, 158, 170), (170, 171, 150, 151),
                (151, 152, 139, 141), (141, 160, 140, 160))
    trades, events = leg(FIVE, m, recheck_with_1min=True, **RULES)
    t = trades[0]
    assert (t.exit_reason, t.exit_price, t.rechecked_1m) == ("target", 172.5, True)
    assert "recheck_1m" in kinds(events)


def test_recheck_stop_first():
    m = minutes((152.5, 153, 139, 141), (141, 175, 140, 170), (170, 171, 160, 165),
                (165, 166, 160, 161), (161, 162, 159, 160))
    trades, _ = leg(FIVE, m, recheck_with_1min=True, **RULES)
    assert (trades[0].exit_reason, trades[0].exit_price) == ("max_sl", 140.5)


def test_recheck_trail_then_cost_stop():
    # up 20 (trail to cost) but not 25 target, then down through cost and Max SL
    m = minutes((152.5, 173, 152, 172), (172, 173, 145, 146), (146, 147, 139, 140),
                (140, 141, 139, 140), (140, 141, 139, 140))
    candles = bars((148, 153, 146, 152), (152.5, 173, 139, 140), (140, 141, 139, 140))
    trades, _ = leg(candles, m, recheck_with_1min=True, max_sl_points=12,
                    target_points=25, trail_trigger_points=20)
    assert (trades[0].exit_reason, trades[0].exit_price) == ("trail_sl", 152.5)


def test_recheck_pullback_candle_can_hit_target_after_fill():
    # signal close 161 -> wait for 155; the 09:20 candle fills at 155 then runs to 175
    candles = bars((148, 162, 146, 161), (161, 176, 154, 174), (174, 174.5, 173, 174))
    m = minutes((161, 162, 154, 156), (156, 166, 155, 165), (165, 176, 164, 174),
                (174, 175, 172, 174), (174, 175, 173, 174))
    trades, _ = leg(candles, None, target_points=20)
    assert trades[0].exit_reason == "eod"                 # 5-min: target not checked on fill candle
    trades, _ = leg(candles, m, recheck_with_1min=True, target_points=20)
    assert (trades[0].entry_price, trades[0].exit_reason, trades[0].exit_price) == (155.0, "target", 175.0)


def test_recheck_without_data_falls_back():
    trades, events = leg(FIVE, [], recheck_with_1min=True, **RULES)
    assert trades[0].exit_reason == "max_sl" and "recheck_missing" in kinds(events)


def test_csv_source_feeds_1min_candles(tmp_path):
    d = tmp_path / "2026-12-01"
    d.mkdir()
    (d / "bep.csv").write_text("strike,bep\n25500,150\n")
    hdr = "timestamp,strike,option_type,open,high,low,close\n"
    (d / "candles.csv").write_text(hdr + "".join(
        f"{c.ts:%Y-%m-%d %H:%M},25500,CE,{c.open},{c.high},{c.low},{c.close}\n" for c in FIVE))
    m = minutes((152.5, 160, 152, 159), (159, 175, 158, 170), (170, 171, 150, 151),
                (151, 152, 139, 141), (141, 160, 140, 160))
    (d / "candles_1m.csv").write_text(hdr + "".join(
        f"{c.ts:%Y-%m-%d %H:%M},25500,CE,{c.open},{c.high},{c.low},{c.close}\n" for c in m))
    day = CsvSource(str(tmp_path)).load_day("2026-12-01")
    trades, _ = run_day(day, StrategyParams(recheck_with_1min=True, **RULES))
    assert trades[0].exit_reason == "target" and trades[0].rechecked_1m
