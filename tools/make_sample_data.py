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

# Hand-written opening candles so the rule examples show up in the UI
# (25500 BEP is forced to 150 on these days):
SCRIPTED = {
    # case (c): crosses 150, closes 161 -> next open 161 > 160 -> waits,
    #           09:25 dips to 154 -> bought at 155
    ("2026-12-01", 25500, "CE"): [(147, 162, 146, 161), (161, 166, 158, 164),
                                  (164, 165, 154, 158), (158, 163, 156, 162)],
    # case (d): crosses 150, closes 161 -> waits 3 candles, never back to 155
    ("2026-12-02", 25500, "CE"): [(147, 162, 146, 161), (161, 168, 158, 166),
                                  (166, 170, 160, 168), (168, 171, 157, 159),
                                  (159, 160, 156, 157)],
}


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
        if strike == 25500:
            ce_pdc, pe_pdc = 140.0, 160.0
        bep = (ce_pdc + pe_pdc) / 2
        beps.append((strike, round(ce_pdc, 2), round(pe_pdc, 2)))
        for opt, pdc in (("CE", ce_pdc), ("PE", pe_pdc)):
            price = bep + rnd.uniform(-12, 4)
            script = SCRIPTED.get((date, strike, opt), [])
            for i in range(75):
                if i < len(script):
                    o, h, l, c = map(float, script[i])
                else:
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
