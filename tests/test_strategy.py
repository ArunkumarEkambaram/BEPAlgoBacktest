"""Scenario tests for the BEP Support rules, using the 25500CE, BEP 150 examples."""
from datetime import datetime, timedelta

import pytest

from bep_support.config import StrategyParams
from bep_support.models import Candle
from bep_support.strategy import run_leg

BEP = 150.0
P = StrategyParams()


def bars(*ohlc, start="09:15"):
    t0 = datetime.strptime(f"2026-12-01 {start}", "%Y-%m-%d %H:%M")
    return [Candle(t0 + timedelta(minutes=5 * i), *map(float, x)) for i, x in enumerate(ohlc)]


def run(candles, params=P):
    return run_leg(candles, BEP, params, 25500, "CE", "2026-12-01")


def kinds(events):
    return [e.kind for e in events]


# ---------------------------------------------------------------- entry rules
def test_a_close_152_enters_on_next_candle_open():
    trades, _ = run(bars(
        (148, 153, 146, 152),    # 09:15 crosses BEP, closes 152 -> signal
        (152.5, 158, 151, 156),  # 09:20 open 152.5 <= 160 -> buy at open
        (156, 160, 155, 159),
    ))
    t = trades[0]
    assert (t.entry_type, t.entry_time, t.entry_price) == ("next_open", "09:20", 152.5)
    assert t.exit_reason == "eod" or t.exit_time is not None


def test_b_close_above_165_is_ignored():
    trades, events = run(bars(
        (148, 167, 146, 166),    # closes 166 -> 16 above BEP -> ignore
        (166, 170, 154, 157),    # dipping to 155 later does not fill: no order is pending
        (152, 155, 151, 154),
    ))
    assert trades == []
    assert "ignored_gap" in kinds(events)


def test_close_exactly_165_is_allowed():
    _, events = run(bars((148, 166, 146, 165), (158, 160, 157, 159), (159, 160, 158, 159)))
    assert "ignored_gap" not in kinds(events)


def test_c_close_161_waits_for_pullback_to_155():
    trades, _ = run(bars(
        (148, 162, 146, 161),    # signal, close 161
        (161, 163, 154, 157),    # open 161 > 160 -> wait; low 154 <= 155 -> buy 155
        (157, 160, 156, 158),
    ))
    t = trades[0]
    assert (t.entry_type, t.entry_time, t.entry_price) == ("pullback", "09:20", 155.0)


def test_d_no_pullback_within_3_candles_means_no_order():
    trades, events = run(bars(
        (148, 162, 146, 161),    # 09:15 signal, close 161
        (161, 170, 158, 168),    # 09:20 never reaches 155
        (168, 169, 157, 160),    # 09:25 not yet
        (160, 163, 156, 162),    # 09:30 3rd candle, still not 155 -> order cancelled
        (162, 163, 154, 156),    # 09:35 too late
        (156, 158, 155, 157),
    ))
    assert trades == []
    assert "no_pullback" in kinds(events)


def test_c_pullback_on_third_candle_fills():
    trades, _ = run(bars(
        (148, 162, 146, 161),    # 09:15 signal
        (161, 170, 158, 168),    # 09:20
        (168, 169, 157, 160),    # 09:25
        (160, 161, 153, 157),    # 09:30 3rd candle reaches 155 -> buy 155
        (157, 160, 156, 158),
    ))
    assert (trades[0].entry_type, trades[0].entry_time, trades[0].entry_price) == ("pullback", "09:30", 155.0)


def test_wait_candles_can_be_shortened():
    candles = bars((148, 162, 146, 161), (161, 170, 158, 168), (168, 169, 154, 156),
                   (156, 158, 155, 157))
    trades, _ = run(candles, StrategyParams(wait_candles=1))
    assert trades == []


def test_close_below_bep_is_not_a_signal():
    trades, events = run(bars((152, 153, 148, 149), (149, 151, 148, 150), (150, 151, 149, 150)))
    assert trades == [] and events == []


# ---------------------------------------------------------------- exits
def test_sl_on_candle_close_below_145():
    trades, _ = run(bars(
        (148, 153, 146, 152),
        (152, 154, 147, 149),    # entry 152; close 149 is above 145 -> hold
        (149, 150, 143, 146),    # low 143 below 145 but close 146 -> hold (close based)
        (146, 147, 142, 144),    # close 144 < 145 -> exit 144
        (144, 145, 140, 141),
    ))
    t = trades[0]
    assert (t.exit_reason, t.exit_time, t.exit_price, t.points) == ("sl_close", "09:30", 144.0, -8.0)


def test_max_sl_caps_loss_at_15_points():
    trades, _ = run(bars(
        (148, 153, 146, 152),
        (152, 154, 146, 147),    # entry 152
        (147, 148, 130, 135),    # low 130 <= 137 -> exit at 137 (max SL 15)
        (135, 136, 130, 131),
    ))
    t = trades[0]
    assert (t.exit_reason, t.exit_price, t.points) == ("max_sl", 137.0, -15.0)


