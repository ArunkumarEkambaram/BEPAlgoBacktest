"""UpstoxSource picks the right candle endpoint (no network: requests is faked)."""
from datetime import datetime

from bep_support import data_sources
from bep_support.data_sources import IST, UpstoxSource


class FakeResp:
    status_code = 200

    def __init__(self, candles):
        self._c = candles

    def json(self):
        return {"data": {"candles": self._c}}


def fake_get(calls, candles):
    def get(url, headers=None, params=None, timeout=None):
        calls.append((url, headers))
        return FakeResp(candles)
    return get


def test_today_uses_intraday_endpoint(monkeypatch):
    today = datetime.now(IST).strftime("%Y-%m-%d")
    calls = []
    monkeypatch.setattr(data_sources.requests, "get", fake_get(calls, [
        [f"{today}T09:20:00+05:30", 2, 3, 1, 2.5, 0, 0],
        [f"{today}T09:15:00+05:30", 1, 2, 0.5, 1.5, 0, 0],
    ]))
    out = UpstoxSource("tok").candles("NSE_FO|1", today, today)
    assert "/historical-candle/intraday/" in calls[0][0]
    assert calls[0][1]["Authorization"] == "Bearer tok"
    assert [c.hhmm for c in out] == ["09:15", "09:20"]


def test_past_day_uses_historical_endpoint(monkeypatch):
    calls = []
    monkeypatch.setattr(data_sources.requests, "get", fake_get(calls, [
        ["2026-11-20T09:15:00+05:30", 1, 2, 0.5, 1.5, 0, 0]]))
    out = UpstoxSource("tok").candles("NSE_FO|1", "2026-11-20", "2026-11-20")
    assert "/historical-candle/NSE_FO%7C1/minutes/5/2026-11-20/2026-11-20" in calls[0][0]
    assert len(out) == 1


def test_expired_contract_uses_expired_endpoint(monkeypatch):
    calls = []
    monkeypatch.setattr(data_sources.requests, "get", fake_get(calls, []))
    UpstoxSource("tok").candles("NSE_FO|1", "2026-11-20", "2026-11-20", expired=True)
    assert "/expired-instruments/historical-candle/NSE_FO%7C1/5minute/" in calls[0][0]


def test_one_minute_candles_use_interval_1(monkeypatch):
    calls = []
    monkeypatch.setattr(data_sources.requests, "get", fake_get(calls, [
        ["2026-11-27T09:16:00+05:30", 1, 2, 0.5, 1.5, 0, 0]]))
    UpstoxSource("tok").candles("NSE_FO|1", "2026-11-27", "2026-11-27", interval=1)
    assert "/minutes/1/2026-11-27/2026-11-27" in calls[0][0]
    UpstoxSource("tok").candles("NSE_FO|1", "2026-11-27", "2026-11-27", interval=1, expired=True)
    assert "/1minute/" in calls[1][0]
