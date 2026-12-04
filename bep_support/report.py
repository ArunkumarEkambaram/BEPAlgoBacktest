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
        "days": len(by_day),
        "positive_days": sum(1 for v in by_day.values() if v > 0),
        "days_stopped_max_profit": stops.get("max_profit", 0),
        "days_stopped_max_loss": stops.get("max_loss", 0),
    }


def signal_funnel(events: list) -> dict:
    return dict(Counter(e.kind for e in events if e.kind not in ("exit", "trail", "day_limit")))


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


def export(trades: list, events: list, out_dir: str):
    write_csv(trades, Trade, os.path.join(out_dir, "trades.csv"))
    write_csv(events, Event, os.path.join(out_dir, "events.csv"))
    return os.path.join(out_dir, "trades.csv"), os.path.join(out_dir, "events.csv")
