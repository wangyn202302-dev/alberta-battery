"""v6: a fair re-test of stochastic MPC on top of the weather-enhanced forecast.

Run from project root:   .venv/bin/python src/run_v6.py      (after run_v5.py)

Protocol (same as run_v3 / run_v5)
  design   : 2025-03-01 .. 2025-12-31  -> every choice below is made here
  hold-out : 2026-01-01 .. 2026-12-08  -> frozen choices, reported once
Baseline  D_weather = MPC + intraday correction on the blend+weather (w = 0.5) forecast, beta fitted
          on that forecast's own errors (must reproduce results/v5 daily profits).

Steps
  1. Scenarios v3 (src/scenarios_v3.py): v2 calm/spike mixture centred on the weather forecast, calm
     residual pool = weather forecast's own past residuals (days < D only), spike share = p_weather.
     Grid: POOL (recency | analog = weather k-NN), COV_TARGET (kappa calibration target), P_MULT
     (spike-share multiplier). Quality per combo: 10-90 coverage, CRPS (price, log), pinball.
     Old v2 scenarios (results/v2) for reference.
  2. Money tuning of the scenario generator: S(0,1) on every combo; the combo is chosen by 2025
     S(0,1) capture (decision-relevant criterion); CRPS-best combo is reported as well.
  3. With the chosen scenarios: S_weather(H, g) grid (hurdle H, spread shrink g, as run_v3),
     Blend(b) with p_weather, a CVaR variant (lam = 0.5, alpha = 0.1), perfect foresight.
     Hour-by-hour execution on actual prices with the shared physics (stochastic.execute_hour, _finish).
  4. run_v3 rule families on 2025 (a switch, b1 S-calmfix, b2 S-adaptive, c blend), frozen, 2026 once;
     bootstrap 90 % CI of the 2026 capture difference vs D_weather; oracle switch = upper bound.
  5. Spike-day (max > 500) vs calm-day capture.
"""
from __future__ import annotations

import itertools
import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                                            # noqa: E402
import stochastic as st                                         # noqa: E402
import rolling_mpc as rm                                        # noqa: E402
import run_v2 as r2                                             # noqa: E402
import run_v3 as r3                                             # noqa: E402
import scenarios_v3 as s3                                       # noqa: E402

OUT = "results/v6"
HOLD = "2026-01-01"
POOLS = ["recency", "analog"]
COV_T = [0.7, 0.8, 0.9]
P_MULT = [0.5, 1.0, 1.5]
HURDLES = r3.HURDLES
SHRINKS = r3.SHRINKS
BLEND_B = r3.BLEND_B
THRESH = r3.THRESH
CVAR_LAM, CVAR_ALPHA = 0.5, 0.1
N_BOOT = 2000
N_WORKERS = 6
SEED = 0
SCEN_FILE = os.path.join(OUT, "scenarios_v3_chosen.npz")
D_COL = "MPC+修正, blend+weather w=0.5"

_G: dict = {}


def _data():
    if _G:
        return _G
    days, A, _ = rm.load_data()
    FC = s3.weather_forecasts()
    F = np.array([FC[pd.Timestamp(d)] for d in days])
    E = rm.log_err(A, F)
    p = s3.p_weather().loc[pd.DatetimeIndex(days)].to_numpy()
    _G.update(days=days, A=A, F=F, E=E, p=p)
    return _G


def _beta(i):
    E = _G["E"]
    return rm.fit_beta(E[:i].ravel()) if i >= rm.MIN_HIST_DAYS else np.zeros(25)


def stoch_mpc(scen, actual, beta, e_prev, H=0.0, lam=0.0):
    """= run_v3.stoch_mpc (run_v2 conditioning + planning hurdle H) with an optional CVaR term."""
    S = scen.shape[0]
    prior = np.full(S, 1.0 / S)
    soc = cfg.SOC_START
    socs, chs, dss, cash = [soc], [], [], 0.0
    for h in range(24):
        w, adj = r2.condition_v2(scen, actual, h, prior, beta, e_prev)
        with r3.planning_wear(H):
            r = st.solve_scenario_lp(adj[:, h:], w, soc, cfg.SOC_START, 1, lam, CVAR_ALPHA)
        soc, ch, ds, cs = st.execute_hour(soc, r["charge"][0, 0], r["discharge"][0, 0], actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
    return st._finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)


