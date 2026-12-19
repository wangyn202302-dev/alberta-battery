"""Scenario-based stochastic programming for the Alberta battery (no look-ahead).

Run from project root:   .venv/bin/python src/stochastic.py

Scenario LP (one call = one optimisation over the remaining hours of a day)
--------------------------------------------------------------------------
Variables for every scenario s = 1..S and hour t = 1..T:
    c[s,t] charge MW, d[s,t] discharge MW (0..POWER_MW), e[s,t] SOC MWh at end of t
Dynamics : e[s,t] = e[s,t-1] + ETA_CHARGE c[s,t] - d[s,t] / ETA_DISCHARGE,  e[s,0] = soc0
Terminal : e[s,T] = soc_end in EVERY scenario (fixed through the column bounds)
Non-anticipativity (NA): for the first `n_shared` hours
    c[s,t] = c[1,t],  d[s,t] = d[1,t]      (s = 2..S)
    -> those decisions are taken before we know which scenario is true, so they
       must be the same in all scenarios.
Objective: max  sum_s p_s * profit_s  [+ lam * CVaR_alpha(profit)]
    profit_s = sum_t price[s,t] (d - c) - DEGRADATION_PER_MWH * sum_t d
    CVaR_alpha (mean of the worst alpha share) via Rockafellar-Uryasev:
        CVaR = max_eta  eta - (1/alpha) sum_s p_s z_s,  z_s >= eta - profit_s, z_s >= 0

Strategies evaluated on each day 2025-03-01 .. 2026-12-08 (start and end at SOC_START):
    两阶段日前     : n_shared = 24, the whole day schedule is one fixed plan.
    确定性-点预测  : same LP with one scenario = point forecast (deterministic plan).
    确定性-情景均值: one scenario = mean of the 50 scenarios (classic "EV problem").
    随机MPC-仅重加权: same, but scenarios are only reweighted, not shifted (ablation).
    随机MPC        : at hour h, n_shared = 1 (only hour h), hours h+1..23 are recourse per
                     scenario; scenarios are reweighted by how well hours < h matched the
                     realised prices and shifted to continue from the last realised price.
    完美预知       : the same LP with the actual prices (upper bound).
All plans are executed by `execute_hour` on actual prices.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd
import scipy.sparse as sp
import highspy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                                     # noqa: E402
from forecast import load_scenarios, _matrices           # noqa: E402

OUT = "results/stochastic"
START, END = "2025-03-01", "2026-12-08"
TOL = 1e-6
INF = highspy.kHighsInf

# MPC conditioning settings (fixed a priori, not tuned on the test days)
LIK_SIGMA = 0.5        # error scale in log(1+price) units for the likelihood weights
LIK_HALFLIFE = 4.0     # hours: older hours of today count less
WEIGHT_FLOOR = 0.2     # mix 20% of the prior weights back in -> weights never collapse
SHIFT_RHO = 0.8        # per-hour decay of the "continue from last realised price" shift

PC, ETA_C, ETA_D = cfg.POWER_MW, cfg.ETA_CHARGE, cfg.ETA_DISCHARGE
WEAR = cfg.DEGRADATION_PER_MWH


# ======================================================================= LP
_struct_cache: dict = {}


def _structure(S: int, T: int, n_shared: int, cvar: bool):
    """Constraint matrix for the parts that do not depend on prices (cached).
    Column layout: c (S*T) | d (S*T) | e (S*T) | [eta | z (S)]."""
    key = (S, T, n_shared, cvar)
    if key in _struct_cache:
        return _struct_cache[key]
    N = S * T
    I = sp.identity(N, format="csr")
    shift = sp.kron(sp.identity(S), sp.eye(T, k=-1), format="csr")   # picks e[s,t-1]
    A_dyn = sp.hstack([-ETA_C * I, (1.0 / ETA_D) * I, I - shift], format="csr")
    blocks = [A_dyn]
    # NA rows: x[s,t] - x[0,t] = 0 for t < n_shared, s >= 1, x in {c, d}
    if S > 1 and n_shared > 0:
        rows, cols, vals = [], [], []
        r = 0
        for off in (0, N):                       # c block, d block
            for s in range(1, S):
                for t in range(n_shared):
                    rows += [r, r]
                    cols += [off + s * T + t, off + t]
                    vals += [1.0, -1.0]
                    r += 1
        blocks.append(sp.csr_matrix((vals, (rows, cols)), shape=(r, 3 * N)))
    A = sp.vstack(blocks, format="csr")
    n_eq = A.shape[0]
    if cvar:
        A = sp.hstack([A, sp.csr_matrix((n_eq, 1 + S))], format="csr")
    _struct_cache[key] = (A, n_eq)
    return A, n_eq


def solve_scenario_lp(prices, probs, soc0, soc_end, n_shared, lam=0.0, alpha=0.1):
    """prices (S, T), probs (S,) -> dict with charge/discharge/soc arrays (S, T),
    expected objective and status. n_shared = number of leading hours under NA."""
    P = np.atleast_2d(np.asarray(prices, float))
    S, T = P.shape
    p = np.asarray(probs, float)
    p = p / p.sum()
    N = S * T
    cvar = lam > 0
    A, n_eq = _structure(S, T, min(n_shared, T), cvar)

    pw = (p[:, None] * P).ravel()
    cost = np.concatenate([pw, -(pw - np.repeat(p, T) * WEAR), np.zeros(N)])  # minimise -profit
    lo = np.concatenate([np.zeros(2 * N), np.full(N, cfg.SOC_MIN)])
    hi = np.concatenate([np.full(2 * N, PC), np.full(N, cfg.SOC_MAX)])
    last = 2 * N + np.arange(S) * T + T - 1
    lo[last] = hi[last] = soc_end                       # terminal SOC in every scenario
    rhs = np.zeros(n_eq)
    rhs[np.arange(S) * T] = soc0
    rlo, rhi = rhs.copy(), rhs.copy()

    if cvar:
        # row_s:  z_s - eta + profit_s >= 0
        rows, cols, vals = [], [], []
        for s in range(S):
            sl = slice(s * T, (s + 1) * T)
            idx = np.arange(N)[sl]
            rows += [s] * (3 * T + 2)
            cols += list(idx) + list(N + idx) + [3 * N, 3 * N + 1 + s] + list(2 * N + idx)
            vals += list(-P[s]) + list(P[s] - WEAR) + [-1.0, 1.0] + [0.0] * T
        A_cv = sp.csr_matrix((vals, (rows, cols)), shape=(S, 3 * N + 1 + S))
        A = sp.vstack([A, A_cv], format="csr")
        cost = np.concatenate([cost, [-lam], lam / alpha * p])
        lo = np.concatenate([lo, [-INF], np.zeros(S)])
        hi = np.concatenate([hi, [INF], np.full(S, INF)])
        rlo = np.concatenate([rlo, np.zeros(S)])
        rhi = np.concatenate([rhi, np.full(S, INF)])

    Ac = A.tocsc()
    lp = highspy.HighsLp()
    lp.num_col_, lp.num_row_ = Ac.shape[1], Ac.shape[0]
    lp.col_cost_, lp.col_lower_, lp.col_upper_ = cost, lo, hi
    lp.row_lower_, lp.row_upper_ = rlo, rhi
    lp.a_matrix_.format_ = highspy.MatrixFormat.kColwise
    lp.a_matrix_.start_ = Ac.indptr
    lp.a_matrix_.index_ = Ac.indices
    lp.a_matrix_.value_ = Ac.data
    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.passModel(lp)
    h.run()
    ok = h.getModelStatus() == highspy.HighsModelStatus.kOptimal
    if not ok:
        raise RuntimeError(f"LP not optimal: {h.modelStatusToString(h.getModelStatus())}")
    x = np.asarray(h.getSolution().col_value)
    c = np.clip(x[:N], 0, None).reshape(S, T)
    d = np.clip(x[N:2 * N], 0, None).reshape(S, T)
    e = x[2 * N:3 * N].reshape(S, T)
    prof = (P * (d - c)).sum(1) - WEAR * d.sum(1)
    return dict(charge=c, discharge=d, soc=e, scen_profit=prof,
                expected=float(p @ prof), objective=-h.getInfo().objective_function_value)


# ================================================================ execution
def execute_hour(soc, charge, discharge, price):
    """Shared physics: clip a requested action to power and SOC limits, return
    (new_soc, executed_charge, executed_discharge, cash)."""
    ch = float(np.clip(charge, 0, PC))
    dis = float(np.clip(discharge, 0, PC))
    net = dis - ch                               # never both: keep the net action
    ch, dis = max(-net, 0.0), max(net, 0.0)
    dis = min(dis, max(soc - cfg.SOC_MIN, 0.0) * ETA_D)
    ch = min(ch, max(cfg.SOC_MAX - soc, 0.0) / ETA_C)
    soc = soc + ETA_C * ch - dis / ETA_D
    cash = price * (dis - ch) - WEAR * dis
    return soc, ch, dis, cash


def execute_schedule(actual, charge, discharge):
    soc = cfg.SOC_START
    socs, chs, dss, cash = [soc], [], [], 0.0
    for h in range(24):
        soc, ch, ds, cs = execute_hour(soc, charge[h], discharge[h], actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
    return _finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)


def _finish(actual, socs, ch, dis, cash):
    """Sanity checks: SOC bounds, power limits, energy balance, terminal SOC."""
    assert socs.min() >= cfg.SOC_MIN - TOL and socs.max() <= cfg.SOC_MAX + TOL, "SOC bounds"
    assert ch.max() <= PC + TOL and dis.max() <= PC + TOL, "power limit"
    bal = cfg.SOC_START + ETA_C * ch.sum() - dis.sum() / ETA_D
    assert abs(bal - socs[-1]) < 1e-6, "energy balance"
    assert abs(socs[-1] - cfg.SOC_START) < 1e-4, f"terminal SOC {socs[-1]:.5f}"
    assert abs(cash - (actual @ (dis - ch) - WEAR * dis.sum())) < 1e-6
    return dict(profit=float(cash), discharged=float(dis.sum()), soc=socs, charge=ch, discharge=dis)


# ================================================================ strategies
def day_ahead(scen, probs=None, lam=0.0, alpha=0.1):
    S = scen.shape[0]
    probs = np.full(S, 1.0 / S) if probs is None else probs
    r = solve_scenario_lp(scen, probs, cfg.SOC_START, cfg.SOC_START, 24, lam, alpha)
    return r["charge"][0], r["discharge"][0], r


def condition(scen, actual, h, prior, shift=True):
    """Scenario weights and shifted scenario paths for hours h..23, given actual[:h]."""
    if h == 0:
        return prior.copy(), scen.copy()
    err = np.log1p(scen[:, :h]) - np.log1p(actual[:h])[None, :]
    age = (h - 1 - np.arange(h))
    decay = 0.5 ** (age / LIK_HALFLIFE)
    ll = -0.5 * (err ** 2 * decay).sum(1) / LIK_SIGMA ** 2
    w = prior * np.exp(ll - ll.max())
    w /= w.sum()
    w = (1 - WEIGHT_FLOOR) * w + WEIGHT_FLOOR * prior
    if not shift:
        return w, scen.copy()
    gap = actual[h - 1] - scen[:, h - 1]                       # per-scenario miss at last hour
    k = np.arange(1, 25 - h)                                   # 1.. steps ahead
    adj = scen.copy()
    adj[:, h:] = np.clip(scen[:, h:] + gap[:, None] * SHIFT_RHO ** k[None, :], 0, 1000)
    return w, adj


def stochastic_mpc(scen, actual, record=False, shift=True):
    S = scen.shape[0]
    prior = np.full(S, 1.0 / S)
    soc = cfg.SOC_START
    socs, chs, dss, cash = [soc], [], [], 0.0
    W = []
    for h in range(24):
        w, adj = condition(scen, actual, h, prior, shift)
        r = solve_scenario_lp(adj[:, h:], w, soc, cfg.SOC_START, 1)
        soc, ch, ds, cs = execute_hour(soc, r["charge"][0, 0], r["discharge"][0, 0], actual[h])
        socs.append(soc); chs.append(ch); dss.append(ds); cash += cs
        if record:
            W.append(w)
    out = _finish(actual, np.array(socs), np.array(chs), np.array(dss), cash)
    if record:
        out["weights"] = np.array(W)
    return out


# ===================================================================== main
def main():
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    SC = load_scenarios()
    P, _ = _matrices()
    days = [d for d in pd.date_range(START, END).strftime("%Y-%m-%d")]
    missing = [d for d in days if d not in SC]
    assert not missing, missing

    # --- timing test of a 50 x 24 problem
    sc0 = SC[days[0]].astype(float)
    ts = []
    for n_sh in (24, 1):
        t1 = time.time()
        for _ in range(5):
            solve_scenario_lp(sc0, np.full(50, 0.02), cfg.SOC_START, cfg.SOC_START, n_sh)
        ts.append((time.time() - t1) / 5)
    print(f"50x24 solve time: two-stage {ts[0]*1000:.0f} ms, NA-first-hour {ts[1]*1000:.0f} ms")

    rows, cvar_rows, vss = [], [], []
    from forecast import point_forecast  # noqa: E402  (point.csv is the same numbers)
    pt = pd.read_csv("results/forecast/point.csv")
    pt = pt[pt["method"] == "blend"].pivot(index="date", columns="hour", values="forecast")
    LAMS = [0.0, 0.5, 2.0]
    for i, d in enumerate(days):
        act = P.loc[pd.Timestamp(d)].to_numpy(float)
        scen = SC[d].astype(float)
        res = {}
        pf = solve_scenario_lp(act[None, :], [1.0], cfg.SOC_START, cfg.SOC_START, 24)
        res["完美预知"] = execute_schedule(act, pf["charge"][0], pf["discharge"][0])
        c, dd, r2 = day_ahead(scen)
        res["两阶段日前"] = execute_schedule(act, c, dd)
        c, dd, rp = day_ahead(pt.loc[d].to_numpy(float)[None, :])
        res["确定性-点预测"] = execute_schedule(act, c, dd)
        c, dd, rev = day_ahead(scen.mean(0, keepdims=True))
        res["确定性-情景均值"] = execute_schedule(act, c, dd)
        res["随机MPC"] = stochastic_mpc(scen, act)
        res["随机MPC-仅重加权"] = stochastic_mpc(scen, act, shift=False)
        for k, v in res.items():
            rows.append((d, k, round(v["profit"], 4), round(v["discharged"], 4)))
        # VSS in the model's own world: evaluate the EV / point plans on the scenarios
        evv = lambda c_, d_: float(np.mean(scen @ (d_ - c_) - WEAR * d_.sum()))  # noqa: E731
        vss.append((d, r2["expected"], evv(rev["charge"][0], rev["discharge"][0]),
                    evv(rp["charge"][0], rp["discharge"][0])))
        # CVaR trade-off on every 4th day (subset)
        if i % 4 == 0:
            for lam in LAMS[1:]:
                c, dd, rc = day_ahead(scen, lam=lam, alpha=0.1)
                ex = execute_schedule(act, c, dd)
                prof_s = rc["scen_profit"]
                cvar_rows.append((d, lam, ex["profit"], prof_s.mean(),
                                  np.sort(prof_s)[:5].mean()))
            prof_s = r2["scen_profit"]
            cvar_rows.append((d, 0.0, res["两阶段日前"]["profit"], prof_s.mean(),
                              np.sort(prof_s)[:5].mean()))
        if i % 100 == 0:
            print(f"{d}  {time.time() - t0:.0f}s")

    daily = pd.DataFrame(rows, columns=["date", "strategy", "profit", "discharged_mwh"])
    # 固定时钟 from the baselines file
    base = pd.read_csv("results/baselines/daily_profit.csv")
    base = base[(base["rule"] == "固定时钟") & base["date"].isin(days)]
    assert len(base) == len(days), "固定时钟 missing days"
    daily = pd.concat([daily, base.rename(columns={"rule": "strategy"}).assign(discharged_mwh=np.nan)])
    daily.to_csv(os.path.join(OUT, "daily_profit.csv"), index=False)

    # cross-check our perfect foresight with results/lp
    lpf = pd.read_csv("results/lp/daily_profit.csv").set_index("date")["profit"]
    ours = daily[daily.strategy == "完美预知"].set_index("date")["profit"]
    common = ours.index.intersection(lpf.index)
    diff = (ours[common] - lpf[common]).abs()
    print(f"perfect-foresight check vs results/lp: {len(common)} common days, "
          f"max |diff| {diff.max():.2f}, days with diff>1: {list(diff[diff > 1].index)}")

    # comparison table
    daily["date"] = pd.to_datetime(daily["date"])
    daily["period"] = np.where(daily["date"].dt.year == 2025, "2025(3/1起)", "2026 YTD(至12/8)")
    tab = daily.pivot_table(index="strategy", columns="period", values="profit", aggfunc="sum")
    tab["合计"] = tab.sum(1)
    order = ["完美预知", "随机MPC", "随机MPC-仅重加权", "两阶段日前", "确定性-点预测", "确定性-情景均值", "固定时钟"]
    tab = tab.loc[order]
    for col in list(tab.columns):
        tab[f"捕获率_{col}"] = tab[col] / tab.loc["完美预知", col]
    tab.round(4).to_csv(os.path.join(OUT, "comparison.csv"))
    print(tab.round(3).to_string())

    v = pd.DataFrame(vss, columns=["date", "stoch_expected", "ev_plan_on_scen", "point_plan_on_scen"])
    v.to_csv(os.path.join(OUT, "vss_in_model.csv"), index=False)
    print("in-model VSS per day (mean): vs EV plan", (v.stoch_expected - v.ev_plan_on_scen).mean().round(2),
          " vs point plan", (v.stoch_expected - v.point_plan_on_scen).mean().round(2))

    cv = pd.DataFrame(cvar_rows, columns=["date", "lam", "actual_profit", "model_mean", "model_worst10pct"])
    cvs = cv.groupby("lam").agg(days=("date", "count"), actual_mean=("actual_profit", "mean"),
                                actual_p10=("actual_profit", lambda x: x.quantile(0.1)),
                                actual_min=("actual_profit", "min"),
                                model_mean=("model_mean", "mean"), model_worst10pct=("model_worst10pct", "mean"))
    cvs.round(2).to_csv(os.path.join(OUT, "cvar_tradeoff.csv"))
    print(cvs.round(2).to_string())

    plots(daily, SC, P, pt)
    print(f"total runtime {time.time() - t0:.0f}s")


# ==================================================================== plots
def plots(daily, SC, P, pt):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    cols = {"完美预知": "#257de0", "随机MPC": "#f47230", "两阶段日前": "#00b894",
            "确定性-点预测": "#f2a600", "固定时钟": "#6a4ce2"}
    m = daily.assign(month=daily["date"].dt.to_period("M").dt.to_timestamp()) \
        .pivot_table(index="month", columns="strategy", values="profit", aggfunc="sum") / 1000
    fig, ax = plt.subplots(figsize=(11, 4.8))
    for k, c in cols.items():
        ax.plot(m.index, m[k], color=c, lw=2, marker="o", ms=4, label=k)
    ax.set_yscale("symlog", linthresh=10)
    ax.set_ylabel("月利润（千加元，对称对数轴）")
    ax.set_title("每月利润：各策略 vs 完美预知（2025-03 至 2026-12-08；2026-12 只有 8 天）")
    ax.grid(alpha=0.25)
    ax.legend(ncol=5, fontsize=9, frameon=False, loc="upper left")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "monthly_profit.png"), dpi=130)
    plt.close(fig)

    # example day: a spike day where MPC differs from the two-stage plan
    dd = daily.pivot_table(index="date", columns="strategy", values="profit")
    pick = (dd["随机MPC"] - dd["两阶段日前"]).where(dd["完美预知"] > 2000).idxmax()
    d = pick.strftime("%Y-%m-%d")
    act = P.loc[pick].to_numpy(float)
    scen = SC[d].astype(float)
    mpc = stochastic_mpc(scen, act, record=True)
    c, ds, _ = day_ahead(scen)
    two = execute_schedule(act, c, ds)
    hrs = np.arange(24)
    fig, axes = plt.subplots(3, 1, figsize=(10, 11), gridspec_kw=dict(height_ratios=[1.2, 1, 1]))
    ax = axes[0]
    for row in scen:
        ax.plot(hrs, row, color="#9aa7b8", lw=0.6, alpha=0.4)
    ax.plot([], [], color="#9aa7b8", lw=1, label="50 条情景（日前生成）")
    ax.plot(hrs, pt.loc[d].to_numpy(float), color="#257de0", lw=2, label="点预测")
    ax.plot(hrs, act, color="#191919", lw=2, marker="o", ms=3, label="实际电价")
    ax.set_ylabel("加元/MWh"); ax.set_title(f"示例日 {d}：情景扇形 vs 实际")
    ax.legend(fontsize=9, frameon=False); ax.set_xticks(range(0, 24, 2))
    ax = axes[1]
    W = mpc["weights"]                             # (24 hours, 50 scenarios)
    order = np.argsort(W[-1])
    im = ax.imshow(W[:, order].T, aspect="auto", cmap="Blues", origin="lower",
                   extent=[-0.5, 23.5, -0.5, 49.5])
    ax.set_ylabel("情景（按最后权重排序）"); ax.set_title("随机 MPC：每小时决策时的情景权重（越深越重）")
    ax.set_xticks(range(0, 24, 2))
    fig.colorbar(im, ax=ax, pad=0.01, label="权重")
    ax = axes[2]
    w_ = 0.38
    ax.bar(hrs - w_ / 2, mpc["discharge"] - mpc["charge"], w_, color="#f47230",
           label=f"随机MPC（利润 {mpc['profit']:,.0f}）")
    ax.bar(hrs + w_ / 2, two["discharge"] - two["charge"], w_, color="#00b894",
           label=f"两阶段日前（利润 {two['profit']:,.0f}）")
    ax.axhline(0, color="#666", lw=0.8)
    ax.set_ylabel("MW（+放电 / −充电）"); ax.set_xlabel("小时")
    pf_profit = dd.loc[pick, "完美预知"]
    ax.set_title(f"实际执行的动作（完美预知利润 {pf_profit:,.0f} 加元）")
    ax.legend(fontsize=9, frameon=False, loc="lower left"); ax.set_xticks(range(0, 24, 2))
    ax2 = ax.twinx()
    ax2.plot(np.arange(25) - 0.5, mpc["soc"], color="#f47230", lw=1.5, ls="--")
    ax2.plot(np.arange(25) - 0.5, two["soc"], color="#00b894", lw=1.5, ls="--")
    ax2.set_ylabel("SOC MWh（虚线）"); ax2.set_ylim(0, cfg.SOC_MAX)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "example_day.png"), dpi=130)
    plt.close(fig)
    print("example day:", d)


if __name__ == "__main__":
    main()
