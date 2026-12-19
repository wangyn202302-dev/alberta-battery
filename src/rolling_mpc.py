"""Rolling-horizon (MPC) dispatch of the 10 MW / 20 MWh battery, no look-ahead.

Market timing: the pool price of hour h is only known after hour h ends.
So the action for hour h may use actual prices of hours < h and forecasts for
hours >= h; it is then paid at the actual price of hour h.

Strategies (every day starts at SOC_START and must end at SOC_START):
  day_ahead      LP on the day-ahead point forecast at midnight, execute the
                 fixed 24 h schedule on actual prices.
  mpc            at the start of each hour h, re-solve the LP for h..23 on the
                 (unchanged) day-ahead forecast from the current actual SOC with
                 terminal SOC_START; execute only hour h.
  mpc_corr       as mpc, but the remaining forecast is first corrected with the
                 latest observed error (log space):
                     log(1+f'_k) = log(1+f_k) + beta_j * e_{h-1},  j = k-h+1
                 e_{h-1} = log(1+actual) - log(1+forecast) of the last finished
                 hour (yesterday 23:00 when h = 0). beta_j is the least-squares
                 regression of the error j hours later on the current error,
                 fitted only on days before the current day (expanding window).
                 It decays with j by construction, nothing hand-tuned.
  mpc_corr_hyst  as mpc_corr, but the planner charges an extra HURDLE $/MWh on
                 discharged energy (a price-spread threshold): only trade when the
                 forecast spread beats losses + wear + HURDLE. Execution still pays
                 only the real wear cost.

All strategies go through the same physics function `step()`.

Run from project root:  .venv/bin/python src/rolling_mpc.py
"""
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as C  # noqa: E402
from battery_lp import solve_day  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = "results/rolling"
FORECAST_CACHE = "results/forecast/point.csv"
METHOD = "blend"            # = "best" in forecast.py
HURDLE = 10.0               # $/MWh extra planning cost for mpc_corr_hyst
MIN_HIST_DAYS = 14          # days of error history before correction kicks in
PRICE_CAP = 1000.0
TOL = 1e-6
STRATS = ["day_ahead", "mpc", "mpc_corr", "mpc_corr_hyst"]
LABELS = {"day_ahead": "日前计划", "mpc": "滚动MPC", "mpc_corr": "MPC+日内修正",
          "mpc_corr_hyst": "MPC+修正+门槛", "perfect": "完美预知", "固定时钟": "固定时钟"}

PARAMS = {k: getattr(C, k) for k in ("POWER_MW", "ETA_CHARGE", "ETA_DISCHARGE",
                                     "SOC_MIN", "SOC_MAX", "DEGRADATION_PER_MWH")}


# ------------------------------------------------------------ physics
def step(soc, charge, discharge, price, p=PARAMS):
    """Execute one hour. Clips to power limits, nets simultaneous charge and
    discharge, clips to SOC bounds. Returns (new_soc, c, d, cash $)."""
    c = min(max(float(charge), 0.0), p["POWER_MW"])
    d = min(max(float(discharge), 0.0), p["POWER_MW"])
    net = d - c
    c, d = (0.0, net) if net > 0 else (-net, 0.0)
    d = min(d, max(soc - p["SOC_MIN"], 0.0) * p["ETA_DISCHARGE"])
    c = min(c, max(p["SOC_MAX"] - soc, 0.0) / p["ETA_CHARGE"])
    new = soc + p["ETA_CHARGE"] * c - d / p["ETA_DISCHARGE"]
    new = min(max(new, p["SOC_MIN"]), p["SOC_MAX"])
    cash = price * (d - c) - p["DEGRADATION_PER_MWH"] * d
    return new, c, d, cash


def restore_action(soc, target=C.SOC_START, p=PARAMS):
    """(charge, discharge) that moves soc to target in one hour if possible."""
    gap = target - soc
    if gap > 0:
        return gap / p["ETA_CHARGE"], 0.0
    return 0.0, -gap * p["ETA_DISCHARGE"]


def run_day(actual, get_plan, rolling):
    """Simulate one day. get_plan(h, soc) -> (charge, discharge) arrays for h..23.
    rolling=False: plan once at h=0 and keep it. The last hour always restores
    SOC_START (identical to the plan whenever the plan was executed exactly)."""
    soc = C.SOC_START
    log = {"c": np.zeros(24), "d": np.zeros(24), "soc": np.zeros(24), "cash": np.zeros(24)}
    plan = None
    for h in range(24):
        if rolling or plan is None:
            pc, pd_ = get_plan(h, soc)
            plan = (np.r_[np.zeros(h), pc], np.r_[np.zeros(h), pd_])
        c, d = plan[0][h], plan[1][h]
        if h == 23:
            c, d = restore_action(soc)
        soc, c, d, cash = step(soc, c, d, actual[h])
        log["c"][h], log["d"][h], log["soc"][h], log["cash"][h] = c, d, soc, cash
    check_day(log, actual)
    return log


