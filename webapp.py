#!/usr/bin/env python3
"""
webapp.py — browser UI for the BEP Support backtest.

    python webapp.py            # then open http://127.0.0.1:8050
    python webapp.py --port 9000 --host 0.0.0.0

The Upstox token typed into the page is used for that run only; it is not saved.
"""
import argparse
import csv
import io
import os
import threading
import uuid
from collections import OrderedDict
from dataclasses import asdict, fields
from datetime import datetime, time, timedelta

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from bep_support import config
from bep_support.config import StrategyParams
from bep_support.data_sources import CsvSource, UpstoxSource
from bep_support.engine import run_day
from bep_support.models import Trade
from bep_support.report import run_info_rows, signal_funnel, summarize, write_events_csv

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=os.path.join(HERE, "web"), static_url_path="/static")

_runs = OrderedDict()            # run_id -> {"trades", "events", "days"}
_runs_lock = threading.Lock()
MAX_RUNS = 10


def _weekdays(frm, to):
    d = datetime.strptime(frm, "%Y-%m-%d").date()
    end = datetime.strptime(to or frm, "%Y-%m-%d").date()
    out = []
    while d <= end:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _params_from(body: dict) -> StrategyParams:
    defaults = StrategyParams()
    kw = {}
    for f in fields(StrategyParams):
        if f.name not in body or body[f.name] in ("", None):
            continue
        val, cur = body[f.name], getattr(defaults, f.name)
        if isinstance(cur, bool):
            kw[f.name] = val if isinstance(val, bool) else str(val).lower() in ("1", "true", "yes")
        elif isinstance(cur, time):
            kw[f.name] = datetime.strptime(val, "%H:%M").time()
        else:
            kw[f.name] = type(cur)(val)
    return StrategyParams(**kw)


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/defaults")
def defaults():
    sample = os.path.join(HERE, "sample_data")
    return jsonify({
        "params": StrategyParams().as_dict(),
        "strike_range": config.STRIKE_RANGE,
        "csv_dir": sample,
        "csv_dates": CsvSource(sample).dates() if os.path.isdir(sample) else [],
        "token_in_env": bool(os.environ.get("UPSTOX_ACCESS_TOKEN")),
    })


@app.post("/api/run")
def run():
    body = request.get_json(force=True) or {}
    try:
        params = _params_from(body.get("params", {}))
    except (ValueError, TypeError) as e:
        return jsonify({"error": f"Bad parameter: {e}"}), 400
    strike_range = int(body.get("strike_range") or config.STRIKE_RANGE)

    if body.get("source") == "upstox":
        token = body.get("token") or os.environ.get("UPSTOX_ACCESS_TOKEN", "")
        if not token:
            return jsonify({"error": "Upstox needs an access token"}), 400
        if not body.get("from"):
            return jsonify({"error": "Choose a From date"}), 400
        source = UpstoxSource(token)
        dates = _weekdays(body["from"], body.get("to"))
    else:
        folder = body.get("csv_dir") or os.path.join(HERE, "sample_data")
        if not os.path.isdir(folder):
            return jsonify({"error": f"Folder not found: {folder}"}), 400
        source = CsvSource(folder)
        dates = (_weekdays(body["from"], body.get("to")) if body.get("from")
                 else source.dates())
    if not dates:
        return jsonify({"error": "No dates to run"}), 400

    trades, events, errors, days, per_day = [], [], [], {}, []
    for date in dates:
        try:
            day = source.load_day(date, strike_range=strike_range)
        except Exception as e:                      # keep going on a bad day
            errors.append(f"{date}: {e}")
            continue
        errors += [f"{date}: {e}" for e in day.errors]
        for e in day.errors:
            print(f"[warning] {date}: {e}")
        if not day.candles:
            continue
        t, ev = run_day(day, params)
        trades += t
        events += ev
        days[date] = day
        per_day.append({
            "date": date, "expiry": day.expiry, "underlying_open": day.underlying_open,
            "strikes": len(day.beps), "trades": len(t),
            "wins": sum(1 for x in t if x.net_pnl > 0),
            "points": round(sum(x.points for x in t), 2),
            "gross_pnl": round(sum(x.gross_pnl for x in t), 2),
            "charges": round(sum(x.charges for x in t), 2),
            "net_pnl": round(sum(x.net_pnl for x in t), 2),
            "stopped": next((e.detail for e in ev if e.kind == "day_limit"), ""),
        })

    run_id = uuid.uuid4().hex[:10]
    with _runs_lock:
        _runs[run_id] = {"trades": trades, "events": events, "days": days, "params": params,
                         "run_info": run_info_rows(
                             dates, "Upstox" if body.get("source") == "upstox" else f"CSV {folder}",
                             strike_range)}
        while len(_runs) > MAX_RUNS:
            _runs.popitem(last=False)

    # cumulative realised net P&L, in exit order
    equity, cum = [], 0.0
    by_exit = sorted(trades, key=lambda t: (t.date, t.exit_time, t.entry_time))
    for i, t in enumerate(by_exit, 1):
        cum += t.net_pnl
        equity.append({"n": i, "date": t.date, "time": t.exit_time,
                       "label": f"{t.strike}{t.option_type}", "points": t.points,
                       "net": t.net_pnl, "cum": round(cum, 2)})

    return jsonify({
        "run_id": run_id,
        "params": params.as_dict(),
        "dates": dates,
        "summary": summarize(trades, events),
        "funnel": signal_funnel(events),
        "per_day": per_day,
        "equity": equity,
        "trades": [asdict(t) for t in trades],
        "events": [asdict(e) for e in events],
        "errors": errors,
    })


@app.get("/api/candles/<run_id>")
def candles(run_id):
    run_ = _runs.get(run_id) or abort(404)
    date = request.args["date"]
    strike = int(request.args["strike"])
    opt = request.args["opt"].upper()
    day = run_["days"].get(date) or abort(404)
    cs = day.candles.get((strike, opt)) or []
    return jsonify({
        "bep": day.beps.get(strike),
        "candles": [{"t": c.hhmm, "o": c.open, "h": c.high, "l": c.low, "c": c.close} for c in cs],
        "trades": [asdict(t) for t in run_["trades"]
                   if t.date == date and t.strike == strike and t.option_type == opt],
        "events": [asdict(e) for e in run_["events"]
                   if e.date == date and e.strike == strike and e.option_type == opt],
    })


@app.get("/api/download/<run_id>/<name>")
def download(run_id, name):
    run_ = _runs.get(run_id) or abort(404)
    if name not in ("trades.csv", "events.csv"):
        abort(404)
    buf = io.StringIO()
    if name == "events.csv":
        write_events_csv(buf, run_["events"], run_["params"], run_["run_info"])
    else:
        w = csv.DictWriter(buf, fieldnames=[f.name for f in fields(Trade)])
        w.writeheader()
        for r in run_["trades"]:
            w.writerow(asdict(r))
    return send_file(io.BytesIO(buf.getvalue().encode()), mimetype="text/csv",
                     as_attachment=True, download_name=f"bep_support_{name}")


def main():
    ap = argparse.ArgumentParser(description="BEP Support backtest web UI")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    print(f"BEP Support backtest UI -> http://{a.host}:{a.port}")
    app.run(host=a.host, port=a.port, debug=a.debug)


if __name__ == "__main__":
    main()
