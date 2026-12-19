"""Build the small JSON used by the Math Lab widgets.

Run from the project root:
    .venv/bin/python src/site_modules/mathlab/build_mathlab_data.py

Writes src/site_modules/mathlab/data/mathlab.json containing
  days      : a handful of real Alberta days (24 hourly prices each) chosen by
              daily-spread quantile, with the perfect-foresight LP optimum
              (src/battery_lp.solve_day, default battery) and a Python copy of
              the in-browser DP at 1.0 / 0.5 / 0.25 / 0.1 MWh grids
  months    : three real months of hourly prices + an OU fit (kappa, mu, sigma,
              jump rate, mean jump) and the average 24 h shape
  boot      : daily profit differences "switch rule" minus champion D_weather
              (phase 7, results/v7/daily_profit.csv), 2025 design + 2026 hold-out
  battery   : the default battery parameters (src/config.py)
"""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, ROOT)

from src import config  # noqa: E402
from src.battery_lp import solve_day  # noqa: E402

OUT = os.path.join(HERE, "data", "mathlab.json")
MONTHS = ["2025-03", "2025-09", "2026-10"]


def dp_day(prices, P, E, eta_c, eta_d, w, grid, s0):
    """Same algorithm as mathlab.js dpSolve: backward induction on an SOC grid."""
    n = int(round(E / grid))
    i0 = int(round(s0 / grid))
    T = len(prices)
    NEG = -1e18
    V = np.full(n + 1, NEG)
    V[i0] = 0.0
    up = int(np.floor(P * eta_c / grid + 1e-9))
    dn = int(np.floor(P / eta_d / grid + 1e-9))
    for t in range(T - 1, -1, -1):
        p = prices[t]
        Vn = np.full(n + 1, NEG)
        for i in range(n + 1):
            best = NEG
            for j in range(max(0, i - dn), min(n, i + up) + 1):
                if V[j] <= NEG / 2:
                    continue
                ds = (j - i) * grid
                r = -p * ds / eta_c if ds > 0 else (p - w) * (-ds) * eta_d
                if r + V[j] > best:
                    best = r + V[j]
            Vn[i] = best
        V = Vn
    return float(V[i0])


def fit_ou(x):
    """Discrete OU fit x_{t+1}-x_t = a + b x_t + e on 'normal' hours; jumps = big residual moves."""
    dx = np.diff(x)
    xt = x[:-1]
    A = np.vstack([np.ones_like(xt), xt]).T
    coef, *_ = np.linalg.lstsq(A, dx, rcond=None)
    res = dx - A @ coef
    s = res.std()
    normal = np.abs(res) < 3 * s
    coef, *_ = np.linalg.lstsq(A[normal], dx[normal], rcond=None)
    res2 = dx - A @ coef
    sig = res2[normal].std()
    jumps = res2[(res2 > 3 * sig)]
    a, b = coef
    kappa = float(np.clip(-b, 0.01, 2.0))
    mu = float(-a / b) if b < 0 else float(np.median(x))
    return dict(kappa=round(kappa, 3), mu=round(mu, 1), sigma=round(float(sig), 1),
                lam=round(float(len(jumps) / len(dx)), 4),
                jump=round(float(jumps.mean()) if len(jumps) else 100.0, 1))


def main():
    df = pd.read_csv(os.path.join(ROOT, config.PRICE_FILE), parse_dates=["time"])
    df["date"] = df.time.dt.strftime("%Y-%m-%d")
    full = df.groupby("date").filter(lambda g: len(g) == 24)
    g = full.groupby("date").price.agg(lambda s: s.max() - s.min())

    bat = dict(P=config.POWER_MW, E=config.ENERGY_MWH, eta_c=config.ETA_CHARGE,
               eta_d=config.ETA_DISCHARGE, w=config.DEGRADATION_PER_MWH, s0=config.SOC_START)

    picks = []
    for q in [0.1, 0.5, 0.75, 0.9, 0.97]:
        target = g.quantile(q)
        d = (g - target).abs().idxmin()
        picks.append((d, q))
    picks.append(("2025-12-21", None))  # the phase-7 example day
    picks.append((g.idxmax(), 1.0))
    seen, days = set(), []
    for d, q in picks:
        if d in seen or d not in g.index:
            continue
        seen.add(d)
        p = full[full.date == d].price.to_numpy()
        lp = solve_day(p, config.SOC_START, config.SOC_START, config)
        dps = {str(gr): round(dp_day(p, bat["P"], bat["E"], bat["eta_c"], bat["eta_d"], bat["w"], gr, bat["s0"]), 2)
               for gr in (1.0, 0.5, 0.25, 0.1)}
        days.append(dict(date=d, q=q, spread=round(float(g[d]), 2),
                         prices=[round(float(v), 2) for v in p],
                         lp=round(float(lp["profit"]), 2), dp=dps))
    days.sort(key=lambda r: r["spread"])

    months = []
    for m in MONTHS:
        sub = df[df.time.dt.strftime("%Y-%m") == m]
        x = sub.price.to_numpy()
        prof = sub.groupby(sub.time.dt.hour).price.mean().reindex(range(24)).to_numpy()
        months.append(dict(month=m, prices=[round(float(v), 1) for v in x],
                           fit=fit_ou(x), shape=[round(float(v), 1) for v in prof]))

    dp = pd.read_csv(os.path.join(ROOT, "results", "v7", "daily_profit.csv"))
    piv = dp.pivot_table(index=["period", "date"], columns="strategy", values="profit")
    pw = dp[dp.strategy == "D_weather"].set_index(["period", "date"]).p_weather
    sw = np.where(pw.reindex(piv.index) >= 0.2, piv["F18 v2 g=0.5"], piv["D_weather"])
    diff = pd.Series(sw - piv["D_weather"].to_numpy(), index=piv.index)
    boot = {per: [round(float(v), 2) for v in diff.loc[per].sort_index().to_numpy()]
            for per in ["2025_design", "2026_holdout"]}

    out = dict(battery=bat, days=days, months=months, boot=boot,
               source="AESO pool price (data/pool_price.csv); LP = src/battery_lp.solve_day")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(out, f, separators=(",", ":"), ensure_ascii=False)

    print(f"wrote {OUT}  {os.path.getsize(OUT)/1024:.1f} KB")
    print("DP vs LP (default battery, soc 10 -> 10):")
    for d in days:
        gaps = {k: round(d['lp'] - v, 2) for k, v in d["dp"].items()}
        print(f"  {d['date']}  spread {d['spread']:7.2f}  LP {d['lp']:9.2f}  DP {d['dp']}  gap(LP-DP) {gaps}")
    for m in months:
        print("  OU fit", m["month"], m["fit"])
    for k, v in boot.items():
        a = np.array(v)
        print(f"  boot {k}: n={len(a)} mean={a.mean():.2f} sd={a.std(ddof=1):.2f} nonzero={np.mean(a != 0):.2f}")


if __name__ == "__main__":
    main()
