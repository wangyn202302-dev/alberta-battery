"""Re-run the stochastic strategies with v2 scenarios (calibrated calm/spike mixture).

Run from project root (after src/scenarios_v2.py):   .venv/bin/python src/run_v2.py

Strategies, all on 2025-03-01 .. 2026-12-08, start/end at SOC_START, executed hour by
hour on actual prices with the shared physics of stochastic.execute_hour (+ _finish
sanity checks: SOC bounds, power limits, energy balance, terminal SOC, cash):
  两阶段日前-v2      whole-day schedule shared by all 50 v2 scenarios (stochastic.day_ahead).
  随机MPC-v2         at hour h only hour h is shared, later hours are per-scenario recourse
                     (stochastic.solve_scenario_lp with n_shared=1). Conditioning on the
                     prices seen so far today:
                       weights: tempered likelihood  w ~ prior * exp(TAU * loglik)
                                (loglik as in stochastic.condition), then mixed with
                                WEIGHT_FLOOR of the prior  -> never collapses;
                       shift  : every scenario gets the same log-space intraday correction
                                as mpc_corr: log(1+s_k) += beta_j * e_s, where e_s is the
                                scenario's own log miss at the last finished hour and beta
                                is rolling_mpc.fit_beta on earlier days' point-forecast errors.
  随机MPC-v2(旧条件化) ablation: v2 scenarios with the v1 conditioning (stochastic.stochastic_mpc).
  随机MPC-v1(新条件化) ablation: v1 scenarios with the new conditioning.
  随机MPC-v2(只平静情景) ablation: v2 generator with p_day forced to 0.
  MPC修正+尖峰储备   hybrid: deterministic mpc_corr (rolling_mpc), but the planner must keep
                     SOC >= R from hour a-1 to hour m-1, R = ENERGY * min(1, 2 p_day), where
                     p_day = predicted spike-day probability, a = first hour whose
                     P(hour > 500 | spike day) is >= half its maximum, m = its argmax.
                     Released after hour m (or once h >= m).
  MPC修正(重算)      mpc_corr recomputed here (must equal results/rolling).
TAU, WEIGHT_FLOOR, R rule were fixed before looking at test profits (not tuned).
"""
from __future__ import annotations

import os
import sys
import time
from multiprocessing import Pool

import numpy as np
import pandas as pd
from scipy.optimize import linprog
import scipy.sparse as sp

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                                            # noqa: E402
import stochastic as st                                         # noqa: E402
import rolling_mpc as rm                                        # noqa: E402
import scenarios_v2 as v2                                       # noqa: E402
from forecast import load_scenarios as load_v1, _matrices       # noqa: E402

OUT = "results/v2"
TAU = 0.3
WEIGHT_FLOOR = 0.3
N_WORKERS = 6

STRATS = ["两阶段日前-v2", "随机MPC-v2", "随机MPC-v2(旧条件化)", "随机MPC-v1(新条件化)", "随机MPC-v2(只平静情景)",
          "MPC修正+尖峰储备", "MPC修正(重算)", "确定性-点预测(重算)", "完美预知"]

_G: dict = {}


def _data():
    if _G:
        return _G
    days, A, F = rm.load_data()                      # point.csv, blend, 648 days
    E = rm.log_err(A, F)
    _G.update(days=days, A=A, F=F, E=E, SC1=load_v1(), SC2=v2.load_scenarios(),
              pr=v2.load_spike_probs(),
              SC0=v2.load_scenarios(os.path.join(OUT, "scenarios_v2_calmonly.npz")))
    return _G


# ------------------------------------------------------------ conditioning v2
def condition_v2(scen, actual, h, prior, beta, e_prev):
    if h == 0:
        adj = scen.copy()
        adj[:, :] = np.clip(np.expm1(np.log1p(scen) + beta[1:25][None, :] * e_prev), 0, 1000)
        return prior.copy(), adj
    err = np.log1p(scen[:, :h]) - np.log1p(actual[:h])[None, :]
    decay = 0.5 ** ((h - 1 - np.arange(h)) / st.LIK_HALFLIFE)
    ll = -0.5 * (err ** 2 * decay).sum(1) / st.LIK_SIGMA ** 2
    w = prior * np.exp(TAU * (ll - ll.max()))
    w /= w.sum()
    w = (1 - WEIGHT_FLOOR) * w + WEIGHT_FLOOR * prior
    e_s = np.log1p(actual[h - 1]) - np.log1p(scen[:, h - 1])          # per-scenario miss
    j = np.arange(1, 25 - h)
    adj = scen.copy()
    adj[:, h:] = np.clip(np.expm1(np.log1p(scen[:, h:]) + beta[j][None, :] * e_s[:, None]), 0, 1000)
    return w, adj


