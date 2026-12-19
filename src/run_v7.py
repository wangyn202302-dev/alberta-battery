"""v7: why does the stochastic MPC lose on calm days, and can a fix beat D_weather?

Run from project root:   .venv/bin/python src/run_v7.py      (after run_v6.py)

Protocol (unchanged): design 2025-03-01 .. 2025-12-31 (diagnosis + every choice), hold-out
2026-01-01 .. 2026-12-08 (frozen choice, reported once). Baseline D_weather = rolling MPC + intraday
correction on the blend+weather forecast (must reproduce results/v6). Scenarios = results/v6 chosen
(analog pool, coverage 0.7, p_mult 1), plus a calm-only version (p_mult = 0, same generator) for the
diagnosis.

Steps
  1. Simulate D_weather, perfect foresight and every S variant (stoch_v7.run_day) on all 648 days,
     keeping hourly actions. Sanity: D and S_v2 reproduce results/v6 daily profits.
  2. Diagnosis on 2025 calm days (max price <= 500): telescoping chain
        D -> S centre-shift, spread 0 (LP equivalence) -> + calm spread (calm-only scenarios)
          -> + spike tail (full scenarios) -> per-scenario shift instead of common shift
          -> + likelihood reweighting (= original S_v2)
     plus: S without intraday info, wear / volume, hour-of-day gap, buy-back cost, SOC paths.
  3. Fix candidates (small grid, all reported): conditioning that mirrors D, capped shift,
     reweight-only, spike reserve, risk overlay on D, planning hurdle. ONE variant chosen by 2025
     capture; switching rule p_weather >= t re-tuned on 2025; 2026 once with bootstrap CI.
"""
from __future__ import annotations

import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                                            # noqa: E402
import stochastic as st                                         # noqa: E402
import run_v3 as r3                                             # noqa: E402
import run_v6 as r6                                             # noqa: E402
import scenarios_v2 as v2                                       # noqa: E402
import scenarios_v3 as s3                                       # noqa: E402
import stoch_v7 as s7                                           # noqa: E402

OUT = "results/v7"
HOLD = "2026-01-01"
N_WORKERS = 12
N_BOOT = 2000
SEED = 0
CALM_FILE = os.path.join(OUT, "scenarios_calmonly.npz")
EXAMPLE = "2025-12-21"
THRESH = r3.THRESH

# ---------------------------------------------------------------- variants
# kind "diag" = diagnosis ablations, "fix" = candidate fixes; every one is simulated and reported.
VARIANTS = {
    # --- diagnosis
    "S_v2 (原条件化, =v6 S(0,1))":       ("diag", dict(cond="v2")),
    "S_无日内信息":                        ("diag", dict(cond="none")),
    "S_只重加权(v2权重)":                  ("diag", dict(cond="reweight")),
    "S_只逐情景平移":                      ("diag", dict(cond="shift")),
    "S_中心平移 g=0 (≈D)":                 ("diag", dict(cond="centre", g=0.0)),
    "S_中心平移 只平静情景":               ("diag", dict(cond="centre"), "calm"),
    # --- fixes
    "F1 中心平移(镜像D)":                  ("fix", dict(cond="centre")),
    "F2 中心平移+重加权":                  ("fix", dict(cond="centre_rw")),
    "F3 中心平移 g=0.5":                   ("fix", dict(cond="centre", g=0.5)),
    "F4 v2 平移封顶 0.3":                  ("fix", dict(cond="v2", cap=0.3)),
    "F5 v2 平移封顶 0.7":                  ("fix", dict(cond="v2", cap=0.7)),
    "F6 只重加权 tau=1 floor=0.5":         ("fix", dict(cond="reweight", tau=1.0, floor=0.5)),
    "F7 只重加权 tau=1 floor=0.2":         ("fix", dict(cond="reweight", tau=1.0, floor=0.2)),
    "F8 v2 + 尖峰储备":                    ("fix", dict(cond="v2", reserve="rule")),
    "F9 中心平移 + 尖峰储备":              ("fix", dict(cond="centre", reserve="rule")),
    "F10 D叠加 中心平移 M=10":             ("fix", dict(cond="centre", overlay=10.0)),
    "F11 D叠加 中心平移 M=50":             ("fix", dict(cond="centre", overlay=50.0)),
    "F12 D叠加 中心平移 M=200":            ("fix", dict(cond="centre", overlay=200.0)),
    "F13 D叠加 v2 M=50":                   ("fix", dict(cond="v2", overlay=50.0)),
    "F14 中心平移 H=5":                    ("fix", dict(cond="centre", H=5.0)),
    "F15 中心平移 H=10":                   ("fix", dict(cond="centre", H=10.0)),
    # added after the first diagnosis (hindsight-bias hypothesis), chosen on 2025 like the rest
    "F16 v2 前4小时非预期":                ("fix", dict(cond="v2", na=4)),
    "F17 v2 全程非预期(=情景均值LP)":      ("fix", dict(cond="v2", na=24)),
    "F18 v2 g=0.5":                        ("fix", dict(cond="v2", g=0.5)),
}
S_V2 = "S_v2 (原条件化, =v6 S(0,1))"


