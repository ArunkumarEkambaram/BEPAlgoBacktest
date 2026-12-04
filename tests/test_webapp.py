"""Smoke test: the browser API runs a backtest on the sample data."""
import os

import webapp

SAMPLE = os.path.join(os.path.dirname(__file__), "..", "sample_data")


def test_run_and_leg_chart():
    c = webapp.app.test_client()
    assert c.get("/").status_code == 200
    assert c.get("/api/defaults").get_json()["params"]["wait_candles"] == 3

    r = c.post("/api/run", json={"source": "csv", "csv_dir": SAMPLE,
                                 "params": {"wait_candles": "3"}}).get_json()
    assert r["summary"]["trades"] == len(r["trades"]) > 0
    s = r["summary"]
    assert round(s["gross_pnl"] - s["charges"], 2) == s["net_pnl"]
    assert r["equity"][-1]["cum"] == s["net_pnl"]
    pull = [t for t in r["trades"] if t["entry_type"] == "pullback"]
    assert pull and pull[0]["entry_price"] == 155.0

    t = pull[0]
    leg = c.get(f"/api/candles/{r['run_id']}?date={t['date']}&strike={t['strike']}&opt=CE").get_json()
    assert leg["bep"] == 150.0 and len(leg["candles"]) == 75
    assert c.get(f"/api/download/{r['run_id']}/trades.csv").status_code == 200


def test_bad_folder_is_reported():
    c = webapp.app.test_client()
    res = c.post("/api/run", json={"source": "csv", "csv_dir": "/nope"})
    assert res.status_code == 400 and "not found" in res.get_json()["error"]


def test_events_csv_starts_with_the_rules_used():
    import csv
    import io

    from bep_support.config import StrategyParams

    c = webapp.app.test_client()
    r = c.post("/api/run", json={"source": "csv", "csv_dir": SAMPLE, "strike_range": 4,
                                 "params": {"first_signal_time": "09:20", "max_loss_per_day": "1500",
                                            "one_position_at_a_time": True}}).get_json()
    text = c.get(f"/api/download/{r['run_id']}/events.csv").get_data(as_text=True)
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == ["Rules used for this run"]
    blank = rows.index([])
    rules = {row[2]: row[3] for row in rows[2:blank]}
    # every strategy setting is listed, plus the run itself
    assert set(StrategyParams().as_dict()) | {"dates", "source", "strike_range"} <= set(rules)
    assert rules["first_signal_time"] == "09:20"
    assert rules["max_loss_per_day"] == "1500.0"
    assert rules["one_position_at_a_time"] == "Yes"
    assert rules["strike_range"] == "4"
    # then the event table, unchanged
    assert rows[blank + 1] == ["date", "strike", "option_type", "time", "kind", "detail"]
    assert len(rows) - blank - 2 == len(r["events"])
