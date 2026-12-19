"""v3: combine deterministic MPC (strong on calm days) and stochastic MPC-v2 (strong on
spike days) under a strict design / hold-out protocol.

Run from project root:   .venv/bin/python src/run_v3.py

Protocol
  design (in-sample) : 2025-03-01 .. 2025-12-31  -> every threshold / parameter is chosen here
  hold-out           : 2026-01-01 .. 2026-12-08  -> frozen choices, reported once
  p = predicted spike-day probability (results/v2/spike_prob.csv, D-1 information only).

Simulated day-level strategies (all executed hour by hour on actual prices with the
shared physics: rolling_mpc.step via run_day / stochastic.execute_hour + _finish checks):
  D            deterministic MPC + intraday correction (rolling_mpc, = results/rolling mpc_corr)
  S(H,g)       stochastic MPC-v2 (run_v2.condition_v2 + stochastic.solve_scenario_lp), with
                 H = extra planning cost per MWh discharged (hysteresis; execution pays only the
                     real 2 CAD/MWh wear), H in HURDLES
                 g = scenario-spread factor: log1p(s') = log1p(f) + g (log1p(s) - log1p(f)),
                     f = point forecast, g in SHRINKS (g = 1: original scenarios)
               S(0,1) must reproduce results/v2 随机MPC-v2 exactly.
  Blend(b)     each hour, executed net action = w * (S first-hour action) + (1-w) * (D first-hour
               action), w = min(1, p / b), b in BLEND_B; both planners re-solve from the blended SOC.

Day-level selection rules (free once the daily profits exist; chosen on 2025 only):
  a  Switch(t)       : S(0,1) if p >= t else D;   t in THRESH
  b1 S-calmfix       : one S(H,g) for every day (best (H,g) on 2025)
  b2 S-adaptive      : S(0,1) if p >= t else S(H,g)  (t, H, g chosen jointly on 2025)
  c  Blend           : best b on 2025
  Oracle switch      : max(D, S(0,1)) per day with hindsight - NOT achievable, upper bound only.
Bootstrap: 2026 days resampled with replacement (2000x); statistic = difference in capture
ratio vs D = sum(profit_X - profit_D) / sum(perfect) on the resample; 90% percentile interval.
"""
from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                                            # noqa: E402
import stochastic as st                                         # noqa: E402
import rolling_mpc as rm                                        # noqa: E402
import run_v2 as r2                                             # noqa: E402

OUT = "results/v3"
HURDLES = [0.0, 5.0, 10.0, 20.0]
SHRINKS = [1.0, 0.5, 0.25]
BLEND_B = [0.1, 0.2, 0.4]
THRESH = [0.05, 0.075, 0.10, 0.125, 0.15, 0.20, 0.25, 0.30]
HOLD = "2026-01-01"
N_BOOT = 2000
N_WORKERS = 6
SEED = 0


@contextmanager
def planning_wear(extra):
    """Raise the wear cost seen by the scenario LP only (planning hurdle)."""
    old = st.WEAR
    st.WEAR = old + extra
    try:
        yield
    finally:
        st.WEAR = old


def shrink(scen, f, g):
    if g == 1.0:
        return scen
    lf = np.log1p(np.clip(f, 0, None))[None, :]
    return np.clip(np.expm1(lf + g * (np.log1p(scen) - lf)), 0, 1000)


def s_first(adj_rest, w, soc, H):
    with planning_wear(H):
        r = st.solve_scenario_lp(adj_rest, w, soc, cfg.SOC_START, 1)
    return r["charge"][0, 0], r["discharge"][0, 0]


def stoch_mpc(scen, actual, beta, e_prev, H):
    """= run_v2.stoch_mpc_v2 plus a planning hurdle H."""
    S = scen.shape[0]
    prior = np.full(S, 1.0 / S)
    soc = cfg.SOC_START
    socs, chs, dss, cash = [soc], [], [], 0.0
    for h in range(24):
        w, adj = r2.condition_v2(scen, actual, h, prior, beta, e_prev)
        c, d = s_first(adj[:, h:], w, soc, H)
        soc, ch, ds, cs = st.execute_hour(soc, c, d, actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
    return st._finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)


