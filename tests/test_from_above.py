"""BEP tested from above only (the BEP Upstox app's rule, user 6 Dec 2026; tightened 7 Dec), BEP 150."""
from datetime import datetime, timedelta

import pytest

from bep_support.config import StrategyParams
from bep_support.models import Candle
from bep_support.strategy import run_leg

pytestmark = pytest.mark.from_above
BEP = 150.0


def bars(*ohlc, start="09:15"):
    t0 = datetime.strptime(f"2026-12-03 {start}", "%Y-%m-%d %H:%M")
    return [Candle(t0 + timedelta(minutes=5 * i), *map(float, x)) for i, x in enumerate(ohlc)]


def kinds(candles, **kw):
    _, events = run_leg(candles, BEP, StrategyParams(**kw), 25800, "PE", "2026-12-03")
    return [(e.time, e.kind) for e in events if e.kind in ("signal", "ignored_from_below")]


def test_cross_from_below_is_ignored():
    # below BEP from the open, then crosses up (3 Dec 09:45 case)
    k = kinds(bars((148, 149, 140, 141), (141, 145, 139, 144), (144, 152, 143, 151), (151, 155, 150, 154)))
    assert k == [("09:25", "ignored_from_below")]


def test_rule_off_takes_it():
    k = kinds(bars((148, 149, 140, 141), (141, 145, 139, 144), (144, 152, 143, 151), (151, 155, 150, 154)),
              from_above=False)
    assert k == [("09:25", "signal")]


def test_pullback_touch_from_above_red_candle():
    # 4 Dec 10:45: previous candle closed above, red candle wicks below BEP and closes above
    k = kinds(bars((160, 162, 155, 158), (158, 159, 148, 152), (152, 156, 151, 155), start="10:40"))
    assert k == [("10:45", "signal")]


def test_one_candle_dip_is_a_failed_breakdown():
    # 1 Dec: above, one close below, back above
    k = kinds(bars((160, 162, 152, 155), (155, 156, 146, 148), (148, 154, 145, 153), (153, 156, 152, 155)))
    assert k == [("09:25", "signal")]


def test_two_candles_below_is_a_breakout():
    k = kinds(bars((160, 162, 152, 155), (155, 156, 146, 148), (148, 149, 145, 147), (147, 153, 146, 152),
                   (152, 154, 151, 153)))
    assert k == [("09:30", "ignored_from_below")]


def test_0915_open_above():
    assert kinds(bars((155, 156, 149, 152), (152, 154, 151, 153))) == [("09:15", "signal")]
    assert kinds(bars((148, 156, 147, 152), (152, 154, 151, 153))) == [("09:15", "ignored_from_below")]


def test_dip_on_0915_opened_above_then_reclaim():
    # 09:15 opened above BEP, closed below; 09:20 closes back above -> failed breakdown
    assert kinds(bars((155, 156, 146, 148), (148, 153, 147, 152), (152, 154, 151, 153))) == [("09:20", "signal")]


def test_touch_right_after_a_breakout_is_ignored():
    # 7 Dec 25750CE: below, breakout candle (crosses up), next candle touches BEP: not from above
    k = kinds(bars((145, 147, 140, 141), (141, 152, 140, 151), (151, 156, 149, 155), (155, 157, 153, 156),
                   start="09:20"))
    assert k == [("09:25", "ignored_from_below"), ("09:30", "ignored_from_below")]


def test_pullback_after_a_breakout_with_a_clear_candle_between():
    # 7 Dec 25750PE: breakout, a candle clear above BEP, then the pullback touch -> support
    k = kinds(bars((145, 147, 140, 141), (141, 152, 140, 151), (151, 158, 152, 157), (157, 158, 149, 153),
                   (153, 156, 152, 155), start="09:20"))
    assert k == [("09:25", "ignored_from_below"), ("09:35", "signal")]


def test_failed_breakdown_needs_a_clear_candle_before_the_dip():
    # breakout candle, one close below, back above: the candle before the dip was not clear of BEP
    k = kinds(bars((145, 147, 140, 141), (141, 152, 140, 151), (151, 152, 146, 148), (148, 154, 145, 153),
                   (153, 156, 152, 155), start="09:20"))
    assert k == [("09:25", "ignored_from_below"), ("09:35", "ignored_from_below")]