def stoch_mpc_v2(scen, actual, beta, e_prev, record=False):
    S = scen.shape[0]
    prior = np.full(S, 1.0 / S)
    soc = cfg.SOC_START
    socs, chs, dss, cash, ess = [soc], [], [], 0.0, []
    for h in range(24):
        w, adj = condition_v2(scen, actual, h, prior, beta, e_prev)
        ess.append(1.0 / (w ** 2).sum())
        r = st.solve_scenario_lp(adj[:, h:], w, soc, cfg.SOC_START, 1)
        soc, ch, ds, cs = st.execute_hour(soc, r["charge"][0, 0], r["discharge"][0, 0], actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
    out = st._finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)
    out["ess"] = float(np.mean(ess))
    return out


# ------------------------------------------------------------ hybrid reserve LP
def lp_plan_reserve(prices, soc0, soc_lb):
    """Deterministic battery LP over the remaining hours with a per-hour SOC lower
    bound (same model as battery_lp.solve_day, terminal SOC = SOC_START)."""
    p = np.asarray(prices, float)
    T = p.size
    P_ = rm.PARAMS
    cost = np.concatenate([p, -(p - P_["DEGRADATION_PER_MWH"]), np.zeros(T)])
    I = sp.identity(T, format="csr")
    A = sp.hstack([-P_["ETA_CHARGE"] * I, (1 / P_["ETA_DISCHARGE"]) * I, I - sp.eye(T, k=-1)], format="csr")
    b = np.zeros(T); b[0] = soc0
    lb = np.minimum(np.maximum(soc_lb, P_["SOC_MIN"]), P_["SOC_MAX"])
    bounds = [(0, P_["POWER_MW"])] * (2 * T) + [(lb[t], P_["SOC_MAX"]) for t in range(T)]
    bounds[-1] = (cfg.SOC_START, cfg.SOC_START)
    res = linprog(cost, A_eq=A, b_eq=b, bounds=bounds, method="highs")
    if res.status != 0:                      # reserve not reachable -> plain plan
        return rm.lp_plan(p, soc0)
    return np.clip(res.x[:T], 0, None), np.clip(res.x[T:2 * T], 0, None)


def reserve_rule(day, p_day):
    prof = v2.hour_profile(pd.Timestamp(day))
    m = int(prof.argmax())
    a = int(np.argmax(prof >= 0.5 * prof.max()))
    R = cfg.ENERGY_MWH * min(1.0, 2.0 * p_day)
    return R, a, m


# ------------------------------------------------------------ per-day worker
def run_days(idx):
    g = _data()
    days, A, F, E = g["days"], g["A"], g["F"], g["E"]
    rows = []
    for i in idx:
        d, a, f = days[i], A[i], F[i]
        beta = rm.fit_beta(E[:i].ravel()) if i >= rm.MIN_HIST_DAYS else np.zeros(25)
        e_prev = E[i - 1, 23] if i > 0 else 0.0
        s1, s2 = g["SC1"][d].astype(float), g["SC2"][d].astype(float)
        p_day = float(g["pr"].loc[pd.Timestamp(d), "p"])
        res = {}
        c, dd, _ = st.day_ahead(s2)
        res["两阶段日前-v2"] = st.execute_schedule(a, c, dd)
        res["随机MPC-v2"] = stoch_mpc_v2(s2, a, beta, e_prev)
        res["随机MPC-v2(旧条件化)"] = st.stochastic_mpc(s2, a)
        res["随机MPC-v1(新条件化)"] = stoch_mpc_v2(s1, a, beta, e_prev)
        res["随机MPC-v2(只平静情景)"] = stoch_mpc_v2(g["SC0"][d].astype(float), a, beta, e_prev)
        c, dd, _ = st.day_ahead(f[None, :])
        res["确定性-点预测(重算)"] = st.execute_schedule(a, c, dd)
        pf = st.solve_scenario_lp(a[None, :], [1.0], cfg.SOC_START, cfg.SOC_START, 24)
        res["完美预知"] = st.execute_schedule(a, pf["charge"][0], pf["discharge"][0])

        def e_last(h):
            return e_prev if h == 0 else E[i, h - 1]
        lg = rm.run_day(a, lambda h, s: rm.lp_plan(rm.corrected(f[h:], e_last(h), beta), s), True)
        res["MPC修正(重算)"] = dict(profit=lg["cash"].sum(), discharged=lg["d"].sum())
        R, ha, hm = reserve_rule(d, p_day)

        def plan_res(h, s):
            fr = rm.corrected(f[h:], e_last(h), beta)
            lb = np.zeros(24 - h)
            for t in range(max(h, ha - 1), hm):          # end-of-hour t, t in [a-1, m-1]
                lb[t - h] = R
            if lb.max() <= 0:
                return rm.lp_plan(fr, s)
            return lp_plan_reserve(fr, s, lb)
        lg = rm.run_day(a, plan_res, True)
        res["MPC修正+尖峰储备"] = dict(profit=lg["cash"].sum(), discharged=lg["d"].sum())
        for k, v in res.items():
            rows.append((d, k, round(float(v["profit"]), 4), round(float(v["discharged"]), 4),
                         v.get("ess", np.nan)))
    return rows