# ================================================================ step 1+2: scenario grid
def combo_worker(combo):
    pool, cov_t, pm = combo
    g = _data()
    days, A = g["days"], g["A"]
    rows = []
    for i, d in enumerate(days):
        ts = pd.Timestamp(d)
        sc = s3.scenarios(ts, pool, cov_t, pm)
        q = s3.day_quality(sc, A[i])
        e_prev = g["E"][i - 1, 23] if i > 0 else 0.0
        r = stoch_mpc(sc, A[i], _beta(i), e_prev)
        rows.append(dict(date=d, pool=pool, cov_target=cov_t, p_mult=pm,
                         kappa=s3.kappa(ts, pool, cov_t, pm), S01_profit=r["profit"], **q))
    return rows


def old_v2_quality(days, A):
    SC = r2.v2.load_scenarios()
    return pd.DataFrame([dict(date=d, **s3.day_quality(SC[d].astype(float), A[i])) for i, d in enumerate(days)])


# ================================================================ step 3: main simulation
def run_days(idx):
    g = _data()
    days, A, F, E, p = g["days"], g["A"], g["F"], g["E"], g["p"]
    SC = np.load(SCEN_FILE)
    rows = []
    for i in idx:
        d, a, f = days[i], A[i], F[i]
        beta = _beta(i)
        e_prev = E[i - 1, 23] if i > 0 else 0.0
        sc = SC[d].astype(float)
        res = {}

        def e_last(h):
            return e_prev if h == 0 else E[i, h - 1]
        lg = rm.run_day(a, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
        res["D_weather"] = dict(profit=lg["cash"].sum(), discharged=lg["d"].sum())
        for gg in SHRINKS:
            scg = r3.shrink(sc, f, gg)
            for H in HURDLES:
                res[r3.s_name(H, gg)] = stoch_mpc(scg, a, beta, e_prev, H)
        res[f"S_CVaR(lam={CVAR_LAM:g})"] = stoch_mpc(sc, a, beta, e_prev, 0.0, CVAR_LAM)
        for b in BLEND_B:
            res[f"Blend(b={b:g})"] = r3.blend_day(sc, a, f, E[i], beta, e_prev, min(1.0, p[i] / b))
        pf = st.solve_scenario_lp(a[None, :], [1.0], cfg.SOC_START, cfg.SOC_START, 24)
        res["perfect"] = st.execute_schedule(a, pf["charge"][0], pf["discharge"][0])
        for k, v in res.items():
            rows.append((d, k, round(float(v["profit"]), 4), round(float(v["discharged"]), 4)))
    return rows


# ================================================================ helpers
def cap(x, perf, m):
    return x[m].sum() / perf[m].sum()


def boot_diff(x, base, perf, mask, rng):
    xd, pf = (x - base)[mask], perf[mask]
    n = len(xd)
    idx = rng.integers(0, n, size=(N_BOOT, n))
    s = xd[idx].sum(1) / pf[idx].sum(1)
    return np.quantile(s, [0.05, 0.95]), float((s > 0).mean())


def parse(s):
    return {k: float(v) for k, v in (kv.split("=") for kv in s.split(","))}


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    s3.weather_forecasts()                       # builds / loads the extended forecast file
    g = _data()
    days, A, F = g["days"], g["A"], g["F"]
    assert len(days) == 648
    dates = np.array(days)
    des, hold = dates < HOLD, dates >= HOLD
    spike = A.max(1) > 500
    v5 = pd.read_csv("results/v5/daily_profit.csv").set_index("date").loc[days]
    perf_v5 = v5["perfect"].to_numpy()

    # ---------------- step 1+2: scenario grid (quality + S(0,1) money)
    combos = list(itertools.product(POOLS, COV_T, P_MULT))
    print(f"scenario grid: {len(combos)} combos ...", flush=True)
    with Pool(N_WORKERS) as pool:
        parts = pool.map(combo_worker, combos, chunksize=1)
    grid = pd.DataFrame([r for p in parts for r in p])
    grid["period"] = np.where(grid.date < HOLD, "2025_design", "2026_holdout")
    print(f"grid done {time.time() - t0:.0f}s", flush=True)
    old = old_v2_quality(days, A)
    old["period"] = np.where(old.date < HOLD, "2025_design", "2026_holdout")
    old_v3 = pd.read_csv("results/v3/daily_profit.csv")
    old_s = old_v3[old_v3.strategy == "S(H=0,g=1)"].set_index("date").profit.loc[days]
    old["S01_profit"] = old_s.to_numpy()

    pmap = dict(zip(days, perf_v5))
    qcols = ["cover80", "crps", "crps_log", "pinball", "width80"]
    rows = []
    for (pl, ct, pm), gg in grid.groupby(["pool", "cov_target", "p_mult"]):
        r = dict(scenarios=f"v3 pool={pl},cov={ct:g},pmult={pm:g}", pool=pl, cov_target=ct, p_mult=pm)
        for per, gp in gg.groupby("period"):
            for c in qcols:
                r[f"{c}_{per}"] = gp[c].mean()
            sp_ = gp.date.map(dict(zip(days, spike)))
            r[f"cover80_spikedays_{per}"] = gp.cover80[sp_].mean()
            r[f"cover80_calmdays_{per}"] = gp.cover80[~sp_].mean()
            r[f"S01_capture_{per}"] = gp.S01_profit.sum() / gp.date.map(pmap).sum()
        r["kappa_mean"] = gg.kappa.mean()
        rows.append(r)
    r = dict(scenarios="v2 (old blend centre, results/v2)", pool="v2", cov_target=0.8, p_mult=1.0)
    for per, gp in old.groupby("period"):
        for c in qcols:
            r[f"{c}_{per}"] = gp[c].mean()
        sp_ = gp.date.map(dict(zip(days, spike)))
        r[f"cover80_spikedays_{per}"] = gp.cover80[sp_].mean()
        r[f"cover80_calmdays_{per}"] = gp.cover80[~sp_].mean()
        r[f"S01_capture_{per}"] = gp.S01_profit.sum() / gp.date.map(pmap).sum()
    rows.append(r)
    sq = pd.DataFrame(rows)
    i_money = sq[sq.pool != "v2"].S01_capture_2025_design.idxmax()
    i_crps = sq[sq.pool != "v2"].crps_2025_design.idxmin()
    sq["chosen_by_2025_money"] = sq.index == i_money
    sq["best_2025_crps"] = sq.index == i_crps
    sq.round(4).to_csv(os.path.join(OUT, "scenario_quality_tuning.csv"), index=False)
    pd.set_option("display.width", 260)
    print(sq[["scenarios", "cover80_2025_design", "cover80_2026_holdout", "crps_2025_design", "crps_2026_holdout",
              "crps_log_2025_design", "crps_log_2026_holdout", "pinball_2025_design", "pinball_2026_holdout",
              "S01_capture_2025_design", "S01_capture_2026_holdout", "kappa_mean"]].round(4).to_string())
    ch = sq.loc[i_money]
    print("chosen scenario combo (2025 S(0,1) money):", ch.scenarios, "| CRPS-best:", sq.loc[i_crps, "scenarios"])
    # analog vs recency on 2025 (same cov/pmult): mean differences
    pv = sq[sq.pool != "v2"].set_index(["cov_target", "p_mult", "pool"])
    ar = (pv.xs("analog", level="pool")[["crps_2025_design", "S01_capture_2025_design"]]
          - pv.xs("recency", level="pool")[["crps_2025_design", "S01_capture_2025_design"]])
    print("analog - recency (2025), per (cov, pmult):\n", ar.round(4).to_string())

    SC = {d: s3.scenarios(pd.Timestamp(d), ch.pool, ch.cov_target, ch.p_mult).astype(np.float32) for d in days}
    np.savez_compressed(SCEN_FILE, **SC)

    # ---------------- step 3: main simulation
    print("main simulation ...", flush=True)
    chunks = [list(range(k, len(days), N_WORKERS * 4)) for k in range(N_WORKERS * 4)]
    with Pool(N_WORKERS) as pool:
        parts = pool.map(run_days, chunks)
    daily = pd.DataFrame([r for p in parts for r in p], columns=["date", "strategy", "profit", "discharged_mwh"])
    print(f"simulated {time.time() - t0:.0f}s", flush=True)
    W = daily.pivot(index="date", columns="strategy", values="profit").loc[days]
    MW = daily.pivot(index="date", columns="strategy", values="discharged_mwh").loc[days]
    perf = W["perfect"].to_numpy()
    chk = {"D_weather vs results/v5": np.abs(W["D_weather"].to_numpy() - v5[D_COL].to_numpy()).max(),
           "perfect vs results/v5": np.abs(perf - perf_v5).max()}
    s01_grid = grid[(grid.pool == ch.pool) & (grid.cov_target == ch.cov_target) & (grid.p_mult == ch.p_mult)]
    chk["S(0,1) vs grid run"] = np.abs(W[r3.s_name(0, 1)].to_numpy() - s01_grid.set_index("date").S01_profit.loc[days].to_numpy()).max()
    print("reproduction max|diff| per day:", {k: round(float(v), 4) for k, v in chk.items()})
    assert all(v < 0.05 for v in chk.values()), chk

    p = g["p"]
    D = W["D_weather"].to_numpy()
    S0 = W[r3.s_name(0, 1)].to_numpy()
    Sn = {(H, gg): W[r3.s_name(H, gg)].to_numpy() for H in HURDLES for gg in SHRINKS}
    S_old = old_s.to_numpy()

    # ---------------- step 4: rule families on 2025
    tune = []
    for t in THRESH + [np.inf]:
        x = np.where(p >= t, S0, D)
        tune.append(("a 切换", f"t={t:g}", cap(x, perf, des), cap(x, perf, hold)))
    for (H, gg), x in Sn.items():
        tune.append(("b1 随机MPC统一修正", f"H={H:g},g={gg:g}", cap(x, perf, des), cap(x, perf, hold)))
    for t in THRESH:
        for (H, gg), x in Sn.items():
            y = np.where(p >= t, S0, x)
            tune.append(("b2 随机MPC按p自适应", f"t={t:g},H={H:g},g={gg:g}", cap(y, perf, des), cap(y, perf, hold)))
    for b in BLEND_B:
        x = W[f"Blend(b={b:g})"].to_numpy()
        tune.append(("c 软混合", f"b={b:g}", cap(x, perf, des), cap(x, perf, hold)))
    for t in THRESH + [np.inf]:
        x = np.where(p >= t, S_old, D)
        tune.append(("ref 切换到旧S(v3)", f"t={t:g}", cap(x, perf, des), cap(x, perf, hold)))
    tune = pd.DataFrame(tune, columns=["family", "setting", "capture_2025_in_sample", "capture_2026_holdout"])
    tune.round(4).to_csv(os.path.join(OUT, "rule_tuning_grid.csv"), index=False)
    best = tune.loc[tune.groupby("family").capture_2025_in_sample.idxmax()].set_index("family")
    print(best.round(4).to_string())
    pa, pb1, pb2, pc = (parse(best.loc[f, "setting"]) for f in ["a 切换", "b1 随机MPC统一修正", "b2 随机MPC按p自适应", "c 软混合"])
    pr_ = parse(best.loc["ref 切换到旧S(v3)", "setting"])
    ta_ = tune[(tune.family == "a 切换") & ~tune.setting.str.contains("inf")]
    tfin = parse(ta_.loc[ta_.capture_2025_in_sample.idxmax(), "setting"])["t"]

    def sw(t, Sx=S0, Sm=MW[r3.s_name(0, 1)]):
        return np.where(p >= t, Sx, D), np.where(p >= t, Sm, MW["D_weather"])
    lab_a = f"a 切换 t={pa['t']:g} (2025选)" if np.isfinite(pa["t"]) else "a 切换 2025选=从不切换(=D_weather)"
    strat = {
        "D_weather: MPC+修正, blend+weather (基准)": (D, MW["D_weather"]),
        "S_weather(0,1): 随机MPC, 新情景": (S0, MW[r3.s_name(0, 1)]),
        f"S_weather CVaR lam={CVAR_LAM:g}": (W[f"S_CVaR(lam={CVAR_LAM:g})"].to_numpy(), MW[f"S_CVaR(lam={CVAR_LAM:g})"]),
        "S_old(0,1): v3 旧情景 (参考)": (S_old, np.full(len(D), np.nan)),
        lab_a: sw(pa["t"]),
        f"a 切换 t={tfin:g} (2025最佳有限门槛)": sw(tfin),
        "a 切换 t=0.20 (固定)": sw(0.20),
        f"b1 {r3.s_name(pb1['H'], pb1['g'])} (2025选)": (Sn[(pb1["H"], pb1["g"])], MW[r3.s_name(pb1["H"], pb1["g"])]),
        f"b2 p>={pb2['t']:g}用S否则{r3.s_name(pb2['H'], pb2['g'])} (2025选)":
            (np.where(p >= pb2["t"], S0, Sn[(pb2["H"], pb2["g"])]),
             np.where(p >= pb2["t"], MW[r3.s_name(0, 1)], MW[r3.s_name(pb2["H"], pb2["g"])])),
        f"c 软混合 b={pc['b']:g} (2025选)": (W[f"Blend(b={pc['b']:g})"].to_numpy(), MW[f"Blend(b={pc['b']:g})"]),
        (f"ref 切换到旧S t={pr_['t']:g} (2025选)" if np.isfinite(pr_["t"]) else "ref 切换到旧S 2025选=从不切换"):
            (np.where(p >= pr_["t"], S_old, D), np.full(len(D), np.nan)),
        "神谕切换 max(D_weather,S_weather) (不可实现)": (np.maximum(D, S0), np.where(S0 > D, MW[r3.s_name(0, 1)], MW["D_weather"])),
        "完美预知": (perf, MW["perfect"]),
    }
    rng = np.random.default_rng(SEED)
    rows = []
    for name, (x, mwh) in strat.items():
        mwh = np.asarray(mwh, float)
        r = {"strategy": name}
        for lab, m in [("2025_design", des), ("2026_holdout", hold), ("all", np.ones_like(des))]:
            r[f"profit_{lab}"] = round(x[m].sum())
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        for lab, m in [("2025_spikedays", des & spike), ("2025_calmdays", des & ~spike),
                       ("2026_spikedays", hold & spike), ("2026_calmdays", hold & ~spike)]:
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        r["diff_vs_Dw_2025"] = round(cap(x, perf, des) - cap(D, perf, des), 4)
        r["diff_vs_Dw_2026"] = round(cap(x, perf, hold) - cap(D, perf, hold), 4)
        (lo, hi), pgt = boot_diff(x, D, perf, hold, rng)
        r["boot90_lo_2026"], r["boot90_hi_2026"], r["boot_share_gt0_2026"] = round(lo, 4), round(hi, 4), round(pgt, 3)
        r["loss_days_2026"] = int((x[hold] < 0).sum())
        r["mwh_per_day_2026"] = round(float(np.nanmean(mwh[hold])), 1) if np.isfinite(mwh).any() else np.nan
        if name == "完美预知":
            for k in ["diff_vs_Dw_2026", "boot90_lo_2026", "boot90_hi_2026", "boot_share_gt0_2026"]:
                r[k] = np.nan
        rows.append(r)
    comp = pd.DataFrame(rows)
    comp.to_csv(os.path.join(OUT, "comparison.csv"), index=False)
    print(comp[["strategy", "capture_2025_design", "capture_2026_holdout", "capture_2025_spikedays",
                "capture_2025_calmdays", "capture_2026_spikedays", "capture_2026_calmdays", "diff_vs_Dw_2025",
                "diff_vs_Dw_2026", "boot90_lo_2026", "boot90_hi_2026", "boot_share_gt0_2026",
                "loss_days_2026", "mwh_per_day_2026"]].to_string())
    print("days: design", des.sum(), "hold-out", hold.sum(), "spike 2025", (des & spike).sum(),
          "spike 2026", (hold & spike).sum())
    print("S_weather(0,1) beats D_weather (+1 CAD) on", round(float((S0 > D + 1)[hold].mean()), 3), "of 2026 days")

    # all simulated strategies (no selection) for transparency
    allr = []
    for k in W.columns:
        x = W[k].to_numpy()
        allr.append(dict(strategy=k, capture_2025=cap(x, perf, des), capture_2026=cap(x, perf, hold),
                         capture_2026_spike=cap(x, perf, hold & spike), capture_2026_calm=cap(x, perf, hold & ~spike)))
    pd.DataFrame(allr).round(4).to_csv(os.path.join(OUT, "all_simulated_capture.csv"), index=False)

    out = daily.copy()
    out["p_weather"] = out.date.map(dict(zip(days, p)))
    out["spike_day"] = out.date.map(dict(zip(days, spike)))
    out["period"] = np.where(out.date < HOLD, "2025_design", "2026_holdout")
    out.sort_values(["date", "strategy"]).to_csv(os.path.join(OUT, "daily_profit.csv"), index=False)
    grid.round(4).to_csv(os.path.join(OUT, "scenario_grid_daily.csv"), index=False)

    # ---------------- plots
    plt = r2.v2._plt()
    show = [k for k in strat if k != "完美预知"]
    fig, ax = plt.subplots(figsize=(10.5, 5.6))
    y = np.arange(len(show))[::-1]
    base = cap(D, perf, hold)
    cs = comp.set_index("strategy")
    for yy, k in zip(y, show):
        rr = cs.loc[k]
        col = "#999999" if "神谕" in k else ("#257de0" if k.startswith("D_weather") else
                                              ("#c0c0c0" if "旧" in k else "#f47230"))
        ax.barh(yy, rr.capture_2026_holdout, color=col, height=0.6)
        if not k.startswith("D_weather") and rr.boot90_hi_2026 - rr.boot90_lo_2026 > 1e-9:
            ax.errorbar(rr.capture_2026_holdout, yy,
                        xerr=[[rr.capture_2026_holdout - (base + rr.boot90_lo_2026)],
                              [(base + rr.boot90_hi_2026) - rr.capture_2026_holdout]],
                        color="#191919", capsize=3, lw=1.2)
        ax.text(rr.capture_2026_holdout + 0.004, yy + 0.22, f"{rr.capture_2026_holdout:.1%}", fontsize=8)
    ax.axvline(base, color="#257de0", ls="--", lw=1)
    ax.set_yticks(y); ax.set_yticklabels(show, fontsize=8)
    ax.set_xlabel("2026 留出期捕获率（黑线 = 相对 D_weather 差值的 90% 自助法区间）")
    ax.set_title("v6：天气预报之上的随机 MPC（参数全在 2025 选定后冻结）")
    ax.set_xlim(0.35, 0.78)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "holdout_capture.png"), dpi=140); plt.close(fig)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.6))
    tv = [parse(s)["t"] for s in ta_.setting]
    ax1.plot(tv, ta_.capture_2025_in_sample, "o-", color="#257de0", lw=2, label="切换到 S_weather：2025")
    ax1.plot(tv, ta_.capture_2026_holdout, "s-", color="#f47230", lw=2, label="切换到 S_weather：2026")
    for lab, m, ls in [("2025", des, ":"), ("2026", hold, "--")]:
        ax1.axhline(cap(D, perf, m), color="#7f7f7f", ls=ls, lw=1, label=f"D_weather {lab}")
    ax1.set_xlabel("门槛 t（p_weather ≥ t 用随机 MPC）"); ax1.set_ylabel("捕获率")
    ax1.set_title("门槛敏感性"); ax1.legend(fontsize=8, frameon=False)
    bins = [0, .05, .1, .2, .3, 1]
    pb = pd.cut(p, bins)
    lab_b = [str(c) for c in pb.categories]
    xx = np.arange(len(lab_b))
    for off, (nm, x, col) in zip([-0.2, 0.2], [("D_weather", D, "#257de0"), ("S_weather(0,1)", S0, "#f47230")]):
        vals = [cap(x, perf, np.asarray(pb == c) & hold) if (np.asarray(pb == c) & hold).any() else np.nan
                for c in pb.categories]
        ax2.bar(xx + off, vals, width=0.4, color=col, label=nm)
    ns = [int((np.asarray(pb == c) & hold).sum()) for c in pb.categories]
    ax2.set_xticks(xx); ax2.set_xticklabels([f"{l}\nn={n}" for l, n in zip(lab_b, ns)], fontsize=8)
    ax2.set_xlabel("p_weather 档（2026 留出期）"); ax2.set_ylabel("捕获率")
    ax2.set_title("按预测尖峰概率分档的捕获率（2026）"); ax2.legend(fontsize=8, frameon=False)
    for a in (ax1, ax2):
        a.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "threshold_and_pbins.png"), dpi=140); plt.close(fig)
    print(f"total runtime {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