def reserve_for(d, p):
    """run_v2 reserve rule with p_weather: R = 20 MWh * min(1, 2 p) from hour a-1 to m-1."""
    prof = v2.hour_profile(pd.Timestamp(d))
    m = int(prof.argmax())
    a = int(np.argmax(prof >= 0.5 * prof.max()))
    return (cfg.ENERGY_MWH * min(1.0, 2.0 * p), max(a - 1, 0), m)


# ---------------------------------------------------------------- calm-only scenarios
def calm_worker(month_days):
    return {d: s3.scenarios(pd.Timestamp(d), "analog", 0.7, 0.0).astype(np.float32) for d in month_days}


def calm_scenarios(days):
    if os.path.exists(CALM_FILE):
        z = np.load(CALM_FILE)
        return {d: z[d] for d in days}
    months = {}
    for d in days:
        months.setdefault(d[:7], []).append(d)
    with Pool(N_WORKERS) as pool:
        parts = pool.map(calm_worker, list(months.values()), chunksize=1)
    SC = {k: v for p in parts for k, v in p.items()}
    np.savez_compressed(CALM_FILE, **SC)
    return SC


# ---------------------------------------------------------------- simulation
def run_days(idx):
    g = r6._data()
    days, A, F, E, p = g["days"], g["A"], g["F"], g["E"], g["p"]
    SC = np.load(r6.SCEN_FILE)
    SCc = np.load(CALM_FILE)
    rows, hourly = [], []
    for i in idx:
        d, a, f = days[i], A[i], F[i]
        beta = r6._beta(i)
        e_prev = E[i - 1, 23] if i > 0 else 0.0
        sc, scc = SC[d].astype(float), SCc[d].astype(float)
        lg = s7.run_D(a, f, E[i], beta, e_prev)
        res = {"D_weather": dict(profit=lg["cash"].sum(), discharged=lg["d"].sum(),
                                 charge=lg["c"], discharge=lg["d"], soc=np.r_[cfg.SOC_START, lg["soc"]], n_dev=0,
                                 plan0=lg["plan0"])}
        for name, spec in VARIANTS.items():
            v = dict(spec[1])
            if v.get("reserve") == "rule":
                v["reserve"] = reserve_for(d, p[i])
            scen = scc if len(spec) > 2 else sc
            res[name] = s7.run_day(scen, a, f, E[i], beta, e_prev, v)
        pf = st.solve_scenario_lp(a[None, :], [1.0], cfg.SOC_START, cfg.SOC_START, 24)
        res["perfect"] = st.execute_schedule(a, pf["charge"][0], pf["discharge"][0])
        res["perfect"]["n_dev"] = 0
        res["perfect"]["plan0"] = res["perfect"]["profit"]
        for k, r in res.items():
            rows.append((d, k, float(r["profit"]), float(r["discharged"]), int(r["n_dev"]), float(r["plan0"])))
            hourly.append((d, k, np.asarray(r["discharge"]) - np.asarray(r["charge"]), np.asarray(r["soc"])))
    return rows, hourly


def example_records():
    g = r6._data()
    i = g["days"].index(EXAMPLE)
    d, a, f, E = EXAMPLE, g["A"][i], g["F"][i], g["E"]
    sc = np.load(r6.SCEN_FILE)[d].astype(float)
    beta, e_prev = r6._beta(i), E[i - 1, 23]
    return i, a, f, beta, e_prev, sc


