"""
data_sources.py — where candles and BEPs come from.

    BEP(strike) = (CE previous-day close + PE previous-day close) / 2

Two sources, both returning a models.DayData:

  CsvSource     offline files, one folder per date (see README "CSV format").
  UpstoxSource  Upstox v2/v3 REST API with a pre-generated access token.
                Expired weekly contracts are read through Upstox's
                expired-instruments API (needs a plan that includes it).
"""
import csv
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from . import config
from .models import Candle, DayData

IST = ZoneInfo("Asia/Kolkata")


def calc_bep(ce_prev_close: float, pe_prev_close: float) -> float:
    return round((float(ce_prev_close) + float(pe_prev_close)) / 2, 2)


def atm_strike(price: float, interval: int = config.STRIKE_INTERVAL) -> int:
    return int(round(price / interval) * interval)


def strikes_around(atm: int, available, k: int, interval: int = config.STRIKE_INTERVAL):
    return sorted(s for s in available if abs(s - atm) <= k * interval)


def _parse_ts(value: str) -> datetime:
    value = value.strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                "%Y-%m-%dT%H:%M:%S", "%d-%m-%Y %H:%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return datetime.fromisoformat(value)


def _to_candle(row) -> Candle:
    """Upstox candle list: [ts, open, high, low, close, volume, oi]."""
    return Candle(_parse_ts(row[0]), float(row[1]), float(row[2]),
                  float(row[3]), float(row[4]))


