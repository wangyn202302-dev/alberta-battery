"""Build live.json for the "Live forward test" dashboard module (src/site_modules/live.js).

Reads only (never writes) the paper-trading folder written by src/paper_trade.py:
  start.json, ledger.csv, running_summary.csv, plans/<D>.json + <D>.npz, plan_attempts.csv
and data/pool_price.csv for the hourly actual prices of recent settled days.

Usage:
  .venv/bin/python src/site_modules/build_live_data.py                      # data/paper -> src/site_modules/data/live.json
  .venv/bin/python src/site_modules/build_live_data.py --paper-dir data/paper_dryrun --out /tmp/live.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TZ = ZoneInfo("America/Edmonton")
STRATS = ["D_weather", "F18", "switch", "fixed_clock", "perfect"]
N_RECENT = 14
PRICE_FILE = os.path.join(ROOT, "data", "pool_price.csv")


def num(x, nd=4):
    """JSON-safe float (NaN/inf/None -> None)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if math.isfinite(v) else None


def iso_mt(s):
    """'2026-12-18 14:33:19' (Mountain local) -> ISO with offset; simulated/unknown -> None."""
    if not isinstance(s, str) or not s or "simulated" in s:
        return None
    try:
        return datetime.fromisoformat(s.strip()[:19]).replace(tzinfo=TZ).isoformat()
    except ValueError:
        return None


def rlist(a, nd=2):
    return [num(v, nd) for v in np.asarray(a, dtype=float).ravel()]


def load_plan(pdir, ds):
    jp, zp = os.path.join(pdir, "plans", ds + ".json"), os.path.join(pdir, "plans", ds + ".npz")
    if not os.path.exists(jp):
        return None
    meta = json.load(open(jp))
    z = np.load(zp) if os.path.exists(zp) else None
    plan = dict(
        date=ds,
        run_ts=meta.get("run_ts_mountain"),
        run_ts_iso=iso_mt(meta.get("run_ts_mountain")),
        mode=meta.get("mode"),
        decision=meta.get("decision"),
        p_weather=num(meta.get("p_weather")),
        switch_threshold=num(meta.get("switch_threshold", 0.2)),
        forecast=rlist(meta.get("forecast_w", [])),
        forecast_max=num(meta.get("forecast_max"), 2),
        forecast_mean=num(meta.get("forecast_daily_mean"), 2),
        scen_n_spike=meta.get("scen_n_spike"),
        d_net_mw=rlist(meta.get("d_plan_net_mw", [])),            # + discharge (sell), - charge (buy)
        fixed_net_mw=rlist(meta.get("fixed_clock_net_mw", [])),
        d_value=num(meta.get("d_plan_value_on_forecast"), 1),
        f18_value=num(meta.get("f18_plan_expected_value"), 1),
        weather=meta.get("weather_daily"),
    )
    if z is not None:
        if "scenarios" in z:
            sc = z["scenarios"].astype(float)
            plan["band_lo"] = rlist(np.quantile(sc, 0.1, axis=0))
            plan["band_hi"] = rlist(np.quantile(sc, 0.9, axis=0))
        if "f18_exp_net" in z:
            plan["f18_net_mw"] = rlist(z["f18_exp_net"])          # expected net of the adaptive F18 policy
    # the net schedule the switch rule actually follows
    plan["chosen_net_mw"] = plan.get("f18_net_mw") if plan["decision"] == "F18" and plan.get("f18_net_mw") \
        else plan["d_net_mw"]
    return plan


def hourly_actual(days):
    if not days or not os.path.exists(PRICE_FILE):
        return {}
    raw = pd.read_csv(PRICE_FILE, parse_dates=["time"])
    lo, hi = pd.Timestamp(min(days)), pd.Timestamp(max(days)) + pd.Timedelta(days=1)
    raw = raw[(raw.time >= lo) & (raw.time < hi)]
    s = raw.groupby("time").price.mean()
    out = {}
    for ds in days:
        d = pd.Timestamp(ds)
        v = s.reindex(pd.date_range(d, periods=24, freq="h"))
        if v.notna().sum() >= 20:
            out[ds] = [num(x, 2) for x in v.ffill().to_numpy()]
    return out