def check_day(log, actual, p=PARAMS):
    c, d, s = log["c"], log["d"], log["soc"]
    assert (c >= -TOL).all() and (d >= -TOL).all()
    assert (c <= p["POWER_MW"] + TOL).all() and (d <= p["POWER_MW"] + TOL).all()
    assert (s >= p["SOC_MIN"] - TOL).all() and (s <= p["SOC_MAX"] + TOL).all()
    balance = C.SOC_START + p["ETA_CHARGE"] * c.sum() - d.sum() / p["ETA_DISCHARGE"]
    assert abs(balance - s[-1]) < 1e-6, "energy balance"
    assert abs(s[-1] - C.SOC_START) < 1e-5, f"terminal SOC {s[-1]}"
    cash = actual @ (d - c) - p["DEGRADATION_PER_MWH"] * d.sum()
    assert abs(cash - log["cash"].sum()) < 1e-6


def lp_plan(prices, soc, params=PARAMS):
    r = solve_day(prices, soc, C.SOC_START, params)
    if not r["success"]:          # should not happen; fall back to "go home"
        T = len(prices)
        c, d = np.zeros(T), np.zeros(T)
        c[-1], d[-1] = restore_action(soc)
        return c, d
    return r["charge"], r["discharge"]


# ------------------------------------------------------------ forecast correction
def log_err(actual, fc):
    return np.log1p(np.clip(actual, 0, None)) - np.log1p(np.clip(fc, 0, None))


def fit_beta(err_series):
    """beta_j (j=1..24) = sum(e_t e_{t+j}) / sum(e_t^2) over a 1-D error series
    (zero-mean errors assumed, LS through the origin)."""
    e = err_series
    den = e[:-1] @ e[:-1]
    if den <= 0:
        return np.zeros(25)
    beta = np.zeros(25)
    for j in range(1, 25):
        beta[j] = (e[:-j] @ e[j:]) / den
    return np.clip(beta, 0, 1)


def corrected(fc_rest, e_last, beta):
    """Correct forecasts for hours h..23 (length L) with the last observed error."""
    L = len(fc_rest)
    adj = beta[1:L + 1] * e_last
    return np.clip(np.expm1(np.log1p(np.clip(fc_rest, 0, None)) + adj), 0, PRICE_CAP)


# ------------------------------------------------------------ main loop
def load_data():
    f = pd.read_csv(FORECAST_CACHE)
    f = f[f.method == METHOD].sort_values(["date", "hour"])
    days = sorted(f.date.unique())
    A = f.pivot(index="date", columns="hour", values="actual").loc[days].to_numpy()
    F = f.pivot(index="date", columns="hour", values="forecast").loc[days].to_numpy()
    return days, A, F


def simulate_all(days, A, F, keep_logs=()):
    E = log_err(A, F)                     # day x 24 log errors
    rows, logs = [], {}
    plan_hyst = dict(PARAMS, DEGRADATION_PER_MWH=PARAMS["DEGRADATION_PER_MWH"] + HURDLE)
    for i, day in enumerate(days):
        a, f = A[i], F[i]
        hist = E[:i].ravel()              # errors of days strictly before today
        beta = fit_beta(hist) if i >= MIN_HIST_DAYS else np.zeros(25)
        e_prev = E[i - 1, 23] if i > 0 else 0.0   # yesterday 23:00, known at midnight
        err_today = E[i]

        def e_last(h):
            return e_prev if h == 0 else err_today[h - 1]   # only finished hours

        planners = {
            "day_ahead": (lambda h, s: lp_plan(f[h:], s), False),
            "mpc": (lambda h, s: lp_plan(f[h:], s), True),
            "mpc_corr": (lambda h, s: lp_plan(corrected(f[h:], e_last(h), beta), s), True),
            "mpc_corr_hyst": (lambda h, s: lp_plan(corrected(f[h:], e_last(h), beta), s,
                                                   plan_hyst), True),
        }
        for name, (fn, rolling) in planners.items():
            lg = run_day(a, fn, rolling)
            rows.append((day, name, lg["cash"].sum(), lg["d"].sum()))
            if day in keep_logs:
                logs[(day, name)] = lg
        pf = solve_day(a, C.SOC_START, C.SOC_START, PARAMS)
        rows.append((day, "perfect", pf["profit"], pf["discharge"].sum()))
        if i % 100 == 0:
            print(f"  {day}  ({i + 1}/{len(days)})", flush=True)
    df = pd.DataFrame(rows, columns=["date", "strategy", "profit", "discharged_mwh"])
    return df, logs