def _read_candles(path: str) -> dict:
    out = {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            key = (int(float(r["strike"])), r["option_type"].strip().upper())
            out.setdefault(key, []).append(Candle(
                _parse_ts(r["timestamp"]), float(r["open"]), float(r["high"]),
                float(r["low"]), float(r["close"])))
    for lst in out.values():
        lst.sort(key=lambda c: c.ts)
    return out


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
class CsvSource:
    """
    <root>/<YYYY-MM-DD>/candles.csv
        timestamp,strike,option_type,open,high,low,close
    <root>/<YYYY-MM-DD>/bep.csv  — either
        strike,bep
      or
        strike,ce_prev_close,pe_prev_close
    Optional <root>/<YYYY-MM-DD>/meta.csv
        key,value      (expiry, underlying_open)
    Optional <root>/<YYYY-MM-DD>/candles_1m.csv   (for the 1-min re-check)
        same columns as candles.csv, 1-minute candles
    """

    def __init__(self, root: str):
        self.root = root

    def dates(self):
        return sorted(d for d in os.listdir(self.root)
                      if os.path.isdir(os.path.join(self.root, d)))

    def load_day(self, date: str, strike_range=None) -> DayData:
        folder = os.path.join(self.root, date)
        day = DayData(date=date, expiry="", underlying_open=None)
        if not os.path.isdir(folder):
            day.errors.append(f"No data folder {folder}")
            return day

        meta_path = os.path.join(folder, "meta.csv")
        if os.path.exists(meta_path):
            with open(meta_path, newline="") as f:
                meta = {r["key"]: r["value"] for r in csv.DictReader(f)}
            day.expiry = meta.get("expiry", "")
            if meta.get("underlying_open"):
                day.underlying_open = float(meta["underlying_open"])

        with open(os.path.join(folder, "bep.csv"), newline="") as f:
            for r in csv.DictReader(f):
                strike = int(float(r["strike"]))
                if r.get("bep"):
                    day.beps[strike] = float(r["bep"])
                else:
                    day.beps[strike] = calc_bep(r["ce_prev_close"], r["pe_prev_close"])

        day.candles = _read_candles(os.path.join(folder, "candles.csv"))
        one_min = os.path.join(folder, "candles_1m.csv")
        cache = {}

        def minute_loader(strike, opt):
            if not os.path.exists(one_min):
                raise RuntimeError(f"no {one_min}")
            if "all" not in cache:
                cache["all"] = _read_candles(one_min)
            return cache["all"].get((strike, opt), [])
        day.minute_loader = minute_loader

        if strike_range is not None and day.underlying_open is not None:
            keep = set(strikes_around(atm_strike(day.underlying_open), day.beps, strike_range))
            day.beps = {s: b for s, b in day.beps.items() if s in keep}
            day.candles = {k: v for k, v in day.candles.items() if k[0] in keep}
        return day


# ---------------------------------------------------------------------------
# Upstox
# ---------------------------------------------------------------------------
BASE_V2 = "https://api.upstox.com/v2"
BASE_V3 = "https://api.upstox.com/v3"


class UpstoxSource:
    WORKERS = 8

    def __init__(self, access_token: str, underlying_key: str = config.NIFTY_INDEX_KEY):
        self.underlying = underlying_key
        self.headers = {"Authorization": f"Bearer {access_token}",
                        "Accept": "application/json"}
        self._contracts = {}     # expiry -> {strike: {"CE": key, "PE": key}}
        self._expired = set()    # expiries served by the expired-instruments API

    # -------------------------------------------------------------- http
    def _get(self, url, params=None):
        resp = requests.get(url, headers=self.headers, params=params, timeout=20)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code} {url}: {resp.text[:200]}")
        return resp.json().get("data")

    # -------------------------------------------------------------- expiries
    def expiry_for(self, date: str) -> str:
        """Nearest NIFTY option expiry on or after `date`."""
        found = set()
        try:
            active = self._get(f"{BASE_V2}/option/contract",
                               {"instrument_key": self.underlying}) or []
            found |= {c["expiry"] for c in active if c.get("expiry")}
        except RuntimeError:
            pass
        try:
            expired = self._get(f"{BASE_V2}/expired-instruments/expiries",
                                {"instrument_key": self.underlying}) or []
            self._expired |= set(expired)
            found |= set(expired)
        except RuntimeError:
            pass
        later = sorted(e for e in found if e >= date)
        if not later:
            raise RuntimeError(f"No expiry on/after {date} (expired-instruments access?)")
        return later[0]

    def contracts(self, expiry: str) -> dict:
        if expiry in self._contracts:
            return self._contracts[expiry]
        if expiry in self._expired:
            url = f"{BASE_V2}/expired-instruments/option/contract"
        else:
            url = f"{BASE_V2}/option/contract"
        rows = self._get(url, {"instrument_key": self.underlying, "expiry_date": expiry}) or []
        mapping = {}
        for c in rows:
            if c.get("instrument_type") in ("CE", "PE") and c.get("strike_price") is not None:
                mapping.setdefault(int(c["strike_price"]), {})[c["instrument_type"]] = c["instrument_key"]
        self._contracts[expiry] = mapping
        return mapping

    # -------------------------------------------------------------- candles
    def candles(self, key: str, frm: str, to: str, unit: str = "minutes",
                interval: int = config.CANDLE_MINUTES, expired: bool = False) -> list:
        enc = quote(key, safe="")
        today = datetime.now(IST).strftime("%Y-%m-%d")
        if expired:
            iv = "day" if unit == "days" else f"{interval}minute"
            url = f"{BASE_V2}/expired-instruments/historical-candle/{enc}/{iv}/{to}/{frm}"
        elif unit == "minutes" and frm == to == today:
            # The historical endpoint only holds completed days; today's
            # candles come from the intraday endpoint.
            url = f"{BASE_V3}/historical-candle/intraday/{enc}/{unit}/{interval}"
        else:
            url = f"{BASE_V3}/historical-candle/{enc}/{unit}/{interval}/{to}/{frm}"
        data = self._get(url) or {}
        out = sorted((_to_candle(r) for r in data.get("candles", [])), key=lambda c: c.ts)
        if unit == "minutes" and frm == to:
            out = [c for c in out if c.ts.strftime("%Y-%m-%d") == frm]
        return out

    def prev_close(self, key: str, date: str, expired: bool) -> float:
        d = datetime.strptime(date, "%Y-%m-%d")
        frm = (d - timedelta(days=10)).strftime("%Y-%m-%d")
        to = (d - timedelta(days=1)).strftime("%Y-%m-%d")
        daily = self.candles(key, frm, to, unit="days", interval=1, expired=expired)
        if not daily:
            raise RuntimeError(f"No daily close before {date} for {key}")
        return daily[-1].close

    # -------------------------------------------------------------- day
    def load_day(self, date: str, strike_range: int = config.STRIKE_RANGE,
                 expiry: str = None) -> DayData:
        day = DayData(date=date, expiry="", underlying_open=None)
        try:
            day.expiry = expiry or self.expiry_for(date)
            expired = day.expiry in self._expired
            index = self.candles(self.underlying, date, date)
            if not index:
                day.errors.append(f"No NIFTY index candles for {date} "
                                  f"(holiday, weekend, or market not open yet?)")
                return day
            day.underlying_open = index[0].open
            mapping = self.contracts(day.expiry)
        except RuntimeError as e:
            day.errors.append(str(e))
            return day

        strikes = strikes_around(atm_strike(day.underlying_open), mapping, strike_range)

        def one_strike(strike):
            legs = mapping.get(strike, {})
            if "CE" not in legs or "PE" not in legs:
                return strike, None, {}, f"{strike}: missing CE/PE contract"
            try:
                bep = calc_bep(self.prev_close(legs["CE"], date, expired),
                               self.prev_close(legs["PE"], date, expired))
                cs = {opt: self.candles(legs[opt], date, date, expired=expired)
                      for opt in ("CE", "PE")}
                return strike, bep, cs, None
            except RuntimeError as e:
                return strike, None, {}, f"{strike}: {e}"

        with ThreadPoolExecutor(max_workers=self.WORKERS) as ex:
            for strike, bep, cs, err in ex.map(one_strike, strikes):
                if err:
                    day.errors.append(err)
                    continue
                day.beps[strike] = bep
                for opt, lst in cs.items():
                    day.candles[(strike, opt)] = lst

        def minute_loader(strike, opt):
            # one call per leg, only when a candle needs the 1-min re-check
            return self.candles(mapping[strike][opt], date, date, interval=1, expired=expired)
        day.minute_loader = minute_loader
        return day