def build(pdir):
    now = datetime.now(TZ)
    start = json.load(open(os.path.join(pdir, "start.json"))) if os.path.exists(os.path.join(pdir, "start.json")) else {}
    first_day = start.get("first_plan_day")
    lp = os.path.join(pdir, "ledger.csv")
    led = pd.read_csv(lp, dtype={"date": str}) if os.path.exists(lp) else pd.DataFrame(columns=["date", "status"])
    led = led.sort_values("date").reset_index(drop=True)
    ok = led[led.status == "settled"]

    # ---- daily rows
    days = []
    for _, r in led.iterrows():
        row = dict(date=r["date"], status=r["status"], decision=r.get("decision") if isinstance(r.get("decision"), str) else None,
                   p_weather=num(r.get("p_weather")), max_price=num(r.get("max_price"), 2),
                   spike=bool(r.get("spike_day")) if r["status"] == "settled" else None,
                   settled_iso=iso_mt(r.get("settled_ts")))
        for s in STRATS:
            row["profit_" + s] = num(r.get("profit_" + s), 2)
        for s in STRATS[:-1]:
            row["capture_" + s] = num(r.get("capture_" + s), 4)
        days.append(row)

    # ---- plans: latest frozen plan + forecast max for recent days
    pl_dir = os.path.join(pdir, "plans")
    plan_days = sorted(f[:-5] for f in os.listdir(pl_dir) if f.endswith(".json")) if os.path.isdir(pl_dir) else []
    latest = load_plan(pdir, plan_days[-1]) if plan_days else None

    recent = [d for d in days[-N_RECENT:]]
    act = hourly_actual([d["date"] for d in recent if d["status"] == "settled"])
    for d in recent:
        p = load_plan(pdir, d["date"]) if d["date"] in plan_days else None
        d["fc_max"] = p["forecast_max"] if p else None
        if p:
            d["hourly_fc"] = p["forecast"]
            d["hourly_net"] = p["chosen_net_mw"]
        if d["date"] in act:
            d["hourly_actual"] = act[d["date"]]

    # ---- summary (running_summary.csv is the source of truth for the CI)
    sp = os.path.join(pdir, "running_summary.csv")
    summary, ci = {}, None
    if os.path.exists(sp) and len(ok):
        sm = pd.read_csv(sp).set_index("strategy")
        for s in STRATS:
            if s in sm.index:
                summary[s] = dict(total_profit=num(sm.loc[s, "total_profit"], 2), capture=num(sm.loc[s, "capture"]),
                                  mean_daily=num(sm.loc[s, "mean_daily_profit"], 2), loss_days=int(sm.loc[s, "loss_days"]))
        r0 = sm.iloc[0]
        ci = dict(diff_capture=num(r0["switch_minus_D_capture"]), lo=num(r0["boot90_lo"]), hi=num(r0["boot90_hi"]),
                  share_gt0=num(r0["boot_share_gt0"], 3),
                  diff_profit=num((ok.profit_switch - ok.profit_D_weather).sum(), 2),
                  n_F18_days=int(r0["n_switch_F18_days"]))

    # ---- cumulative series (settled days only)
    cum = {"dates": ok.date.tolist()}
    for s in STRATS:
        cum[s] = [num(v, 2) for v in ok["profit_" + s].astype(float).cumsum()] if len(ok) else []

    # ---- calendar: every day from first plan day to the latest ledger/plan day
    cal = []
    if first_day:
        end_candidates = [d["date"] for d in days] + ([latest["date"]] if latest else [])
        end = max(end_candidates) if end_candidates else first_day
        by = {d["date"]: d for d in days}
        for d in pd.date_range(first_day, max(end, first_day)):
            ds = d.strftime("%Y-%m-%d")
            r = by.get(ds)
            if r is None:
                st = "planned" if latest and ds == latest["date"] else ("pending" if ds >= now.strftime("%Y-%m-%d") or ds in plan_days else "missing")
                cal.append(dict(date=ds, status=st))
            else:
                cal.append(dict(date=ds, status=r["status"], capture=r.get("capture_switch"),
                                capture_D=r.get("capture_D_weather"), profit=r.get("profit_switch")))

    last_settled_iso = max((d["settled_iso"] for d in days if d["status"] == "settled" and d["settled_iso"]), default=None)
    first_settle_night = (datetime.fromisoformat(first_day) + timedelta(days=1)).strftime("%Y-%m-%d") if first_day else None
    # experimental shadow strategies (src/shadow.py): never part of the live record above
    shadow = None
    sp = os.path.join(pdir, "shadow_summary.csv")
    if os.path.exists(sp):
        ss = pd.read_csv(sp)
        shadow = dict(first_oos=str(ss.first_oos_day.iloc[0]), n=int(ss.n_oos_days.iloc[0]),
                      rows=[dict(name=r.strategy, profit=None if pd.isna(r.total_profit) else round(float(r.total_profit), 0),
                                 capture=None if pd.isna(r.capture) else round(float(r.capture), 4),
                                 diff=None if pd.isna(r.minus_D_capture) else round(float(r.minus_D_capture), 4))
                            for r in ss.itertuples()])
    return dict(
        schema=1,
        shadow=shadow,
        generated_iso=now.isoformat(timespec="seconds"),
        source=os.path.relpath(os.path.abspath(pdir), ROOT),
        simulated=bool(latest and latest.get("mode") == "dryrun") or "simulated" in str(start.get("created", "")),
        first_plan_day=first_day,
        first_settle_night=first_settle_night,
        n_settled=int(len(ok)),
        n_missing=int((led.status == "missing").sum()) + sum(1 for c in cal if c["status"] == "missing" and c["date"] not in set(led.date)),
        last_settled_day=ok.date.max() if len(ok) else None,
        last_settled_iso=last_settled_iso,
        latest_plan=latest,
        summary=summary,
        switch_ci=ci,
        cumulative=cum,
        calendar=cal,
        recent=list(reversed(recent)),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper-dir", default=os.path.join(ROOT, "data", "paper"))
    ap.add_argument("--out", default=os.path.join(ROOT, "src", "site_modules", "data", "live.json"))
    a = ap.parse_args()
    pdir = a.paper_dir if os.path.isabs(a.paper_dir) else os.path.join(ROOT, a.paper_dir)
    data = build(pdir)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(tmp, a.out)
    print(f"wrote {a.out} ({os.path.getsize(a.out):,} B): {data['n_settled']} settled, "
          f"{data['n_missing']} missing, latest plan {data['latest_plan']['date'] if data['latest_plan'] else None}")


if __name__ == "__main__":
    main()