def sanity_perfect_mpc(days, A, n=5):
    """MPC fed the actual prices as 'forecast' must equal the perfect-foresight LP."""
    for i in np.linspace(0, len(days) - 1, n).astype(int):
        a = A[i]
        lg = run_day(a, lambda h, s: lp_plan(a[h:], s), True)
        pf = solve_day(a, C.SOC_START, C.SOC_START, PARAMS)["profit"]
        assert abs(lg["cash"].sum() - pf) < 1e-3 * max(1, abs(pf)), (days[i], lg["cash"].sum(), pf)
    print("sanity: MPC with perfect forecast == perfect-foresight LP on", n, "days")


def comparison(df, days):
    base = pd.read_csv("results/baselines/daily_profit.csv")
    base = base[base.rule == "固定时钟"][["date", "profit"]].assign(strategy="固定时钟")
    base["discharged_mwh"] = np.nan
    lpfile = pd.read_csv("results/lp/daily_profit.csv")
    common = sorted(set(days) & set(base.date))   # days where every strategy exists
    allp = pd.concat([df, base[base.date.isin(days)]])
    allp = allp[allp.date.isin(common)].copy()
    allp["period"] = np.where(allp.date < "2026-01-01", "2025 (3/1起)", "2026 (至12/8)")
    tab = allp.pivot_table(index=["strategy"], columns="period", values="profit", aggfunc="sum")
    tab["合计"] = tab.sum(axis=1)
    nd = allp[allp.strategy == "perfect"].groupby("period").size()
    out = []
    for s in STRATS + ["固定时钟", "perfect"]:
        r = {"strategy": s, "名称": LABELS[s]}
        for col in tab.columns:
            r[f"profit_{col}"] = round(tab.loc[s, col])
            r[f"capture_{col}"] = round(tab.loc[s, col] / tab.loc["perfect", col], 3)
        sub = allp[allp.strategy == s]
        r["loss_days"] = int((sub.profit < 0).sum())
        r["mwh_discharged_per_day"] = round(sub.discharged_mwh.mean(), 1) if s != "固定时钟" else np.nan
        out.append(r)
    comp = pd.DataFrame(out)
    # cross-check perfect foresight against results/lp
    chk = lpfile[lpfile.date.isin(common)].profit.sum()
    mine = tab.loc["perfect", "合计"]
    print(f"perfect foresight here {mine:,.0f} vs results/lp {chk:,.0f} on the same days")
    return comp, allp, len(common), nd


