"""
charges.py — trade charges for a bought-then-sold index option.

Defaults (config.StrategyParams) are typical NSE index-option rates;
brokers differ, so every rate is a setting.

    turnover_buy  = entry premium x qty
    turnover_sell = exit premium  x qty
    brokerage     = brokerage_per_order x 2
    STT           = stt_sell_pct      % of turnover_sell
    exchange      = exchange_txn_pct  % of (turnover_buy + turnover_sell)
    SEBI          = sebi_fee_per_crore per 1e7 of total turnover
    stamp duty    = stamp_duty_buy_pct % of turnover_buy
    GST           = gst_pct % of (brokerage + exchange + SEBI)
"""


def trade_charges(entry: float, exit_: float, qty: int, p) -> dict:
    buy, sell = entry * qty, exit_ * qty
    turnover = buy + sell
    brokerage = 2 * p.brokerage_per_order
    stt = sell * p.stt_sell_pct / 100
    exchange = turnover * p.exchange_txn_pct / 100
    sebi = turnover * p.sebi_fee_per_crore / 1e7
    stamp = buy * p.stamp_duty_buy_pct / 100
    gst = (brokerage + exchange + sebi) * p.gst_pct / 100
    parts = {"brokerage": brokerage, "stt": stt, "exchange": exchange,
             "sebi": sebi, "stamp": stamp, "gst": gst}
    parts = {k: round(v, 2) for k, v in parts.items()}
    parts["total"] = round(brokerage + stt + exchange + sebi + stamp + gst, 2)
    return parts
