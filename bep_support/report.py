"""report.py — summary statistics and CSV export."""
import csv
import os
from collections import Counter, defaultdict
from dataclasses import asdict, fields

from .models import Event, Trade


def summarize(trades: list, events: list = ()) -> dict:
    """Win/loss, averages, profit factor and drawdown use NET P&L (after charges)."""
    n = len(trades)
    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl < 0]
    net = round(sum(t.net_pnl for t in trades), 2)
    equity = peak = dd = 0.0
    for t in trades:
        equity += t.net_pnl
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    gross_win = sum(t.net_pnl for t in wins)
    gross_loss = -sum(t.net_pnl for t in losses)
    by_day = defaultdict(float)
    for t in trades:
        by_day[t.date] += t.net_pnl
    stops = Counter("max_profit" if "max profit" in e.detail else "max_loss"
                    for e in events if e.kind == "day_limit")
    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "breakeven": n - len(wins) - len(losses),
        "win_rate_%": round(100 * len(wins) / n, 1) if n else 0.0,
        "total_points": round(sum(t.points for t in trades), 2),
        "gross_pnl": round(sum(t.gross_pnl for t in trades), 2),
        "charges": round(sum(t.charges for t in trades), 2),
        "net_pnl": net,
        "avg_net_per_trade": round(net / n, 2) if n else 0.0,
        "avg_win": round(gross_win / len(wins), 2) if wins else 0.0,
        "avg_loss": round(-gross_loss / len(losses), 2) if losses else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else None,
        "max_drawdown": round(dd, 2),
        "exit_reasons": dict(Counter(t.exit_reason for t in trades)),
        "entry_types": dict(Counter(t.entry_type for t in trades)),
        "rechecked_1m": sum(1 for t in trades if t.rechecked_1m),
        "days": len(by_day),
        "positive_days": sum(1 for v in by_day.values() if v > 0),
        "days_stopped_max_profit": stops.get("max_profit", 0),
        "days_stopped_max_loss": stops.get("max_loss", 0),
    }


def signal_funnel(events: list) -> dict:
    skip = ("exit", "trail", "day_limit", "recheck_1m", "recheck_missing", "sl_candle")
    return dict(Counter(e.kind for e in events if e.kind not in skip))


def print_summary(summary: dict, funnel: dict, out=print):
    out("\n=== BEP Support backtest summary ===")
    for k, v in summary.items():
        out(f"  {k:<22} {v}")
    out("  signal funnel          " + ", ".join(f"{k}={v}" for k, v in funnel.items()))


def write_csv(rows: list, cls, path: str):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=[fl.name for fl in fields(cls)])
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))


# (section, rule in words, setting name) — the order rules are listed in events.csv
RULES = [
    ("Entry", "Signal candle must be green (close > open)", "require_green"),
    ("Entry", "BEP tested from above only (a cross up from below is ignored)", "from_above"),
    ("Entry", "Ignore signal if it closes more than this above BEP (pts)", "max_signal_gap"),
    ("Entry", "Confirmation entry: buy at the next candle's close, only if it closes above BEP", "confirm_entry"),
    ("Entry", "Buy at next candle open (or confirmation close) if within BEP + (pts)", "entry_gap"),
    ("Entry", "Otherwise wait for price to come back to BEP + (pts)", "pullback_threshold"),
    ("Entry", "Pullback order stays live for (candles after the crossing candle)", "wait_candles"),
    ("Entry", "Ignore signal if its candle range (high - low) is more than (pts, 0 = off)", "max_signal_range"),
    ("Exit", "Target (pts above entry)", "target_points"),
    ("Exit", "Stop loss: SL candle close below BEP - (pts)", "sl_buffer"),
    ("Exit", "SL candle (minutes)", "sl_candle_minutes"),
    ("Exit", "Max SL (pts below entry, intrabar)", "max_sl_points"),
    ("Exit", "Trail stop to cost once price is up (pts)", "trail_trigger_points"),
    ("Exit", "Cost stop needs a 5-min close (instead of intrabar)", "trail_on_close"),
    ("Exit", "Re-check candles that hit both stop and target/trail with 1-min data", "recheck_with_1min"),
    ("Exit", "Skip the next signal on that strike after a Max SL exit", "skip_after_max_sl"),
    ("Session", "First signal from (candle start)", "first_signal_time"),
    ("Session", "No new signals after (candle start)", "last_signal_time"),
    ("Session", "Square off open trades on this candle", "square_off_time"),
    ("Risk", "Max trades per strike side per day", "max_trades_per_leg"),
    ("Risk", "Max trades per day, all strikes (0 = no limit)", "max_trades_per_day"),
    ("Risk", "One position at a time", "one_position_at_a_time"),
    ("Risk", "Max profit per day (Rs net, 0 = off)", "max_profit_per_day"),
    ("Risk", "Max loss per day (Rs net, 0 = off)", "max_loss_per_day"),
    ("Risk", "Square off open trades when a daily limit is hit", "square_off_on_day_limit"),
    ("Risk", "Lot size", "lot_size"),
    ("Risk", "Lots per trade", "lots"),
    ("Charges", "Brokerage per order (Rs)", "brokerage_per_order"),
    ("Charges", "STT on sell (%)", "stt_sell_pct"),
    ("Charges", "Exchange transaction charge (%)", "exchange_txn_pct"),
    ("Charges", "SEBI fee (Rs per crore)", "sebi_fee_per_crore"),
    ("Charges", "Stamp duty on buy (%)", "stamp_duty_buy_pct"),
    ("Charges", "GST (%)", "gst_pct"),
]


def rule_rows(params, run_info: dict = None) -> list:
    """[section, rule, setting, value] rows describing how a run was configured."""
    rows = [["Run", label, key, value] for key, label, value in (run_info or {}).get("rows", [])]
    values = params.as_dict()
    listed = set()
    for section, label, key in RULES:
        if key in values:
            rows.append([section, label, key, _fmt_value(values[key])])
            listed.add(key)
    for key, value in values.items():          # anything added later and not described yet
        if key not in listed:
            rows.append(["Other", key, key, _fmt_value(value)])
    return rows


def _fmt_value(v):
    if isinstance(v, bool):
        return "Yes" if v else "No"
    return v


def write_events_csv(f, events: list, params, run_info: dict = None):
    """events.csv: the rules used for the run, a blank row, then the event log."""
    w = csv.writer(f)
    w.writerow(["Rules used for this run"])
    w.writerow(["section", "rule", "setting", "value"])
    w.writerows(rule_rows(params, run_info))
    w.writerow([])
    names = [fl.name for fl in fields(Event)]
    w.writerow(names)
    for e in events:
        d = asdict(e)
        w.writerow([d[n] for n in names])


def run_info_rows(dates: list, source: str, strike_range) -> dict:
    span = f"{dates[0]} to {dates[-1]}" if len(dates) > 1 else (dates[0] if dates else "")
    return {"rows": [("dates", "Dates", span),
                     ("source", "Data source", source),
                     ("strike_range", "Strikes (ATM +/- N)", strike_range)]}


def export(trades: list, events: list, out_dir: str, params=None, run_info: dict = None):
    write_csv(trades, Trade, os.path.join(out_dir, "trades.csv"))
    epath = os.path.join(out_dir, "events.csv")
    if params is None:
        write_csv(events, Event, epath)
    else:
        os.makedirs(out_dir or ".", exist_ok=True)
        with open(epath, "w", newline="") as f:
            write_events_csv(f, events, params, run_info)
    return os.path.join(out_dir, "trades.csv"), epath