def blend_day(scen, actual, f, E_today, beta, e_prev, wgt):
    S = scen.shape[0]
    prior = np.full(S, 1.0 / S)
    soc = cfg.SOC_START
    socs, chs, dss, cash = [soc], [], [], 0.0
    for h in range(24):
        w, adj = r2.condition_v2(scen, actual, h, prior, beta, e_prev)
        cs_, ds_ = s_first(adj[:, h:], w, soc, 0.0)
        e_last = e_prev if h == 0 else E_today[h - 1]
        pc, pd_ = rm.lp_plan(rm.corrected(f[h:], e_last, beta), soc)
        net = wgt * (ds_ - cs_) + (1 - wgt) * (pd_[0] - pc[0])
        soc, ch, ds, cs = st.execute_hour(soc, max(-net, 0.0), max(net, 0.0), actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
    return st._finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)


def s_name(H, g):
    return f"S(H={H:g},g={g:g})"


def run_days(idx):
    g = r2._data()
    days, A, F, E = g["days"], g["A"], g["F"], g["E"]
    rows = []
    for i in idx:
        d, a, f = days[i], A[i], F[i]
        beta = rm.fit_beta(E[:i].ravel()) if i >= rm.MIN_HIST_DAYS else np.zeros(25)
        e_prev = E[i - 1, 23] if i > 0 else 0.0
        sc = g["SC2"][d].astype(float)
        p = float(g["pr"].loc[pd.Timestamp(d), "p"])
        res = {}

        def e_last(h):
            return e_prev if h == 0 else E[i, h - 1]
        lg = rm.run_day(a, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
        res["D"] = dict(profit=lg["cash"].sum(), discharged=lg["d"].sum())
        for gg in SHRINKS:
            scg = shrink(sc, f, gg)
            for H in HURDLES:
                res[s_name(H, gg)] = stoch_mpc(scg, a, beta, e_prev, H)
        for b in BLEND_B:
            res[f"Blend(b={b:g})"] = blend_day(sc, a, f, E[i], beta, e_prev, min(1.0, p / b))
        pf = st.solve_scenario_lp(a[None, :], [1.0], cfg.SOC_START, cfg.SOC_START, 24)
        res["perfect"] = st.execute_schedule(a, pf["charge"][0], pf["discharge"][0])
        for k, v in res.items():
            rows.append((d, k, round(float(v["profit"]), 4), round(float(v["discharged"]), 4)))
    return rows


# ------------------------------------------------------------ evaluation helpers
def cap(prof, perf, mask):
    return prof[mask].sum() / perf[mask].sum()


def boot_diff(x, base, perf, mask, rng):
    xd, pf = (x - base)[mask], perf[mask]
    n = len(xd)
    idx = rng.integers(0, n, size=(N_BOOT, n))
    st_ = xd[idx].sum(1) / pf[idx].sum(1)
    return np.quantile(st_, [0.05, 0.95]), float((st_ > 0).mean())


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    g = r2._data()
    days, A = g["days"], g["A"]
    assert len(days) == 648
    rm.sanity_perfect_mpc(days, A)
    chunks = [list(range(k, len(days), N_WORKERS * 4)) for k in range(N_WORKERS * 4)]
    with Pool(N_WORKERS) as pool:
        parts = pool.map(run_days, chunks)
    daily = pd.DataFrame([r for p in parts for r in p],
                         columns=["date", "strategy", "profit", "discharged_mwh"])
    print(f"simulated in {time.time() - t0:.0f}s")

    W = daily.pivot(index="date", columns="strategy", values="profit").loc[days]
    MW = daily.pivot(index="date", columns="strategy", values="discharged_mwh").loc[days]

    # ---- reproduction checks against earlier result files
    v2d = pd.read_csv("results/v2/daily_profit.csv").pivot(index="date", columns="strategy", values="profit")
    roll = pd.read_csv("results/rolling/daily_profit.csv")
    roll = roll[roll.strategy == "mpc_corr"].set_index("date")["profit"]
    chk = {"D vs results/rolling mpc_corr": (W["D"] - roll[W.index]).abs().max(),
           "S(0,1) vs results/v2 随机MPC-v2": (W[s_name(0, 1)] - v2d.loc[W.index, "随机MPC-v2"]).abs().max(),
           "perfect vs results/v2 完美预知": (W["perfect"] - v2d.loc[W.index, "完美预知"]).abs().max()}
    print("reproduction max|diff| per day:", {k: round(v, 4) for k, v in chk.items()})
    assert all(v < 0.05 for v in chk.values()), chk
    print("total perfect", round(W["perfect"].sum()))

    pr = g["pr"]
    p = pr.loc[pd.DatetimeIndex(days), "p"].to_numpy()
    perf = W["perfect"].to_numpy()
    dates = np.array(days)
    des = dates < HOLD
    hold = ~des
    spike = A.max(1) > 500
    D = W["D"].to_numpy()
    S0 = W[s_name(0, 1)].to_numpy()
    Sn = {(H, gg): W[s_name(H, gg)].to_numpy() for H in HURDLES for gg in SHRINKS}

    # ---- tuning on 2025 only
    tune = []
    for t in THRESH + [np.inf]:          # t = inf: never switch (= D) is a legal choice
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
    tune = pd.DataFrame(tune, columns=["family", "setting", "capture_2025_in_sample", "capture_2026_holdout"])
    tune.round(4).to_csv(os.path.join(OUT, "tuning_grid.csv"), index=False)
    best = tune.loc[tune.groupby("family").capture_2025_in_sample.idxmax()].set_index("family")
    print(best.round(4).to_string())

    def parse(s):
        return {k: float(v) for k, v in (kv.split("=") for kv in s.split(","))}
    pa, pb1, pb2, pc = (parse(best.loc[f, "setting"]) for f in
                        ["a 切换", "b1 随机MPC统一修正", "b2 随机MPC按p自适应", "c 软混合"])
    ta_ = tune[(tune.family == "a 切换") & ~tune.setting.str.contains("inf")]
    tfin = parse(ta_.loc[ta_.capture_2025_in_sample.idxmax(), "setting"])["t"]
    strat = {
        "MPC+日内修正 (D, 基准)": (D, MW["D"]),
        "随机MPC-v2 (S)": (S0, MW[s_name(0, 1)]),
        (f"a 切换 t={pa['t']:g} (2025选)" if np.isfinite(pa["t"]) else "a 切换 2025选=从不切换(=D)"): (np.where(p >= pa["t"], S0, D),
                                         np.where(p >= pa["t"], MW[s_name(0, 1)], MW["D"])),
        f"a 切换 t=0.10 (固定)": (np.where(p >= 0.10, S0, D), np.where(p >= 0.10, MW[s_name(0, 1)], MW["D"])),
        f"a 切换 t=0.20 (固定)": (np.where(p >= 0.20, S0, D), np.where(p >= 0.20, MW[s_name(0, 1)], MW["D"])),
        f"a 切换 t=0.30 (固定)": (np.where(p >= 0.30, S0, D), np.where(p >= 0.30, MW[s_name(0, 1)], MW["D"])),
        f"a 切换 t={tfin:g} (2025最佳有限门槛)": (np.where(p >= tfin, S0, D),
                                             np.where(p >= tfin, MW[s_name(0, 1)], MW["D"])),
        f"b1 {s_name(pb1['H'], pb1['g'])} (2025选)": (Sn[(pb1["H"], pb1["g"])], MW[s_name(pb1["H"], pb1["g"])]),
        f"b2 p>={pb2['t']:g}用S否则{s_name(pb2['H'], pb2['g'])} (2025选)":
            (np.where(p >= pb2["t"], S0, Sn[(pb2["H"], pb2["g"])]),
             np.where(p >= pb2["t"], MW[s_name(0, 1)], MW[s_name(pb2["H"], pb2["g"])])),
        f"c 软混合 b={pc['b']:g} (2025选)": (W[f"Blend(b={pc['b']:g})"].to_numpy(), MW[f"Blend(b={pc['b']:g})"]),
        "神谕切换 (事后选,不可实现)": (np.maximum(D, S0), np.where(S0 > D, MW[s_name(0, 1)], MW["D"])),
        "完美预知": (perf, MW["perfect"]),
    }
    rng = np.random.default_rng(SEED)
    rows = []
    for name, (x, mwh) in strat.items():
        mwh = np.asarray(mwh)
        r = {"strategy": name}
        for lab, m in [("2025_in_sample", des), ("2026_holdout", hold), ("合计", np.ones_like(des))]:
            r[f"profit_{lab}"] = round(x[m].sum())
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        for lab, m in [("2026_holdout_尖峰日", hold & spike), ("2026_holdout_平静日", hold & ~spike),
                       ("2025_尖峰日", des & spike), ("2025_平静日", des & ~spike),
                       ("合计_尖峰日", spike), ("合计_平静日", ~spike)]:
            r[f"capture_{lab}"] = round(cap(x, perf, m), 4)
        r["diff_vs_D_2026"] = round(cap(x, perf, hold) - cap(D, perf, hold), 4)
        (lo, hi), pgt = boot_diff(x, D, perf, hold, rng)
        r["boot90_lo_2026"], r["boot90_hi_2026"], r["boot_share_gt0_2026"] = round(lo, 4), round(hi, 4), round(pgt, 3)
        r["loss_days_2026"] = int((x[hold] < 0).sum())
        r["mwh_per_day_2026"] = round(mwh[hold].mean(), 1)
        if name == "完美预知":
            for k in ["diff_vs_D_2026", "boot90_lo_2026", "boot90_hi_2026", "boot_share_gt0_2026"]:
                r[k] = np.nan
        rows.append(r)
    comp = pd.DataFrame(rows)
    comp.to_csv(os.path.join(OUT, "comparison.csv"), index=False)
    pd.set_option("display.width", 250)
    print(comp[["strategy", "capture_2025_in_sample", "capture_2026_holdout", "capture_合计",
                "capture_2026_holdout_尖峰日", "capture_2026_holdout_平静日", "diff_vs_D_2026",
                "boot90_lo_2026", "boot90_hi_2026", "boot_share_gt0_2026", "loss_days_2026",
                "mwh_per_day_2026"]].to_string())
    print("days: design", des.sum(), "hold-out", hold.sum(), "spike hold-out", (hold & spike).sum())

    out = daily.copy()
    out["p_spike"] = out.date.map(dict(zip(days, p)))
    out["period"] = np.where(out.date < HOLD, "2025_design", "2026_holdout")
    out.sort_values(["date", "strategy"]).to_csv(os.path.join(OUT, "daily_profit.csv"), index=False)

    # ---- charts
    plt = r2.v2._plt()
    show = [k for k in strat if k not in ("完美预知",)]
    fig, ax = plt.subplots(figsize=(10, 5.2))
    y = np.arange(len(show))[::-1]
    base = cap(D, perf, hold)
    for yy, k in zip(y, show):
        rr = comp.set_index("strategy").loc[k]
        col = "#999999" if "神谕" in k else ("#257de0" if k.startswith("MPC+") else "#f47230")
        ax.barh(yy, rr.capture_2026_holdout, color=col, height=0.6)
        if not k.startswith("MPC+") and rr.boot90_hi_2026 - rr.boot90_lo_2026 > 1e-9:
            ax.errorbar(base + (rr.capture_2026_holdout - base), yy,
                        xerr=[[rr.capture_2026_holdout - (base + rr.boot90_lo_2026)],
                              [(base + rr.boot90_hi_2026) - rr.capture_2026_holdout]],
                        color="#191919", capsize=3, lw=1.2)
        ax.text(rr.capture_2026_holdout + 0.005, yy + 0.22, f"{rr.capture_2026_holdout:.1%}", fontsize=8)
    ax.axvline(base, color="#257de0", ls="--", lw=1)
    ax.set_yticks(y); ax.set_yticklabels(show, fontsize=8)
    ax.set_xlabel("2026 留出期捕获率（黑线 = 相对基准差值的 90% 自助法区间，画在该策略上）")
    ax.set_title("2026 留出期（参数全在 2025 选定后冻结）：各策略捕获率")
    ax.set_xlim(0.3, 0.72)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "holdout_capture.png"), dpi=140); plt.close(fig)

    ta = tune[(tune.family == "a 切换") & ~tune.setting.str.contains("inf")]
    fig, ax = plt.subplots(figsize=(8.5, 4.6))
    tv = [parse(s)["t"] for s in ta.setting]
    ax.plot(tv, ta.capture_2025_in_sample, "o-", color="#257de0", lw=2, label="切换：2025 设计期（选参用）")
    ax.plot(tv, ta.capture_2026_holdout, "s-", color="#f47230", lw=2, label="切换：2026 留出期")
    for lab, m, ls in [("2025", des, ":"), ("2026", hold, "--")]:
        ax.axhline(cap(D, perf, m), color="#7f7f7f", ls=ls, lw=1, label=f"D（MPC+修正）{lab}")
    ax.set_xlabel("切换门槛 t（预测尖峰概率 p ≥ t 用随机 MPC）"); ax.set_ylabel("捕获率")
    ax.set_title("门槛敏感性：切换策略")
    ax.legend(fontsize=8, frameon=False); ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, "threshold_sensitivity.png"), dpi=140); plt.close(fig)
    print(f"total runtime {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