# ------------------------------------------------------------ reporting
def build_tables(daily, days, A):
    ref = []
    r = pd.read_csv("results/rolling/daily_profit.csv")
    ref.append(r[r.strategy.isin(["mpc_corr", "day_ahead"])].replace(
        {"strategy": {"mpc_corr": "MPC+日内修正(旧最佳)", "day_ahead": "日前LP-点预测(旧)"}}))
    s = pd.read_csv("results/stochastic/daily_profit.csv")
    ref.append(s[s.strategy.isin(["随机MPC", "两阶段日前"])].replace(
        {"strategy": {"随机MPC": "随机MPC-v1(旧)", "两阶段日前": "两阶段日前-v1(旧)"}}))
    b = pd.read_csv("results/baselines/daily_profit.csv")
    ref.append(b[b.rule == "固定时钟"].rename(columns={"rule": "strategy"}))
    ref = pd.concat(ref)[["date", "strategy", "profit"]]
    ref = ref[ref.date.isin(days)]
    allp = pd.concat([daily[["date", "strategy", "profit", "discharged_mwh"]], ref])
    allp["period"] = np.where(allp.date < "2026-01-01", "2025(3/1起)", "2026 YTD(至12/8)")
    spike = pd.Series(A.max(1) > 500, index=days)
    allp["daytype"] = np.where(allp.date.map(spike), "尖峰日", "平静日")
    tab = allp.pivot_table(index="strategy", columns="period", values="profit", aggfunc="sum")
    tab["合计"] = tab.sum(1)
    t2 = allp.pivot_table(index="strategy", columns="daytype", values="profit", aggfunc="sum")
    tab = tab.join(t2)
    for col in ["2025(3/1起)", "2026 YTD(至12/8)", "合计", "尖峰日", "平静日"]:
        tab[f"捕获率_{col}"] = tab[col] / tab.loc["完美预知", col]
    w = allp.pivot_table(index="date", columns="strategy", values="profit")
    tab["亏钱天数"] = (w < 0).sum()
    tab["日均放电MWh"] = allp.groupby("strategy").discharged_mwh.mean()
    tab = tab.sort_values("捕获率_合计", ascending=False)
    return tab, allp, w


def plot_monthly(allp, path):
    plt = v2._plt()
    m = allp.assign(month=allp.date.str[:7]).pivot_table(index="month", columns="strategy",
                                                         values="profit", aggfunc="sum")
    cap = m.div(m["完美预知"], axis=0)
    show = {"MPC+日内修正(旧最佳)": "#257de0", "随机MPC-v2": "#f47230", "MPC修正+尖峰储备": "#8e44ad",
            "两阶段日前-v2": "#00b894", "随机MPC-v1(旧)": "#c0c0c0", "固定时钟": "#7f7f7f"}
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(12, 8), sharex=True)
    ax1.plot(m.index, m["完美预知"] / 1000, "--", color="#999", label="完美预知")
    for k, c in show.items():
        ax1.plot(m.index, m[k] / 1000, color=c, marker="o", ms=3, lw=1.6, label=k)
        ax2.plot(m.index, cap[k], color=c, marker="o", ms=3, lw=1.6, label=k)
    ax1.set_ylabel("月利润（千加元）"); ax1.legend(ncol=4, fontsize=8, frameon=False)
    ax1.set_title("v2 情景重跑：每月利润和捕获率（2026-12 只有 8 天）")
    ax2.set_ylabel("捕获率（策略 / 完美预知）"); ax2.axhline(0, color="#ccc", lw=.8)
    ax2.set_xticks(range(len(m.index))); ax2.set_xticklabels(m.index, rotation=60, fontsize=8)
    for ax in (ax1, ax2):
        ax.spines[["top", "right"]].set_visible(False); ax.grid(alpha=.2)
    fig.tight_layout(); fig.savefig(path, dpi=130); plt.close(fig)