# ---------------------------------------------------------------- stats helpers
def cap(x, perf, m):
    return x[m].sum() / perf[m].sum()


def boot_diff(x, base, perf, mask, rng):
    xd, pf = (x - base)[mask], perf[mask]
    n = len(xd)
    idx = rng.integers(0, n, size=(N_BOOT, n))
    s = xd[idx].sum(1) / pf[idx].sum(1)
    return np.quantile(s, [0.05, 0.95]), float((s > 0).mean())


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    s3.weather_forecasts()
    g = r6._data()
    days, A, F, p = g["days"], g["A"], g["F"], g["p"]
    assert len(days) == 648
    dates = np.array(days)
    des, hold = dates < HOLD, dates >= HOLD
    spike = A.max(1) > 500
    calm25 = des & ~spike

    print("calm-only scenarios ...", flush=True)
    calm_scenarios(days)
    print(f"  done {time.time() - t0:.0f}s", flush=True)

    chunks = [list(range(k, len(days), N_WORKERS * 4)) for k in range(N_WORKERS * 4)]
    with Pool(N_WORKERS) as pool:
        parts = pool.map(run_days, chunks)
    daily = pd.DataFrame([r for pt in parts for r in pt[0]],
                         columns=["date", "strategy", "profit", "discharged_mwh", "n_hours_deviate", "planned_at_h0"])
    HR = {(d, k): (net, soc) for pt in parts for (d, k, net, soc) in pt[1]}
    print(f"simulated {time.time() - t0:.0f}s", flush=True)
    W = daily.pivot(index="date", columns="strategy", values="profit").loc[days]
    MW = daily.pivot(index="date", columns="strategy", values="discharged_mwh").loc[days]
    perf = W["perfect"].to_numpy()
    D = W["D_weather"].to_numpy()

    # ---------------- sanity
    v6 = pd.read_csv("results/v6/daily_profit.csv")
    v6w = v6.pivot(index="date", columns="strategy", values="profit").loc[days]
    chk = {"D_weather vs results/v6": np.abs(D - v6w["D_weather"].to_numpy()).max(),
           "S_v2 vs results/v6 S(H=0,g=1)": np.abs(W[S_V2].to_numpy() - v6w["S(H=0,g=1)"].to_numpy()).max(),
           "perfect vs results/v6": np.abs(perf - v6w["perfect"].to_numpy()).max()}
    eq = W["S_中心平移 g=0 (≈D)"].to_numpy() - D
    print("reproduction max|diff| per day:", {k: round(float(v), 4) for k, v in chk.items()})
    print(f"S centre g=0 vs D: max|diff| {np.abs(eq).max():.2f}, days |diff|>1: {(np.abs(eq) > 1).sum()}, "
          f"capture diff 2025 {cap(eq, perf, des):+.4f} 2026 {cap(eq, perf, hold):+.4f}")
    assert all(v < 0.05 for v in chk.values()), chk

    # ---------------- all variants table (no selection)
    def wear(k, m):
        return cfg.DEGRADATION_PER_MWH * MW[k].to_numpy()[m].sum() / perf[m].sum()
    allr = []
    for k in ["D_weather"] + list(VARIANTS):
        x = W[k].to_numpy()
        kind = "baseline" if k == "D_weather" else VARIANTS[k][0]
        allr.append(dict(strategy=k, kind=kind,
                         capture_2025=cap(x, perf, des), capture_2025_calm=cap(x, perf, calm25),
                         capture_2025_spike=cap(x, perf, des & spike),
                         diff_vs_D_2025=cap(x - D, perf, des), diff_vs_D_2025_calm=cap(x - D, perf, calm25),
                         loss_days_2025=int((x[des] < 0).sum()), mwh_per_day_2025=MW[k].to_numpy()[des].mean(),
                         wear_share_2025_calm=wear(k, calm25),
                         capture_2026=cap(x, perf, hold), capture_2026_calm=cap(x, perf, hold & ~spike),
                         capture_2026_spike=cap(x, perf, hold & spike), diff_vs_D_2026=cap(x - D, perf, hold),
                         loss_days_2026=int((x[hold] < 0).sum()), mwh_per_day_2026=MW[k].to_numpy()[hold].mean(),
                         dev_hours_per_day=daily[daily.strategy == k].n_hours_deviate.mean()))
    allv = pd.DataFrame(allr)
    allv.round(4).to_csv(os.path.join(OUT, "all_variants.csv"), index=False)
    pd.set_option("display.width", 250)
    print(allv[["strategy", "capture_2025", "capture_2025_calm", "capture_2025_spike", "diff_vs_D_2025",
                "loss_days_2025", "mwh_per_day_2025", "capture_2026", "diff_vs_D_2026"]].round(4).to_string())

    # ---------------- diagnosis: telescoping chain on 2025 calm days
    chain = [("D_weather", "D_weather (基准)"),
             ("S_中心平移 g=0 (≈D)", "LP 等价性：随机LP、情景散布=0、D 的修正"),
             ("S_中心平移 只平静情景", "(b1) 加上平静情景的散布"),
             ("F1 中心平移(镜像D)", "(b2) 加上尖峰情景（肥尾）"),
             ("S_只逐情景平移", "(a1) 公共平移 → 逐情景平移（v2 平移）"),
             (S_V2, "(a2) 加上似然重加权 = 原 S_v2")]
    dg = []
    prev = None
    for k, lab in chain:
        x = W[k].to_numpy()
        c = cap(x, perf, calm25)
        hr = np.array([HR[(d, k)][0] for d in days])
        r = dict(step=lab, strategy=k, capture_2025_calm=c, step_change=(c - prev) if prev is not None else np.nan,
                 capture_2025_spike=cap(x, perf, des & spike), capture_2025=cap(x, perf, des),
                 mwh_per_day_calm=MW[k].to_numpy()[calm25].mean(),
                 wear_share_calm=wear(k, calm25), loss_days_calm=int((x[calm25] < 0).sum()))
        prev = c
        dg.append(r)
    dg = pd.DataFrame(dg)

    # hour-of-day cash and SOC on 2025 calm days
    def hourly_cash(k, m):
        net = np.array([HR[(d, k)][0] for d in days])
        dis = np.clip(net, 0, None)
        return (A * net - cfg.DEGRADATION_PER_MWH * dis)[m]

    def soc_path(k, m):
        return np.array([HR[(d, k)][1] for d in days])[m]
    hc = {k: hourly_cash(k, calm25).sum(0) / perf[calm25].sum() for k in ["D_weather", S_V2, "F1 中心平移(镜像D)",
                                                                          "S_无日内信息"]}
    # buy-back cost: energy charged at prices above the day's D-weather point forecast 75th pct
    def buyback(k, m):
        net = np.array([HR[(d, k)][0] for d in days])
        ch = np.clip(-net, 0, None)
        thr = np.quantile(F, 0.75, axis=1)[:, None]
        hi_ = A > thr
        return float((ch * A * hi_)[m].sum() / perf[m].sum())
    extra = []
    for k in ["D_weather", "S_无日内信息", "S_只重加权(v2权重)", "S_只逐情景平移", "S_中心平移 只平静情景",
              "F1 中心平移(镜像D)", S_V2, "F16 v2 前4小时非预期", "F17 v2 全程非预期(=情景均值LP)"]:
        sp_ = soc_path(k, calm25)
        extra.append(dict(strategy=k, capture_2025_calm=cap(W[k].to_numpy(), perf, calm25),
                          buyback_cost_share=buyback(k, calm25),
                          mean_soc_h06=sp_[:, 7].mean(), mean_soc_h12=sp_[:, 13].mean(),
                          mean_soc_h17=sp_[:, 18].mean(),
                          cash_share_h0_11=hourly_cash(k, calm25)[:, :12].sum() / perf[calm25].sum(),
                          cash_share_h12_17=hourly_cash(k, calm25)[:, 12:18].sum() / perf[calm25].sum(),
                          cash_share_h18_23=hourly_cash(k, calm25)[:, 18:].sum() / perf[calm25].sum(),
                          loss_days_calm=int((W[k].to_numpy()[calm25] < 0).sum())))
    extra = pd.DataFrame(extra)
    PL = daily.pivot(index="date", columns="strategy", values="planned_at_h0").loc[days]
    extra["planned_h0_share"] = [PL[k].to_numpy()[calm25].sum() / perf[calm25].sum() for k in extra.strategy]
    extra["optimism_pp"] = extra.planned_h0_share - extra.capture_2025_calm
    with open(os.path.join(OUT, "diagnosis_calm2025.csv"), "w") as fh:
        dg.round(4).to_csv(fh, index=False)
        fh.write("\n")
        extra.round(4).to_csv(fh, index=False)
    print("\nDIAGNOSIS (2025 calm days, n=%d):" % calm25.sum())
    print(dg.round(4).to_string())
    print(extra.round(3).to_string())

    # gap concentration: how much of S_v2 - D calm loss sits in the worst days
    gap = (W[S_V2].to_numpy() - D)[calm25]
    srt = np.sort(gap)
    print(f"S_v2 - D on 2025 calm days: total {gap.sum():,.0f} CAD; worst 10 days {srt[:10].sum():,.0f}, "
          f"worst 30 {srt[:30].sum():,.0f}; days S worse by >100: {(gap < -100).sum()}, better by >100: {(gap > 100).sum()}")

    # ---------------- selection on 2025
    fixes = allv[allv.kind == "fix"]          # diagnostics (incl. the g=0 copy of D) are not candidates
    best = fixes.loc[fixes.capture_2025.idxmax()]
    SF = best.strategy
    print(f"\nchosen S variant (2025 capture): {SF}  2025 {best.capture_2025:.4f}")
    Sx = W[SF].to_numpy()
    tune = []
    for t in THRESH + [np.inf]:
        x = np.where(p >= t, Sx, D)
        tune.append(dict(rule=f"p_weather>={t:g} -> {SF}, else D", t=t, capture_2025=cap(x, perf, des),
                         capture_2026=cap(x, perf, hold)))
    for t in [-np.inf]:
        tune.append(dict(rule=f"always {SF}", t=t, capture_2025=cap(Sx, perf, des), capture_2026=cap(Sx, perf, hold)))
    tune = pd.DataFrame(tune)
    tune.round(4).to_csv(os.path.join(OUT, "switch_tuning.csv"), index=False)
    tb = tune.loc[tune.capture_2025.idxmax()]
    tsel = tb.t
    print(tune.round(4).to_string())

    # ---------------- final comparison
    rng = np.random.default_rng(SEED)
    sw = np.where(p >= tsel, Sx, D)
    sw_m = np.where(p >= tsel, MW[SF], MW["D_weather"])
    lab_sw = (f"切换 p_weather≥{tsel:g} 用 {SF} (2025选)" if np.isfinite(tsel) and tsel > -np.inf
              else ("2025选=从不切换(=D)" if tsel == np.inf else f"2025选=总是 {SF}"))
    strat = {"D_weather (基准)": (D, MW["D_weather"]),
             "S_v2 原条件化 (v6)": (W[S_V2].to_numpy(), MW[S_V2]),
             f"{SF} (2025选定的修正)": (Sx, MW[SF]),
             lab_sw: (sw, sw_m),
             f"神谕 max(D, {SF}) (不可实现)": (np.maximum(D, Sx), np.where(Sx > D, MW[SF], MW["D_weather"])),
             "神谕 max(D, S_v2) (参考)": (np.maximum(D, W[S_V2].to_numpy()), np.full(len(D), np.nan)),
             "完美预知": (perf, MW["perfect"])}
    rows = []
    for name, (x, mwh) in strat.items():
        mwh = np.asarray(mwh, float)
        r = {"strategy": name}
        for lab, m in [("2025_design", des), ("2026_holdout", hold)]:
            r[f"profit_{lab}"] = round(x[m].sum())
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        for lab, m in [("2025_spike", des & spike), ("2025_calm", des & ~spike),
                       ("2026_spike", hold & spike), ("2026_calm", hold & ~spike)]:
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        r["diff_vs_D_2025"] = round(cap(x - D, perf, des), 4)
        r["diff_vs_D_2026"] = round(cap(x - D, perf, hold), 4)
        (lo, hi), pgt = boot_diff(x, D, perf, hold, rng)
        r["boot90_lo_2026"], r["boot90_hi_2026"], r["boot_share_gt0_2026"] = round(lo, 4), round(hi, 4), round(pgt, 3)
        r["loss_days_2025"] = int((x[des] < 0).sum())
        r["loss_days_2026"] = int((x[hold] < 0).sum())
        r["mwh_per_day_2026"] = round(float(np.nanmean(mwh[hold])), 1) if np.isfinite(mwh).any() else np.nan
        rows.append(r)
    comp = pd.DataFrame(rows)
    comp.to_csv(os.path.join(OUT, "comparison.csv"), index=False)
    print(comp.drop(columns=["profit_2025_design", "profit_2026_holdout"]).to_string())
    print("days: 2025", des.sum(), "calm", calm25.sum(), "| 2026", hold.sum(), "calm", (hold & ~spike).sum())

    out = daily.copy()
    out["p_weather"] = out.date.map(dict(zip(days, p)))
    out["spike_day"] = out.date.map(dict(zip(days, spike)))
    out["period"] = np.where(out.date < HOLD, "2025_design", "2026_holdout")
    out.round(4).sort_values(["date", "strategy"]).to_csv(os.path.join(OUT, "daily_profit.csv"), index=False)

    # ---------------- example day hour by hour
    i, a, f, beta, e_prev, sc = example_records()
    E = g["E"]
    exs = {"D_weather": None, S_V2: VARIANTS[S_V2][1], SF: VARIANTS[SF][1] if SF in VARIANTS else None}
    recs = {}
    for k, v in exs.items():
        if v is None:
            lg = s7.run_D(a, f, E[i], beta, e_prev)
            recs[k] = pd.DataFrame(dict(hour=np.arange(24), price=a, fc_point=f, net=lg["d"] - lg["c"],
                                        soc_end=lg["soc"], cash=lg["cash"]))
        else:
            vv = dict(v)
            if vv.get("reserve") == "rule":
                vv["reserve"] = reserve_for(EXAMPLE, p[i])
            r = s7.run_day(sc, a, f, E[i], beta, e_prev, vv, record=True)
            df = pd.DataFrame(r["rec"]); df["net"] = df.discharge - df.charge
            recs[k] = df
    ex = pd.concat([d_.assign(strategy=k) for k, d_ in recs.items()])
    ex.round(3).to_csv(os.path.join(OUT, f"example_{EXAMPLE}.csv"), index=False)
    for k, d_ in recs.items():
        print(f"{EXAMPLE} {k}: profit {d_.cash.sum():,.0f}")

    plots(recs, dg, hc, comp, allv, SF, D, perf, hold, a, f)
    print(f"total runtime {time.time() - t0:.0f}s")


