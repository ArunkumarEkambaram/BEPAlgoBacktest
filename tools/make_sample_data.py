#!/usr/bin/env python3
"""
make_sample_data.py — writes a SYNTHETIC (randomly generated) day into
sample_data/ so the CSV mode can be tried without an Upstox token.
The prices are made up; do not read anything into the results.
"""
import csv
import os
import random
from datetime import datetime, timedelta

ROOT = os.path.join(os.path.dirname(__file__), "..", "sample_data")


def make_day(date: str, seed: int):
    rnd = random.Random(seed)
    folder = os.path.join(ROOT, date)
    os.makedirs(folder, exist_ok=True)
    spot_open = 25510.0
    strikes = list(range(25300, 25751, 50))
    with open(os.path.join(folder, "meta.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerows([("key", "value"), ("expiry", "2026-12-08"), ("underlying_open", spot_open)])
    beps, rows = [], []
    t0 = datetime.strptime(f"{date} 09:15", "%Y-%m-%d %H:%M")
    for strike in strikes:
        ce_pdc = max(5.0, 150 - (strike - 25500) * 0.55 + rnd.uniform(-5, 5))
        pe_pdc = max(5.0, 150 + (strike - 25500) * 0.55 + rnd.uniform(-5, 5))
        bep = (ce_pdc + pe_pdc) / 2
        beps.append((strike, round(ce_pdc, 2), round(pe_pdc, 2)))
        for opt, pdc in (("CE", ce_pdc), ("PE", pe_pdc)):
            price = bep + rnd.uniform(-12, 4)
            for i in range(75):
                o = price
                c = max(1.0, o + rnd.gauss(0.15, 4.0))
                h = max(o, c) + abs(rnd.gauss(0, 2.5))
                l = max(0.5, min(o, c) - abs(rnd.gauss(0, 2.5)))
                rows.append(((t0 + timedelta(minutes=5 * i)).strftime("%Y-%m-%d %H:%M"),
                             strike, opt, round(o, 2), round(h, 2), round(l, 2), round(c, 2)))
                price = c + rnd.gauss(0, 0.8)
    with open(os.path.join(folder, "bep.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(("strike", "ce_prev_close", "pe_prev_close"))
        w.writerows(beps)
    with open(os.path.join(folder, "candles.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(("timestamp", "strike", "option_type", "open", "high", "low", "close"))
        w.writerows(rows)


if __name__ == "__main__":
    for n, d in enumerate(("2026-12-01", "2026-12-02")):
        make_day(d, seed=n + 7)
    print("Synthetic sample data written to", os.path.abspath(ROOT))