def main():
    t0 = time.time()
    os.makedirs(OUT, exist_ok=True)
    g = _data()
    days, A = g["days"], g["A"]
    assert all(d in g["SC2"] for d in days) and len(days) == 648, len(days)
    rm.sanity_perfect_mpc(days, A)
    chunks = [list(range(k, len(days), N_WORKERS * 4)) for k in range(N_WORKERS * 4)]
    with Pool(N_WORKERS) as pool:
        parts = pool.map(run_days, chunks)
    daily = pd.DataFrame([r for p in parts for r in p],
                         columns=["date", "strategy", "profit", "discharged_mwh", "mean_ess"])
    daily = daily.sort_values(["date", "strategy"]).reset_index(drop=True)
    print(f"simulated in {time.time() - t0:.0f}s")

    # sanity: recomputed strategies equal the earlier result files; perfect == results/lp
    w = daily.pivot(index="date", columns="strategy", values="profit")
    lp = pd.read_csv("results/lp/daily_profit.csv").set_index("date")["profit"]
    roll = pd.read_csv("results/rolling/daily_profit.csv")
    roll = roll[roll.strategy == "mpc_corr"].set_index("date")["profit"]
    stc = pd.read_csv("results/stochastic/daily_profit.csv")
    stc = stc[stc.strategy == "确定性-点预测"].set_index("date")["profit"]
    common = w.index.intersection(lp.index)
    print("check perfect vs results/lp max|diff|", (w.loc[common, "完美预知"] - lp[common]).abs().max().round(4),
          "| mpc_corr vs results/rolling", (w["MPC修正(重算)"] - roll[w.index]).abs().max().round(4),
          "| point DA vs results/stochastic", (w["确定性-点预测(重算)"] - stc[w.index]).abs().max().round(4))
    print("total perfect", round(w["完美预知"].sum()))
    daily.to_csv(os.path.join(OUT, "daily_profit.csv"), index=False)

    tab, allp, wide = build_tables(daily, days, A)
    tab.round(4).to_csv(os.path.join(OUT, "comparison.csv"))
    pd.set_option("display.width", 250)
    print(tab[[c for c in tab.columns if c.startswith("捕获率")] + ["亏钱天数", "日均放电MWh"]].round(3).to_string())
    print(tab[["2025(3/1起)", "2026 YTD(至12/8)", "合计"]].round(0).to_string())
    print("mean ESS per hour:", daily.groupby("strategy").mean_ess.mean().dropna().round(1).to_dict())

    # win/loss of 随机MPC-v2 vs mpc_corr, by predicted p bucket
    pr = g["pr"]
    wide.index = pd.to_datetime(wide.index)
    wide["p"] = pr.loc[wide.index, "p"]
    wide["spike"] = A.max(1) > 500
    wide["pbin"] = pd.cut(wide.p, [0, .1, .2, .3, 1])
    gb = wide.groupby("pbin", observed=True)
    pb = pd.DataFrame({"days": gb.size(), "spike_days": gb.spike.sum(),
                       "perfect": gb["完美预知"].sum()})
    for k in ["MPC+日内修正(旧最佳)", "随机MPC-v2", "MPC修正+尖峰储备", "两阶段日前-v2"]:
        pb[k] = gb[k].sum() / pb.perfect
    pb.round(3).to_csv(os.path.join(OUT, "capture_by_spike_prob.csv"))
    print(pb.round(3).to_string())
    print("随机MPC-v2 beats MPC+日内修正 on", round(((wide["随机MPC-v2"] > wide["MPC+日内修正(旧最佳)"] + 1)).mean(), 3),
          "of days; mean diff", round((wide["随机MPC-v2"] - wide["MPC+日内修正(旧最佳)"]).mean(), 1))
    plot_monthly(allp, os.path.join(OUT, "monthly_capture.png"))
    print(f"total runtime {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