def test_target_30_points():
    trades, _ = run(bars(
        (148, 153, 146, 152),
        (152.5, 165, 151, 164),  # entry 152.5
        (164, 185, 163, 180),    # high 185 >= 182.5 -> target
        (180, 181, 179, 180),
    ))
    t = trades[0]
    assert (t.exit_reason, t.exit_price, t.points) == ("target", 182.5, 30.0)


def test_trail_to_cost_after_20_points():
    trades, events = run(bars(
        (148, 153, 146, 152),
        (152.5, 160, 151, 158),  # entry 152.5
        (158, 173, 157, 170),    # high 173 >= 172.5 -> SL to cost 152.5
        (170, 171, 150, 151),    # low 150 <= 152.5 -> exit at cost
        (151, 152, 149, 150),
    ))
    t = trades[0]
    assert t.trailed and (t.exit_reason, t.exit_price, t.points) == ("trail_sl", 152.5, 0.0)
    assert "trail" in kinds(events)


def test_no_trail_below_20_points():
    trades, _ = run(bars(
        (148, 153, 146, 152),
        (152.5, 160, 151, 158),
        (158, 172, 157, 170),    # high 172 < 172.5 -> no trail
        (170, 171, 150, 151),    # back to 150, close 151 >= 145 -> still holding
        (151, 152, 149, 150),
    ))
    assert trades[0].exit_reason == "eod" and not trades[0].trailed


def test_eod_square_off():
    candles = bars((148, 153, 146, 152), (152, 156, 151, 155), (155, 158, 154, 157),
                   (157, 158, 156, 157), (157, 159, 156, 158), (158, 159, 157, 158),
                   start="14:55")   # 14:55 signal, 15:00 entry, 15:15 square-off
    trades, _ = run(candles)
    assert (trades[0].exit_reason, trades[0].exit_time, trades[0].exit_price) == ("eod", "15:15", 158.0)


def test_no_new_signal_after_last_signal_time():
    trades, _ = run(bars((148, 153, 146, 152), (152, 156, 151, 155), (155, 158, 154, 157),
                         start="15:10"))
    assert trades == []


def test_re_entry_after_exit_is_capped():
    sig = (148, 153, 146, 152)
    loss = [(152, 153, 147, 148), (148, 149, 140, 143)]   # entry 152, SL close 143
    candles = bars(sig, *loss, sig, *loss, sig, *loss, (150, 151, 149, 150))
    trades, _ = run(candles)
    assert len(trades) == P.max_trades_per_leg == 2


def test_pnl_is_net_of_charges():
    # entry 152.5, exit 182.5 (target), 1 lot x 65 = 65 qty
    trades, _ = run(bars((148, 153, 146, 152), (152.5, 165, 151, 164), (164, 185, 163, 180),
                         (180, 181, 179, 180)))
    t = trades[0]
    # buy 9,912.50  sell 11,862.50  turnover 21,775
    # brokerage 40 + STT 11.8625 + exchange 7.6278 + SEBI 0.0218 + stamp 0.2974
    # + GST 18% of (40 + 7.6278 + 0.0218) = 8.5769   -> 68.39
    assert (t.qty, t.gross_pnl, t.charges, t.net_pnl) == (65, 1950.0, 68.39, 1881.61)


def test_lots_multiply_quantity():
    trades, _ = run(bars((148, 153, 146, 152), (152.5, 165, 151, 164), (164, 185, 163, 180),
                         (180, 181, 179, 180)), StrategyParams(lots=2))
    assert (trades[0].qty, trades[0].gross_pnl) == (130, 3900.0)


def test_zero_rates_mean_no_charges():
    free = StrategyParams(brokerage_per_order=0, stt_sell_pct=0, exchange_txn_pct=0,
                          sebi_fee_per_crore=0, stamp_duty_buy_pct=0, gst_pct=0)
    trades, _ = run(bars((148, 153, 146, 152), (152.5, 165, 151, 164), (164, 185, 163, 180),
                         (180, 181, 179, 180)), free)
    assert trades[0].charges == 0 and trades[0].net_pnl == trades[0].gross_pnl


def test_no_entry_on_or_after_square_off_candle():
    params = StrategyParams(last_signal_time=datetime.strptime("15:20", "%H:%M").time())
    trades, events = run(bars((148, 153, 146, 152), (152, 156, 151, 155), (155, 158, 154, 157),
                              start="15:10"), params)
    assert trades == [] and "no_pullback" in kinds(events)


def test_first_signal_time_skips_opening_candle():
    candles = bars((148, 153, 146, 152),    # 09:15 cross — skipped
                   (152, 156, 151, 155),    # 09:20 no cross
                   (155, 158, 149, 153),    # 09:25 cross -> signal
                   (153, 157, 152, 156),    # 09:30 entry at open 153
                   (156, 158, 155, 157))
    skip = StrategyParams(first_signal_time=datetime.strptime("09:20", "%H:%M").time())
    trades, events = run(candles, skip)
    assert [e.time for e in events if e.kind == "signal"] == ["09:25"]
    assert (trades[0].entry_time, trades[0].entry_price) == ("09:30", 153.0)

    trades, _ = run(candles)                 # default 09:15: opening candle counts
    assert trades[0].signal_time == "09:15"
