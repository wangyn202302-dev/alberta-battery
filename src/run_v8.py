"""Phase 8: choose the two shadow strategies' parameters on 2025, report 2026 (already seen).

    .venv/bin/python src/run_v8.py      # -> results/v8/grid.csv, results/v8/summary.md

Same data and D_weather replay as run_v6/run_v7 (blend+weather forecast, betas from all earlier
days, yesterday's 23:00 error). Grid: calm-day hurdle 0..10 C$/MWh; EW weight 0..0.75.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                    # noqa: E402
import rolling_mpc as rm                # noqa: E402
import scenarios_v3 as s3               # noqa: E402
import shadow as sh                     # noqa: E402
from battery_lp import solve_day        # noqa: E402

OUT = "results/v8"
HURDLES = [0.0, 2.0, 4.0, 6.0, 10.0]
LAMS = [0.0, 0.25, 0.5, 0.75]
G: dict = {}


def data():
    if not G:
        days, A, _ = rm.load_data()
        FC = s3.weather_forecasts()
        F = np.array([FC[pd.Timestamp(d)] for d in days])
        p = s3.p_weather().loc[pd.DatetimeIndex(days)].to_numpy()
        G.update(days=days, A=A, F=F, E=rm.log_err(A, F), p=p)
    return G


def day(i):
    g = data()
    A, F, E = g["A"], g["F"], g["E"]
    beta = rm.fit_beta(E[:i].ravel()) if i >= rm.MIN_HIST_DAYS else np.zeros(25)
    e_prev = E[i - 1][23] if i > 0 else 0.0
    row = dict(date=g["days"][i], p_weather=float(g["p"][i]), spike_day=bool(A[i].max() > 500))
    row["perfect"] = solve_day(A[i], cfg.SOC_START, cfg.SOC_START, rm.PARAMS)["profit"]
    for hd in HURDLES:
        row[f"calm_h{hd:g}"] = sh.run_calm(A[i], F[i], E[i], beta, e_prev, row["p_weather"], hd)["cash"].sum()
    for lam in LAMS[1:]:
        row[f"ew_{lam:g}"] = sh.run_ew(A[i], F[i], E[i], beta, e_prev, lam)["cash"].sum()
    row["ew_0"] = row["calm_h0"]                  # lam = 0 and hurdle = 0 are both D_weather
    return row


def boot(x, base, perf, rng, n=2000):
    idx = rng.integers(0, len(x), size=(n, len(x)))
    st = (x - base)[idx].sum(1) / perf[idx].sum(1)
    return np.quantile(st, [0.05, 0.95])


def main():
    os.makedirs(OUT, exist_ok=True)
    n = len(data()["days"])
    with ProcessPoolExecutor(4) as ex:
        rows = list(ex.map(day, range(n), chunksize=8))
    df = pd.DataFrame(rows)
    df["year"] = df.date.str[:4]
    df["calm"] = df.p_weather < sh.SWITCH_T
    df.to_csv(f"{OUT}/daily.csv", index=False)
    # check: hurdle 0 reproduces v7's D_weather
    v7 = pd.read_csv("results/v7/daily_profit.csv")
    v7 = v7[v7.strategy == "D_weather"].set_index("date").profit
    m = df.set_index("date").calm_h0
    diff = float((m - v7.reindex(m.index)).abs().max())
    cols = [f"calm_h{h:g}" for h in HURDLES] + [f"ew_{l:g}" for l in LAMS]
    rng = np.random.default_rng(0)
    out = []
    for c in cols:
        r = dict(variant=c)
        for y in ("2025", "2026"):
            s = df[df.year == y]
            r[f"cap_{y}"] = s[c].sum() / s.perfect.sum()
            sc = s[s.calm]
            r[f"cap_calm_{y}"] = sc[c].sum() / sc.perfect.sum()
            r[f"diff_{y}"] = (s[c].sum() - s.calm_h0.sum()) / s.perfect.sum()
            lo, hi = boot(s[c].to_numpy(), s.calm_h0.to_numpy(), s.perfect.to_numpy(), rng)
            r[f"ci_{y}"] = f"[{lo * 100:+.1f}, {hi * 100:+.1f}]"
        out.append(r)
    gr = pd.DataFrame(out)
    gr.to_csv(f"{OUT}/grid.csv", index=False)
    best_h = max(HURDLES, key=lambda h: gr.set_index("variant").loc[f"calm_h{h:g}", "cap_2025"])
    best_l = max(LAMS, key=lambda l: gr.set_index("variant").loc[f"ew_{l:g}", "cap_2025"])
    lines = ["# Phase 8: two shadow strategies (chosen on 2025, 2026 already seen)", "",
             f"Days: {n} ({df.date.min()} to {df.date.max()}); calm = spike chance < {sh.SWITCH_T}. "
             f"Hurdle 0 / weight 0 reproduce v7 D_weather (max abs diff {diff:.2e} C$).", "",
             "| variant | 2025 capture | 2025 calm | vs D 2025 [90% CI] | 2026 capture | 2026 calm | vs D 2026 [90% CI] |",
             "|---|---|---|---|---|---|---|"]
    for r in out:
        lines.append(f"| {r['variant']} | {r['cap_2025'] * 100:.1f}% | {r['cap_calm_2025'] * 100:.1f}% | "
                     f"{r['diff_2025'] * 100:+.2f} pp {r['ci_2025']} | {r['cap_2026'] * 100:.1f}% | "
                     f"{r['cap_calm_2026'] * 100:.1f}% | {r['diff_2026'] * 100:+.2f} pp {r['ci_2026']} |")
    lines += ["", f"2025 alone picks hurdle = {best_h:g} C$/MWh and EW weight = {best_l:g}.",
              "2026 is not a clean hold-out (it was used to pick D_weather and the switch rule), but it "
              "shows hurdles of 6 and 10 losing, the classic sign of fitting 2025's noise. So the shadow "
              "ledger tracks both hurdle 10 (the 2025 pick) and hurdle 4 (gains in 2025, neutral in 2026; "
              "chosen after seeing 2026, so it is not a clean pick either), plus EW weight 0.25.",
              "Note: 'calm' here means a low spike chance the night before (what the plan knows); v7's "
              "calm/spike split used the actual day, so its calm capture numbers are lower.",
              "Neither idea changes the live strategy. The clean test is the live days from "
              f"{sh.FIRST_OOS} on, recorded in data/paper/shadow_ledger.csv."]
    open(f"{OUT}/summary.md", "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
