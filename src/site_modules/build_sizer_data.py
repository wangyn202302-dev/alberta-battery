"""Precompute perfect-foresight battery profits for the "Size your own battery" module.

Run from the project root:   .venv/bin/python src/site_modules/build_sizer_data.py

For every grid point (duration h, round-trip efficiency, wear cost) we solve the
daily perfect-foresight LP (src/battery_lp.solve_day, same rules as
src/lp_optimal.py: each day starts and ends half full) for a 1 MW battery with
h MWh of storage. A small battery is a price-taker, so profit scales linearly
with power: P MW x h hours = P x (1 MW result).

Output: src/site_modules/data/sizer.json with monthly profit and discharged
energy per year per grid point, which the browser interpolates linearly.
"""
from __future__ import annotations

import json
import os
import sys
import time
from itertools import product
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(HERE)
ROOT = os.path.dirname(SRC)
sys.path.insert(0, SRC)
os.chdir(ROOT)

from battery_lp import solve_day          # noqa: E402
from lp_optimal import load_prices        # noqa: E402

DURATIONS = [1, 1.5, 2, 3, 4, 6, 8]
ROUND_TRIPS = [0.70, 0.75, 0.80, 0.85, 0.90, 0.95]
WEARS = [0, 2, 5, 10]
CAPTURE = {"2025": 0.567, "2026": 0.617}   # champion realised / perfect foresight (10 MW / 20 MWh study)
OUT = os.path.join(HERE, "data", "sizer.json")

_DAYS = None   # list of (date, prices) set in each worker


def _init(days):
    global _DAYS
    _DAYS = days


def solve_point(args):
    """Daily profit and discharged MWh for a 1 MW / h MWh battery."""
    h, eta, wear = args
    params = {"POWER_MW": 1.0, "ETA_CHARGE": eta, "ETA_DISCHARGE": eta,
              "SOC_MIN": 0.0, "SOC_MAX": float(h), "DEGRADATION_PER_MWH": float(wear)}
    prof = np.empty(len(_DAYS))
    dis = np.empty(len(_DAYS))
    for i, (_, p) in enumerate(_DAYS):
        r = solve_day(p, 0.5 * h, 0.5 * h, params)
        if not r["success"]:
            raise RuntimeError(f"LP failed {args} day {i}: {r['status']}")
        prof[i] = max(r["profit"], 0.0) if abs(r["profit"]) < 1e-7 else r["profit"]
        dis[i] = r["discharge"].sum()
    return prof, dis


def main():
    t0 = time.time()
    df, info = load_prices()
    days = [(d, g["price"].to_numpy()) for d, g in df.groupby("date")]
    dates = pd.to_datetime([d for d, _ in days])
    print(f"{len(days)} complete days, {dates.min().date()} .. {dates.max().date()}")

    grid = [(h, float(np.sqrt(rt)), w) for h, rt, w in product(DURATIONS, ROUND_TRIPS, WEARS)]
    checks = [(2, 0.92, 2)]                       # config.py battery, for validation
    with Pool(min(14, os.cpu_count() or 4), initializer=_init, initargs=(days,)) as pool:
        res = pool.map(solve_point, grid + checks, chunksize=1)
    print(f"solved {len(res)} x {len(days)} LPs in {time.time()-t0:.0f} s")

    years = sorted({str(d.year) for d in dates})
    ym = pd.Series(dates.strftime("%Y-%m"))
    out_years = {}
    for y in years:
        months = sorted(m for m in ym.unique() if m.startswith(y))
        out_years[y] = {
            "months": [int(m[5:]) for m in months],
            "days": [int((ym == m).sum()) for m in months],
            "first": str(dates[ym.str.startswith(y)].min().date()),
            "last": str(dates[ym.str.startswith(y)].max().date()),
        }
    # profit[y][i_h][i_rt][i_w] = list of monthly profit (CAD, 1 MW); energy likewise (MWh discharged)
    profit = {y: np.zeros((len(DURATIONS), len(ROUND_TRIPS), len(WEARS), len(out_years[y]["months"])))
              for y in years}
    energy = {y: np.zeros_like(profit[y]) for y in years}
    for k, (h, rt, w) in enumerate(product(DURATIONS, ROUND_TRIPS, WEARS)):
        ih, ir, iw = DURATIONS.index(h), ROUND_TRIPS.index(rt), WEARS.index(w)
        prof, dis = res[k]
        s = pd.DataFrame({"m": ym, "p": prof, "e": dis}).groupby("m").sum()
        for y in years:
            for j, mo in enumerate(out_years[y]["months"]):
                key = f"{y}-{mo:02d}"
                profit[y][ih, ir, iw, j] = s.loc[key, "p"]
                energy[y][ih, ir, iw, j] = s.loc[key, "e"]

    # ---- validation against results/lp (10 MW / 20 MWh / eta 0.92 / wear 2)
    prof_c, _ = res[len(grid)]
    v = pd.Series(prof_c * 10, index=dates)
    v25 = v[v.index.year == 2025].sum()
    v26 = v[(v.index.year == 2026) & (v.index <= "2026-12-08")].sum()
    ref = pd.read_csv("results/lp/daily_profit.csv", parse_dates=["date"])
    r25 = ref[ref.date.dt.year == 2025].profit.sum()
    r26 = ref[ref.date.dt.year == 2026].profit.sum()
    print(f"validation 2025: {v25:,.0f} vs results/lp {r25:,.0f} (diff {v25-r25:+.2f})")
    print(f"validation 2026 to Dec 8: {v26:,.0f} vs results/lp {r26:,.0f}, target 758,610 (diff {v26-r26:+.2f})")
    # grid-only interpolation check at round trip 0.8464 (between 0.80 and 0.85)
    ir0, ir1 = ROUND_TRIPS.index(0.80), ROUND_TRIPS.index(0.85)
    a = (0.92 ** 2 - 0.80) / 0.05
    ih, iw = DURATIONS.index(2), WEARS.index(2)
    for y in years:
        interp = 10 * ((1 - a) * profit[y][ih, ir0, iw].sum() + a * profit[y][ih, ir1, iw].sum())
        exact = v[v.index.year == int(y)].sum()
        print(f"  interpolation check {y} (all data): grid-interp {interp:,.0f} vs exact {exact:,.0f} "
              f"({interp/exact-1:+.2%})")

    data = {
        "generated": pd.Timestamp.now().strftime("%Y-%m-%d"),
        "note": "Daily perfect-foresight LP per 1 MW; each day starts/ends at 50% SOC; profit CAD; energy = MWh discharged.",
        "durations": DURATIONS, "round_trips": ROUND_TRIPS, "wears": WEARS,
        "capture": CAPTURE, "years": out_years,
        "profit": {y: np.round(profit[y], 1).tolist() for y in years},
        "energy": {y: np.round(energy[y], 2).tolist() for y in years},
        "validation": {"2025_10MW_2h_eta092_wear2": round(v25, 0),
                       "2026_to_dec8_10MW_2h_eta092_wear2": round(v26, 0)},
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"wrote {OUT} ({os.path.getsize(OUT)/1024:.0f} KB) in {time.time()-t0:.0f} s")


if __name__ == "__main__":
    main()