def plots(recs, dg, hc, comp, allv, SF, D, perf, hold, a, f):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: F811
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    cols = {"D_weather": "#257de0", S_V2: "#f47230", SF: "#00a37a"}

    # 1. example day
    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(11, 10), sharex=True,
                                        gridspec_kw={"height_ratios": [3, 2, 1.6]})
    hrs = np.arange(24)
    ax1.plot(hrs, a, "k-", lw=2.2, marker="o", ms=3, label="实际电价")
    ax1.plot(hrs, f, "--", color="#7f7f7f", lw=1.3, label="天气点预测（0 点）")
    for k in [S_V2, SF]:
        d_ = recs[k]
        if "scen_mean_h" in d_:
            ax1.plot(hrs, d_.scen_mean_h, "-", color=cols[k], lw=1.3, alpha=.9,
                     label=f"{k}: 当小时条件化后的情景均值")
    ax1.set_yscale("symlog", linthresh=50); ax1.set_ylabel("加元/MWh (symlog)")
    ax1.set_title(f"{EXAMPLE}：每小时的动作和电量（利润 " +
                  "，".join(f"{k.split(' ')[0]} {recs[k].cash.sum():,.0f}" for k in recs) + "）")
    ax1.legend(fontsize=8, frameon=False)
    w = 0.27
    for j, k in enumerate(recs):
        ax2.bar(hrs + (j - 1) * w, recs[k].net, w, color=cols[k], label=k)
    ax2.axhline(0, color="#999", lw=.8); ax2.set_ylabel("放电(+)/充电(-) MW"); ax2.legend(fontsize=8, frameon=False)
    for k in recs:
        ax3.plot(hrs, recs[k].soc_end, "-o", ms=3, color=cols[k], label=k)
    ax3.set_ylabel("小时末电量 MWh"); ax3.set_xlabel("小时"); ax3.set_xticks(hrs)
    for ax in (ax1, ax2, ax3):
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, f"example_{EXAMPLE}.png"), dpi=140); plt.close(fig)

    # 2. diagnosis: chain + hour-of-day gap
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5))
    y = np.arange(len(dg))[::-1]
    ax1.barh(y, dg.capture_2025_calm, color=["#257de0"] + ["#f47230"] * (len(dg) - 1), height=.6)
    for yy, (_, r) in zip(y, dg.iterrows()):
        s = f"{r.capture_2025_calm:.1%}" + ("" if np.isnan(r.step_change) else f"  ({r.step_change * 100:+.1f} pp)")
        ax1.text(r.capture_2025_calm + .005, yy, s, va="center", fontsize=8)
    ax1.set_yticks(y); ax1.set_yticklabels(dg.step, fontsize=8)
    ax1.set_xlabel("2025 平静日捕获率"); ax1.set_title("平静日差距拆解（逐步把 D 变成原 S_v2）")
    ax1.set_xlim(0, max(dg.capture_2025_calm) * 1.3)
    for k, v in hc.items():
        ax2.plot(np.arange(24), v * 100, "-o", ms=3, label=k)
    ax2.axhline(0, color="#999", lw=.8)
    ax2.set_xlabel("小时"); ax2.set_ylabel("每小时现金 / 完美预知利润 (%)")
    ax2.set_title("2025 平静日：按小时的现金（负 = 买电）"); ax2.legend(fontsize=8, frameon=False)
    for ax in (ax1, ax2):
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "diagnosis_calm2025.png"), dpi=140); plt.close(fig)

    # 3. variants 2025 vs 2026 + final CI
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5))
    v = allv
    ax1.scatter(v.capture_2025, v.capture_2026, c=["#257de0" if k == "baseline" else ("#999" if k == "diag" else "#f47230")
                                                   for k in v.kind], s=30)
    for _, r in v.iterrows():
        ax1.annotate(r.strategy.split(" ")[0], (r.capture_2025, r.capture_2026), fontsize=7, xytext=(3, 2),
                     textcoords="offset points")
    dd = v[v.strategy == "D_weather"].iloc[0]
    ax1.axvline(dd.capture_2025, color="#257de0", ls=":", lw=1); ax1.axhline(dd.capture_2026, color="#257de0", ls=":", lw=1)
    ax1.set_xlabel("2025 捕获率（选择用）"); ax1.set_ylabel("2026 捕获率（留出）")
    ax1.set_title("全部变体：蓝虚线 = D_weather；灰 = 诊断，橙 = 修正候选")
    cs = comp[comp.strategy != "完美预知"].reset_index(drop=True)
    y = np.arange(len(cs))[::-1]
    base = cap(D, perf, hold)
    for yy, (_, r) in zip(y, cs.iterrows()):
        col = "#257de0" if r.strategy.startswith("D_") else ("#999" if "神谕" in r.strategy else "#f47230")
        ax2.barh(yy, r.capture_2026_holdout, color=col, height=.6)
        if not r.strategy.startswith("D_") and r.boot90_hi_2026 - r.boot90_lo_2026 > 1e-9:
            ax2.errorbar(r.capture_2026_holdout, yy, xerr=[[r.capture_2026_holdout - (base + r.boot90_lo_2026)],
                                                           [(base + r.boot90_hi_2026) - r.capture_2026_holdout]],
                         color="#191919", capsize=3, lw=1.2)
        ax2.text(r.capture_2026_holdout + .004, yy + .22, f"{r.capture_2026_holdout:.1%}", fontsize=8)
    ax2.axvline(base, color="#257de0", ls="--", lw=1)
    ax2.set_yticks(y); ax2.set_yticklabels(cs.strategy, fontsize=8); ax2.set_xlim(.35, .8)
    ax2.set_xlabel("2026 留出期捕获率（黑线 = 相对 D 差值的 90% 自助法区间）")
    for ax in (ax1, ax2):
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "variants_and_holdout.png"), dpi=140); plt.close(fig)


if __name__ == "__main__":
    main()