def plot_monthly(allp, path):
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    m = allp.assign(month=allp.date.str[:7]).pivot_table(index="month", columns="strategy",
                                                         values="profit", aggfunc="sum") / 1000
    fig, ax = plt.subplots(figsize=(12, 5.5))
    style = {"perfect": ("#999999", "--"), "固定时钟": ("#7f7f7f", ":"),
             "day_ahead": ("#f47230", "-"), "mpc": ("#00b894", "-"),
             "mpc_corr": ("#257de0", "-"), "mpc_corr_hyst": ("#8e44ad", "-")}
    same = np.allclose(m["mpc"], m["day_ahead"])   # identical by Bellman optimality
    for s in ["perfect", "固定时钟", "day_ahead", "mpc", "mpc_corr", "mpc_corr_hyst"]:
        if s == "mpc" and same:
            continue
        col, ls = style[s]
        lab = "日前计划 = 滚动MPC（完全重合）" if (s == "day_ahead" and same) else LABELS[s]
        ax.plot(m.index, m[s], ls, color=col, marker="o", ms=3,
                lw=2.2 if s == "mpc_corr" else 1.5, label=lab)
    ax.axhline(0, color="#cccccc", lw=0.8)
    ax.set_ylabel("月利润（千加元）")
    ax.set_xticks(range(len(m.index)))
    ax.set_xticklabels(m.index, rotation=60, fontsize=8)
    ax.set_title("滚动优化 vs 日前计划 vs 简单规则：每月利润（10 MW / 20 MWh）")
    ax.legend(ncol=3, fontsize=9, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def plot_example(day, i, A, F, days, path):
    """Re-run one day with full logging of the re-planned forecasts."""
    E = log_err(A, F)
    beta = fit_beta(E[:i].ravel())
    a, f = A[i], F[i]
    e_prev = E[i - 1, 23]
    soc, snaps, acts, socs = C.SOC_START, {}, [], []
    for h in range(24):
        e = e_prev if h == 0 else E[i, h - 1]
        fr = corrected(f[h:], e, beta)
        if h in (0, 8, 14, 17):
            snaps[h] = fr
        pc, pd_ = lp_plan(fr, soc)
        c, d = (pc[0], pd_[0]) if h < 23 else restore_action(soc)
        soc, c, d, _ = step(soc, c, d, a[h])
        acts.append(d - c)
        socs.append(soc)
    da = run_day(a, lambda h, s: lp_plan(f[h:], s), False)

    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 7.5), sharex=True,
                                   gridspec_kw={"height_ratios": [3, 2]})
    hrs = np.arange(24)
    ax1.plot(hrs, a, "k-", lw=2.2, marker="o", ms=3, label="实际电价")
    ax1.plot(hrs, f, "--", color="#f47230", lw=1.5, label="日前预测（0 点做的）")
    cols = {8: "#00b894", 14: "#257de0", 17: "#8e44ad"}
    for h in (8, 14, 17):
        ax1.plot(hrs[h:], snaps[h], "-", color=cols[h], lw=1.3, alpha=0.9,
                 label=f"{h} 点修正后的预测")
    ax1.set_ylabel("加元/MWh")
    ax1.set_title(f"{day}：MPC 每小时根据已出的实际价重新预测、重新规划")
    ax1.legend(fontsize=9, frameon=False)
    ax1.spines[["top", "right"]].set_visible(False)
    w = 0.4
    ax2.bar(hrs - w / 2, da["d"] - da["c"], w, color="#f47230", label="日前计划的动作")
    ax2.bar(hrs + w / 2, acts, w, color="#257de0", label="MPC+修正 实际动作")
    ax2b = ax2.twinx()
    ax2b.plot(hrs, socs, color="#257de0", lw=1.2, ls=":", label="MPC 电量 (MWh)")
    ax2b.plot(hrs, da["soc"], color="#f47230", lw=1.2, ls=":", label="日前 电量 (MWh)")
    ax2b.set_ylim(0, C.ENERGY_MWH * 1.05)
    ax2b.set_ylabel("电量 MWh")
    ax2.axhline(0, color="#999999", lw=0.8)
    ax2.set_ylabel("放电(+) / 充电(-)  MW")
    ax2.set_xlabel("小时")
    ax2.set_xticks(hrs)
    h1, l1 = ax2.get_legend_handles_labels()
    h2, l2 = ax2b.get_legend_handles_labels()
    ax2.legend(h1 + h2, l1 + l2, fontsize=8, frameon=False, ncol=2, loc="center left")
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def main():
    os.makedirs(OUT, exist_ok=True)
    days, A, F = load_data()
    print(f"{len(days)} days {days[0]} .. {days[-1]}")
    sanity_perfect_mpc(days, A)
    t0 = time.time()
    df, _ = simulate_all(days, A, F)
    print(f"simulated in {time.time() - t0:.0f}s")
    df.round({"profit": 2, "discharged_mwh": 3}).to_csv(f"{OUT}/daily_profit.csv", index=False)
    comp, allp, ncommon, nd = comparison(df, days)
    comp.to_csv(f"{OUT}/comparison.csv", index=False)
    print(f"common days: {ncommon}  ({dict(nd)})")
    print(comp.to_string())
    plot_monthly(allp, f"{OUT}/monthly_profit.png")
    # example day: where corrected MPC gained most over the day-ahead schedule
    w = df.pivot(index="date", columns="strategy", values="profit")
    gain = (w["mpc_corr"] - w["day_ahead"]).sort_values()
    ex = gain.index[-1]
    print("example day", ex, "gain", round(gain.iloc[-1]), w.loc[ex].round(0).to_dict())
    plot_example(ex, days.index(ex), A, F, days, f"{OUT}/example_day.png")
    # extra diagnostics for the summary
    w["spike"] = A.max(axis=1) >= 500
    for s in STRATS + ["perfect"]:
        print(f"{s:14s} spike-day share of profit {w.loc[w.spike, s].sum() / w[s].sum():.2f}  "
              f"worst day {w[s].idxmin()} {w[s].min():,.0f}")
    print("n spike days", int(w.spike.sum()))


if __name__ == "__main__":
    main()
