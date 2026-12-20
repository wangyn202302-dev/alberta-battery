"""Shadow (experimental) battery strategies, recorded next to the live paper trades but never
used for them. Both are fixed functions of what was frozen the night before (forecast, betas,
yesterday's last error, spike chance) plus actual prices of hours already over, so computing
them at settlement is the same as running them live (no look-ahead).

  calm_h4,      On calm days (spike chance below the switch threshold) plan as if each discharged
  calm_h10      MWh cost 4 or 10 C$ extra, so the battery only cycles on wider forecast spreads.
                Spike days: identical to D_weather.  (Idea 3: calm-day strategy.)
  intraday_ew   Hourly re-planning like D_weather, but the forecast for the rest of the day is
                corrected with an exponentially weighted mean of all of today's errors so far
                instead of only the last hour's error.  (Idea 4: intraday re-forecast.)

Parameters: src/run_v8.py (results/v8/summary.md). 2025 alone picks hurdle 10, but 2026 (not a
clean hold-out, it was used for earlier choices) shows hurdle 6-10 losing, so both 10 (the 2025
pick) and 4 (neutral in 2026) are tracked. EW weight 0.25 is the 2025 pick. Only days from
FIRST_OOS on are a clean test.
"""
from __future__ import annotations

import numpy as np

import config as cfg
import rolling_mpc as rm

HURDLES = {"calm_h4": 4.0, "calm_h10": 10.0}   # C$/MWh, see run_v8
LAM = 0.25              # EW weight on older errors, 2025 pick in run_v8
SWITCH_T = 0.2          # same threshold as the live switch rule
FIRST_OOS = "2026-12-21"   # first day whose plan was frozen after these rules were fixed
NAMES = ["calm_h4", "calm_h10", "intraday_ew"]


def _lp(prices, soc, hurdle=0.0):
    if hurdle <= 0:
        return rm.lp_plan(prices, soc)
    p = dict(rm.PARAMS)
    p["DEGRADATION_PER_MWH"] = p["DEGRADATION_PER_MWH"] + hurdle
    return rm.lp_plan(prices, soc, p)


def run_calm(actual, f, E, beta, e_prev, p_weather, hurdle):
    def e_last(h):
        return e_prev if h == 0 else E[h - 1]
    hd = hurdle if p_weather < SWITCH_T else 0.0
    return rm.run_day(actual, lambda h, s: _lp(rm.corrected(f[h:], e_last(h), beta), s, hd), True)


def run_ew(actual, f, E, beta, e_prev, lam=LAM):
    ew = np.zeros(24)
    ew[0] = e_prev
    for h in range(1, 24):
        ew[h] = (1 - lam) * E[h - 1] + lam * ew[h - 1]
    return rm.run_day(actual, lambda h, s: rm.lp_plan(rm.corrected(f[h:], ew[h], beta), s), True)


def run_all(actual, f, E, beta, e_prev, p_weather):
    """-> {name: (profit, discharged MWh)} with the chosen parameters."""
    out = {}
    for name, hd in HURDLES.items():
        a = run_calm(actual, f, E, beta, e_prev, p_weather, hd)
        out[name] = (float(a["cash"].sum()), float(a["d"].sum()))
    b = run_ew(actual, f, E, beta, e_prev)
    out["intraday_ew"] = (float(b["cash"].sum()), float(b["d"].sum()))
    return out
