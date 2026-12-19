"""Data for the scrollytelling module "One day in the life of the battery".

    .venv/bin/python src/site_modules/build_story_data.py [--day 2026-08-26]

Writes src/site_modules/data/story.json. For the chosen day it replays the champion
(D_weather: rolling MPC + hourly intraday correction) exactly as src/build_site.py does
(same inputs via build_site.load_inputs / champion_inputs, same rolling_mpc functions),
but also records, at every hour h, the corrected remaining forecast and the full LP
re-plan for h..23 that the champion saw at that moment. The executed profit is checked
against docs/data/days.json (read-only) and against a plain rm.run_day replay.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "src"))

import build_site as bs          # noqa: E402  (import only: chdir to ROOT + helpers)
import config as cfg             # noqa: E402
import rolling_mpc as rm         # noqa: E402
from battery_lp import solve_day  # noqa: E402

OUT = os.path.join(HERE, "data", "story.json")
DAYS_JSON = os.path.join(ROOT, "docs", "data", "days.json")
SUMMARY_JSON = os.path.join(ROOT, "docs", "data", "summary.json")


def r(x, k=1):
    return [round(float(v), k) for v in x]


def plan_soc(soc0, c, d):
    """SOC path implied by an LP plan (length len(c)+1)."""
    s = [soc0]
    for ci, di in zip(c, d):
        s.append(s[-1] + cfg.ETA_CHARGE * ci - di / cfg.ETA_DISCHARGE)
    return np.clip(s, cfg.SOC_MIN, cfg.SOC_MAX)


def replay(day: str):
    M, F, _ = bs.load_inputs()
    jobs = {f"{j[0]:%Y-%m-%d}": j for j in bs.champion_inputs(M, F)}
    d, a, f, E_today, beta, e_prev = jobs[day]

    def e_last(h):
        return e_prev if h == 0 else float(E_today[h - 1])

    # --- instrumented copy of rm.run_day (rolling=True) that keeps every re-plan
    soc = cfg.SOC_START
    hours, cash_cum, net, socs = [], 0.0, [], [soc]
    for h in range(24):
        fc_h = rm.corrected(f[h:], e_last(h), beta)
        pc, pdis = rm.lp_plan(fc_h, soc)
        ps = plan_soc(soc, pc, pdis)
        c, dd = pc[0], pdis[0]
        restore = h == 23
        if restore:
            c, dd = rm.restore_action(soc)
        soc, c, dd, cash = rm.step(soc, c, dd, a[h])
        cash_cum += cash
        prev_a = a[h - 1] if h > 0 else None
        prev_f = f[h - 1] if h > 0 else None
        hours.append({
            "h": h,
            "e": round(e_last(h), 3),                    # log error of the last finished hour
            "lastA": None if prev_a is None else round(float(prev_a), 1),
            "lastF": None if prev_f is None else round(float(prev_f), 1),
            "fc": r(fc_h, 1),                            # corrected forecast for h..23
            "plan": r(pdis - pc, 2),                     # planned net MW for h..23
            "psoc": r(ps, 2),                            # planned SOC h..24
            "did": round(float(dd - c), 2),              # executed net MW in hour h
            "cash": round(cash_cum, 1),
        })
        net.append(dd - c)
        socs.append(soc)
    profit = cash_cum

    # cross-checks: plain run_day replay (as build_site.champ_worker) + days.json
    lg = rm.run_day(a, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
    assert abs(float(lg["cash"].sum()) - profit) < 1e-6, (lg["cash"].sum(), profit)
    days = json.load(open(DAYS_JSON))
    ref = days[day]["ch"]["profit"]
    assert round(profit) == ref, f"profit {profit:.1f} vs days.json {ref}"
    assert max(abs(x - y) for x, y in zip(r(net, 2), days[day]["ch"]["net"])) < 0.011

    pf = solve_day(a, cfg.SOC_START, cfg.SOC_START, cfg)
    da = rm.run_day(a, lambda h, s: rm.lp_plan(f[h:], s), False)   # night-before plan, followed blindly
    beta1 = float(beta[1])
    return dict(
        day=day, beta=r(beta[1:], 3),
        p=r(a, 1), f=r(f, 1),
        pf=dict(net=r(pf["discharge"] - pf["charge"], 2),
                soc=r(np.r_[cfg.SOC_START, pf["soc"]], 2), profit=round(float(pf["profit"]))),
        ch=dict(net=r(net, 2), soc=r(socs, 2), profit=round(profit),
                cash=[x["cash"] for x in hours]),
        da=dict(net=r(da["d"] - da["c"], 2), soc=r(np.r_[cfg.SOC_START, da["soc"]], 2),
                profit=round(float(da["cash"].sum()))),
        hours=hours,
        checks=dict(days_json_profit=ref, replay_profit=round(profit, 2), beta1=round(beta1, 3)),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="2026-08-26")
    args = ap.parse_args()
    story = replay(args.day)
    s = json.load(open(SUMMARY_JSON))
    j = {x["key"]: x for x in s["journey"]}
    story["year"] = dict(
        year=2026,
        champion=j["d_weather"]["c2026"], day_ahead=j["day_ahead"]["c2026"],
        fixed_clock=j["fixed_clock"]["c2026"], perfect=100.0)
    story["battery"] = s["battery"]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump(story, fh, separators=(",", ":"))
    c = story["checks"]
    print(f"{args.day}: champion {story['ch']['profit']} (days.json {c['days_json_profit']}) "
          f"perfect {story['pf']['profit']} day-ahead-blind {story['da']['profit']} "
          f"capture {story['ch']['profit'] / story['pf']['profit'] * 100:.1f}%  "
          f"-> {OUT} ({os.path.getsize(OUT) / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
