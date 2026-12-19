"""Simple no-look-ahead trading baselines for the Alberta battery.

Every rule decides a day's schedule using only information available before
that day starts (or, for the threshold rule, the current hour's price plus
past statistics). All rules run through the same physics function.

Run from project root:  .venv/bin/python src/baselines.py
"""
import os
import sys

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import (POWER_MW, ENERGY_MWH, ETA_CHARGE, ETA_DISCHARGE, SOC_MIN,  # noqa: E402
                    SOC_MAX, SOC_START, DEGRADATION_PER_MWH, PRICE_FILE)

OUT_DIR = "results/baselines"
LOOKBACK_DAYS = 30
N_HOURS = 2          # charge / discharge hours for clock + persistence rules
TOL = 1e-6


# ----------------------------------------------------------------- data
def load_prices():
    raw = pd.read_csv(PRICE_FILE, parse_dates=["time"])
    n_dup = int(raw["time"].duplicated().sum())
    raw = raw.groupby("time", as_index=True)["price"].mean()   # DST fall-back duplicates
    grid = pd.date_range(raw.index.min().normalize(),
                         raw.index.max().normalize() + pd.Timedelta(hours=23), freq="h")
    s = raw.reindex(grid)
    n_missing = int(s.isna().sum())
    s = s.ffill(limit=3)
    day = s.index.normalize()
    complete = s.notna().groupby(day).all()
    bad_days = complete[~complete].index
    s = s[~day.isin(bad_days)]
    info = dict(rows=len(raw), duplicates=n_dup, missing_hours=n_missing,
                dropped_days=len(bad_days), dropped_list=[d.date() for d in bad_days])
    # matrix: one row per day, 24 columns
    mat = s.to_frame("p").assign(d=s.index.normalize(), h=s.index.hour) \
        .pivot(index="d", columns="h", values="p")
    return mat, info


# -------------------------------------------------------------- physics
def simulate(prices, power):
    """Execute a requested hourly power schedule (MW, + = discharge, - = charge)
    on real prices. Clips to power limits and SOC bounds. Returns profit, SOC
    trajectory (25 values) and the executed charge/discharge MW."""
    soc = SOC_START
    socs = [soc]
    ch = np.zeros(24)
    dis = np.zeros(24)
    for h in range(24):
        p = float(np.clip(power[h], -POWER_MW, POWER_MW))
        if p > 0:   # discharge: SOC drops by p / eta
            p = min(p, (soc - SOC_MIN) * ETA_DISCHARGE)
            dis[h] = max(p, 0.0)
            soc -= dis[h] / ETA_DISCHARGE
        elif p < 0:  # charge: SOC rises by |p| * eta
            q = min(-p, (SOC_MAX - soc) / ETA_CHARGE)
            ch[h] = max(q, 0.0)
            soc += ch[h] * ETA_CHARGE
        socs.append(soc)
    profit = float(np.sum(prices * (dis - ch)) - DEGRADATION_PER_MWH * dis.sum())
    return profit, np.array(socs), ch, dis


def check(socs, ch, dis):
    """Sanity checks: SOC bounds, power limits, no simultaneous ch/dis, energy balance."""
    assert socs.min() >= SOC_MIN - TOL and socs.max() <= SOC_MAX + TOL, "SOC out of bounds"
    assert ch.max() <= POWER_MW + TOL and dis.max() <= POWER_MW + TOL, "power limit"
    assert not np.any((ch > TOL) & (dis > TOL)), "simultaneous charge/discharge"
    balance = SOC_START + ETA_CHARGE * ch.sum() - dis.sum() / ETA_DISCHARGE
    assert abs(balance - socs[-1]) < 1e-6, "energy balance broken"


# -------------------------------------------------- scheduling helpers
def plan_from_hours(charge_hours, discharge_hours):
    """Turn a set of charge / discharge hours into a power schedule that uses as
    much of the battery as possible AND ends exactly at SOC_START.
    Charge at power a, discharge at power b with a*eta_c*|C| = b/eta_d*|D|;
    scale up as far as power limits and SOC bounds (walked in time order) allow."""
    C, D = list(charge_hours), list(discharge_hours)
    if not C or not D:
        return np.zeros(24)
    # unit plan: store 1 MWh total in the battery over C, remove 1 MWh over D
    a = 1.0 / (ETA_CHARGE * len(C))          # MW per charge hour
    b = ETA_DISCHARGE / len(D)               # MW per discharge hour
    unit = np.zeros(24)
    unit[C] = -a
    unit[D] = b
    soc_delta = np.cumsum(np.where(unit < 0, -unit * ETA_CHARGE, -unit / ETA_DISCHARGE))
    k = POWER_MW / max(a, b)
    if soc_delta.max() > TOL:
        k = min(k, (SOC_MAX - SOC_START) / soc_delta.max())
    if soc_delta.min() < -TOL:
        k = min(k, (SOC_START - SOC_MIN) / -soc_delta.min())
    return k * unit


def threshold_run(prices, lo, hi):
    """Hour-by-hour reactive rule: charge at full power if price < lo, discharge
    if price > hi. Guard: never drift so far that SOC_START can't be reached by
    midnight; in the last hours this forces a return trade at whatever price."""
    soc = SOC_START
    power = np.zeros(24)
    for h in range(24):
        r = 23 - h                                     # hours left after this one
        lo_soc = SOC_START - r * POWER_MW * ETA_CHARGE  # SOC must end this hour in [lo_soc, hi_soc]
        hi_soc = SOC_START + r * POWER_MW / ETA_DISCHARGE
        want = 0.0
        if prices[h] < lo:
            want = -POWER_MW
        elif prices[h] > hi:
            want = POWER_MW
        # SOC after `want`
        new = soc - want / ETA_DISCHARGE if want > 0 else soc - want * ETA_CHARGE
        new = float(np.clip(new, max(lo_soc, SOC_MIN), min(hi_soc, SOC_MAX)))
        delta = new - soc
        p = -delta / ETA_CHARGE if delta > 0 else -delta * ETA_DISCHARGE
        power[h] = p
        soc = new
    return power


# ------------------------------------------------------------------ main
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    mat, info = load_prices()
    days = mat.index
    rows = []
    n_eval = 0
    for i, d in enumerate(days):
        past = mat[(mat.index < d) & (mat.index >= d - pd.Timedelta(days=LOOKBACK_DAYS))]
        if len(past) < LOOKBACK_DAYS - 3:      # need ~30 days of history first
            continue
        today = mat.loc[d].to_numpy()
        n_eval += 1
        plans = {}
        # 1. fixed clock: hour-of-day averages over past 30 days
        avg = past.mean().to_numpy()
        order = np.argsort(avg)
        plans["固定时钟"] = plan_from_hours(order[:N_HOURS], order[-N_HOURS:])
        # 2. threshold: 25th / 75th percentile of all past-30-day hourly prices
        allp = past.to_numpy().ravel()
        plans["阈值规则"] = threshold_run(today, np.percentile(allp, 25), np.percentile(allp, 75))
        # 3. persistence: yesterday's prices as tomorrow's forecast
        yday = d - pd.Timedelta(days=1)
        if yday in mat.index:
            y = mat.loc[yday].to_numpy()
            o = np.argsort(y)
            plans["昨日照搬"] = plan_from_hours(o[:N_HOURS], o[-N_HOURS:])
        else:                                   # yesterday dropped: fall back to last known day
            y = past.iloc[-1].to_numpy()
            o = np.argsort(y)
            plans["昨日照搬"] = plan_from_hours(o[:N_HOURS], o[-N_HOURS:])
        for rule, pw in plans.items():
            profit, socs, ch, dis = simulate(today, pw)
            check(socs, ch, dis)
            assert abs(socs[-1] - SOC_START) < 1e-6, f"{rule} {d.date()} did not return to SOC_START"
            rows.append(dict(date=d.date(), rule=rule, profit=round(profit, 2),
                             charged_mwh=ch.sum(), discharged_mwh=dis.sum(),
                             max_price=today.max()))

    df = pd.DataFrame(rows)
    df[["date", "rule", "profit"]].to_csv(f"{OUT_DIR}/daily_profit.csv", index=False)

    # -------- summaries
    df["date"] = pd.to_datetime(df["date"])
    df["year"] = df["date"].dt.year
    annual = df.pivot_table(index="rule", columns="year", values="profit", aggfunc="sum")
    print("data:", info)
    print("evaluated days:", n_eval, "from", df["date"].min().date(), "to", df["date"].max().date())
    print("annual profit:\n", annual.round(0))
    print("days with loss:\n", df[df.profit < 0].groupby("rule").size())
    print("MWh discharged per day:\n", df.groupby("rule")["discharged_mwh"].mean().round(2))
    # spike days: top 5% max price
    spike = df["max_price"] >= df["max_price"].quantile(0.95)
    print("share of profit from top-5% spike days:\n",
          (df[spike].groupby("rule").profit.sum() / df.groupby("rule").profit.sum()).round(3))
    # perfect hindsight-free comparison point: best possible single cycle each day (info only)
    best = []
    for d in df["date"].unique():
        p = mat.loc[d].to_numpy()
        o = np.argsort(p)
        best.append(simulate(p, plan_from_hours(o[:N_HOURS], o[-N_HOURS:]))[0])
    print("reference: same 2h/2h plan but with perfect knowledge of today's prices, total:",
          round(sum(best)))
    monthly = df.groupby([df["date"].dt.to_period("M"), "rule"]).profit.sum().unstack()
    monthly.to_csv(f"{OUT_DIR}/monthly_profit.csv")

    # -------- chart
    colors = {"固定时钟": "#257de0", "阈值规则": "#f47230", "昨日照搬": "#00b894"}
    plt.rcParams["font.sans-serif"] = ["PingFang SC", "Heiti SC", "Arial Unicode MS"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(11, 5), dpi=150)
    x = np.arange(len(monthly))
    w = 0.27
    for j, rule in enumerate(["固定时钟", "阈值规则", "昨日照搬"]):
        ax.bar(x + (j - 1) * w, monthly[rule] / 1000, width=w - 0.02, color=colors[rule],
               label=rule, zorder=3)
    ax.axhline(0, color="#c2c2c2", lw=1, zorder=2)
    ax.set_xticks(x)
    ax.set_xticklabels([str(p) for p in monthly.index], rotation=60, fontsize=8, color="#666666")
    ax.set_ylabel("月利润（千加元）", color="#666666")
    ax.set_title("三种简单规则的月利润（10 MW / 20 MWh 电池，阿尔伯塔电价）", fontsize=12, color="#191919")
    ax.grid(axis="y", color="#e7e7e7", zorder=0)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color("#c2c2c2")
    ax.spines["bottom"].set_color("#c2c2c2")
    ax.legend(frameon=False, ncol=3, loc="upper left")
    ax.text(0, -0.28, "2025-01 只从 1/28 起算（前面要攒 30 天历史）；2026-12 只到 12/8；22 个缺数据日已剔除。",
            transform=ax.transAxes, fontsize=8, color="#666666")
    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/monthly_comparison.png")
    return df, annual, info


if __name__ == "__main__":
    main()
