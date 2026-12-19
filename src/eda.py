"""Exploratory analysis of Alberta (AESO) hourly pool prices for a battery-storage trader.

Run:  .venv/bin/python src/eda.py
Outputs: analysis/figures/*.png and analysis/eda_stats.txt (raw numbers used in eda_findings.md)
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "pool_price.csv"
FIG = ROOT / "analysis" / "figures"
FIG.mkdir(parents=True, exist_ok=True)

# Palette (validated reference categorical order) and neutral inks
BLUE, ORANGE, AQUA, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK2, GRID = "#191919", "#666666", "#e7e7e7"
SEASON_COLORS = {"Winter": BLUE, "Spring": AQUA, "Summer": ORANGE, "Fall": YELLOW}
SEASON_ORDER = ["Winter", "Spring", "Summer", "Fall"]

plt.rcParams.update({
    "figure.dpi": 120, "savefig.dpi": 150, "font.size": 10,
    "axes.edgecolor": "#c2c2c2", "axes.labelcolor": INK2, "axes.titlecolor": INK,
    "axes.titlesize": 12, "axes.titleweight": "bold",
    "xtick.color": INK2, "ytick.color": INK2,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False,
})

out_lines = []


def log(s=""):
    print(s)
    out_lines.append(str(s))


def season(m):
    return {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
            6: "Summer", 7: "Summer", 8: "Summer"}.get(m, "Fall")


def save(fig, name):
    fig.tight_layout()
    fig.savefig(FIG / name, bbox_inches="tight")
    plt.close(fig)
    log(f"  saved figures/{name}")


# ---------------------------------------------------------------- load
raw = pd.read_csv(DATA)
raw["time"] = pd.to_datetime(raw["time"])
log(f"rows: {len(raw)}, from {raw.time.min()} to {raw.time.max()}")

# ---------------------------------------------------------------- 1. data quality
log("\n== 1. Data quality ==")
dup_mask = raw.duplicated("time", keep=False)
dups = raw[dup_mask]
log(f"duplicate timestamps (rows involved): {len(dups)}; unique dup times: {dups.time.nunique()}")
if len(dups):
    log(dups.to_string(index=False))

full = pd.date_range(raw.time.min().floor("D"), raw.time.max().floor("D") + pd.Timedelta(hours=23), freq="h")
missing = full.difference(pd.DatetimeIndex(raw.time.unique()))
# Spring-forward hour (2nd Sunday of March) does not exist in Mountain time; in this file it shows up as hour-start 01:00 (AESO hour-ending 02)
dst_spring = [t for t in missing if t.month == 3 and t.hour in (1, 2) and t.day_of_week == 6 and 8 <= t.day <= 14]
log(f"expected hours (naive clock): {len(full)}; missing: {len(missing)} "
    f"(of which {len(dst_spring)} are DST spring-forward hours that do not exist; fall-back days have 24 rows, so the repeated hour was already collapsed upstream)")
real_missing = missing.difference(pd.DatetimeIndex(dst_spring))
log(f"genuinely missing hours: {len(real_missing)}")

# gap runs
gaps = []
if len(real_missing):
    s = pd.Series(real_missing)
    grp = (s.diff() != pd.Timedelta(hours=1)).cumsum()
    for _, g in s.groupby(grp):
        gaps.append((g.iloc[0], g.iloc[-1], len(g)))
long_gaps = [g for g in gaps if g[2] > 3]
log(f"gap runs: {len(gaps)}; runs longer than 3 h: {len(long_gaps)}")
for a, b, n in gaps:
    log(f"  {a} -> {b}  ({n} h)")
log(f"price NaN: {raw.price.isna().sum()}, demand NaN: {raw.demand_mw.isna().sum()}")

# Clean frame: average DST duplicates into one hour (keeps the analysis on a 24-hour clock)
df = raw.groupby("time", as_index=False).mean()
df["date"] = df.time.dt.date
df["hour"] = df.time.dt.hour
df["month"] = df.time.dt.month
df["season"] = df.month.map(season)
p = df.price

# ---------------------------------------------------------------- 2. hourly profile by season
log("\n== 2. Average price by hour, by season ==")
prof = df.pivot_table(index="hour", columns="season", values="price", aggfunc="mean")[SEASON_ORDER]
med = df.pivot_table(index="hour", columns="season", values="price", aggfunc="median")[SEASON_ORDER]
log(prof.round(1).to_string())
fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharex=True)
for s in SEASON_ORDER:
    axes[0].plot(prof.index, prof[s], color=SEASON_COLORS[s], lw=2, label=s)
    axes[1].plot(med.index, med[s], color=SEASON_COLORS[s], lw=2, label=s)
axes[0].set_title("Mean pool price by hour of day")
axes[1].set_title("Median pool price by hour of day (less spike-driven)")
for ax in axes:
    ax.set_xlabel("Hour of day (Mountain time, hour start)")
    ax.set_ylabel("Price (CAD/MWh)")
    ax.set_xticks(range(0, 24, 3))
    ax.set_ylim(bottom=0)
axes[0].legend(title="Season", ncol=2)
fig.text(0.01, -0.02, "Winter = Dec-Feb, Spring = Mar-May, Summer = Jun-Aug, Fall = Sep-Nov. Data 2025-01-01 to 2026-12-08.",
         color=INK2, fontsize=8)
save(fig, "01_hourly_profile_by_season.png")

# ---------------------------------------------------------------- 3. distribution
log("\n== 3. Distribution ==")
n = len(p)
share = {
    "== 0": (p <= 0.0).mean(), "< 5": (p < 5).mean(),
    "> 100": (p > 100).mean(), "> 500": (p > 500).mean(), ">= 999": (p >= 999).mean(),
}
for k, v in share.items():
    log(f"  share price {k}: {v*100:.2f}%  ({int(round(v*n))} h)")
log(f"  mean {p.mean():.2f}, median {p.median():.2f}, p90 {p.quantile(.9):.2f}, p99 {p.quantile(.99):.2f}, max {p.max():.2f}")
top1 = p.sort_values(ascending=False)
k1 = int(np.ceil(0.01 * n))
rev_share = top1.iloc[:k1].sum() / p.sum()
log(f"  top 1% of hours ({k1} h) account for {rev_share*100:.1f}% of the sum of prices")

fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
ax = axes[0]
bins = np.arange(0, 1025, 25)
ax.hist(p, bins=bins, color=BLUE, edgecolor="white", linewidth=0.8)
ax.set_yscale("log")
ax.set_title("Histogram of hourly prices (log count)")
ax.set_xlabel("Price (CAD/MWh), 25-wide bins")
ax.set_ylabel("Number of hours (log scale)")
ax = axes[1]
dur = np.sort(p.values)[::-1]
pct = np.arange(1, n + 1) / n * 100
ax.plot(pct, dur, color=BLUE, lw=2)
ax.set_yscale("symlog", linthresh=10)
ax.set_yticks([0, 5, 10, 25, 50, 100, 250, 500, 1000])
ax.set_yticklabels(["0", "5", "10", "25", "50", "100", "250", "500", "1000"])
ax.set_title("Price-duration curve")
ax.set_xlabel("% of hours price is at or above level")
ax.set_ylabel("Price (CAD/MWh, symlog)")
for thr in (100, 500):
    x = (p > thr).mean() * 100
    ax.axhline(thr, color=INK2, lw=0.8, ls="--")
    ax.annotate(f"> {thr}: {x:.1f}% of hours", (x, thr), xytext=(8, 6), textcoords="offset points",
                color=INK, fontsize=9)
x0 = (p > 0).mean() * 100
ax.annotate(f"price = 0 in {share['== 0']*100:.1f}% of hours", (x0, 0), xytext=(-150, 18),
            textcoords="offset points", color=INK, fontsize=9, arrowprops=dict(arrowstyle="-", color=INK2))
save(fig, "02_price_distribution.png")

# ---------------------------------------------------------------- 4. daily spread
log("\n== 4. Daily spread ==")


def day_stats(g):
    v = np.sort(g.price.values)
    return pd.Series({
        "n": len(v), "pmin": v[0], "pmax": v[-1],
        "maxmin": v[-1] - v[0],
        "top2_bot2": v[-2:].mean() - v[:2].mean(),
        "hour_max": g.loc[g.price.idxmax(), "hour"], "hour_min": g.loc[g.price.idxmin(), "hour"],
    })


daily = df.groupby("date").apply(day_stats, include_groups=False)
daily.index = pd.to_datetime(daily.index)
log(f"days: {len(daily)}; days with <22 hours: {(daily.n < 22).sum()}")
log(f"  mean daily max-min: {daily.maxmin.mean():.1f}, median {daily.maxmin.median():.1f}")
log(f"  mean top2-bot2: {daily.top2_bot2.mean():.1f}, median {daily.top2_bot2.median():.1f}")
for thr in (50, 100, 500):
    log(f"  share of days top2-bot2 > {thr}: {(daily.top2_bot2 > thr).mean()*100:.1f}%")
# how much of total spread value comes from the best days
sd = daily.top2_bot2.sort_values(ascending=False)
k10 = int(np.ceil(0.1 * len(sd)))
log(f"  top 10% of days ({k10}) give {sd.iloc[:k10].sum()/sd.sum()*100:.1f}% of summed top2-bot2 spread")

monthly = daily.resample("MS")[["maxmin", "top2_bot2"]].mean()
monthly_med = daily.resample("MS")["top2_bot2"].median()
log("monthly mean spread:")
log(pd.concat([monthly, monthly_med.rename("top2_bot2_median")], axis=1).round(1).to_string())

top10 = daily.sort_values("top2_bot2", ascending=False).head(10)
log("top 10 days by top2-bot2:")
log(top10[["pmin", "pmax", "maxmin", "top2_bot2", "hour_min", "hour_max"]].round(1).to_string())

fig, axes = plt.subplots(1, 2, figsize=(13, 4.8), gridspec_kw={"width_ratios": [1.5, 1]})
ax = axes[0]
x = np.arange(len(monthly))
w = 0.38
ax.bar(x - w / 2 - 0.01, monthly.maxmin, w, color=BLUE, label="Max - min")
ax.bar(x + w / 2 + 0.01, monthly.top2_bot2, w, color=ORANGE, label="Top-2 avg - bottom-2 avg")
ax.plot(x + w / 2, monthly_med.values, color=INK, lw=0, marker="o", ms=4, label="Top-2 - bottom-2, monthly median")
ax.set_xticks(x)
ax.set_xticklabels([d.strftime("%y-%m") for d in monthly.index], rotation=90, fontsize=8)
ax.set_ylabel("Average daily spread (CAD/MWh)")
ax.set_title("Monthly average of daily price spread (2026-12 = 8 days only)")
ax.set_ylim(0, monthly.maxmin.max() * 1.35)
ax.legend(loc="upper right", ncol=1)
ax = axes[1]
ax.barh(range(10)[::-1], top10.top2_bot2, color=ORANGE, height=0.65)
ax.set_yticks(range(10)[::-1])
ax.set_yticklabels([d.strftime("%Y-%m-%d (%a)") for d in top10.index], fontsize=9)
for i, v in zip(range(10)[::-1], top10.top2_bot2):
    ax.text(v + 10, i, f"{v:.0f}", va="center", fontsize=8, color=INK)
ax.set_xlim(0, top10.top2_bot2.max() * 1.15)
ax.set_xlabel("Top-2 avg - bottom-2 avg (CAD/MWh)")
ax.set_title("Top 10 days by 2-hour spread")
ax.grid(axis="y", visible=False)
fig.text(0.01, -0.03, "Spread = what an idealised 2-hour battery could capture per MW per hour of discharge, "
         "ignoring losses and charge-before-discharge order.", color=INK2, fontsize=8)
save(fig, "03_daily_spread.png")

# ---------------------------------------------------------------- 5. demand vs price
log("\n== 5. Demand vs price ==")
corr_p = df[["demand_mw", "price"]].corr().iloc[0, 1]
corr_s = df[["demand_mw", "price"]].corr(method="spearman").iloc[0, 1]
log(f"  Pearson r {corr_p:.3f}, Spearman rho {corr_s:.3f}")
edges = np.arange(np.floor(df.demand_mw.min() / 250) * 250, df.demand_mw.max() + 250, 250)
df["dbin"] = pd.cut(df.demand_mw, edges)
binned = df.groupby("dbin", observed=True).agg(
    mid=("demand_mw", "mean"), mean=("price", "mean"), median=("price", "median"),
    p_spike=("price", lambda s: (s > 500).mean()), n=("price", "size"))
binned = binned[binned.n >= 20]
log(binned.round(2).to_string())

fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
ax = axes[0]
ax.scatter(df.demand_mw, df.price, s=3, alpha=0.15, color=BLUE, linewidths=0)
ax.set_title("Hourly price vs Alberta demand")
ax.set_xlabel("Demand (MW)")
ax.set_ylabel("Price (CAD/MWh)")
ax.text(0.02, 0.95, f"Spearman rho = {corr_s:.2f}", transform=ax.transAxes, color=INK, va="top")
ax = axes[1]
ax.plot(binned.mid, binned["mean"], color=BLUE, lw=2, marker="o", ms=5, label="Mean price")
ax.plot(binned.mid, binned["median"], color=ORANGE, lw=2, marker="o", ms=5, label="Median price")
ax.set_title("Binned price by demand (250 MW bins, n >= 20)")
ax.set_xlabel("Demand (MW)")
ax.set_ylabel("Price (CAD/MWh)")
ax.set_ylim(bottom=0)
ax.legend(loc="upper left")
save(fig, "04_demand_vs_price.png")

# ---------------------------------------------------------------- 6. when do $0 and spike hours happen
log("\n== 6. Zero-price and spike timing ==")
df["zero"] = df.price <= 0.0
df["spike"] = df.price > 500
zh = df.groupby("hour").zero.mean() * 100
sh = df.groupby("hour").spike.mean() * 100
zm = df.groupby("month").zero.mean() * 100
sm = df.groupby("month").spike.mean() * 100
log("zero share by hour (%): " + ", ".join(f"{h}:{v:.1f}" for h, v in zh.items()))
log("spike>500 share by hour (%): " + ", ".join(f"{h}:{v:.1f}" for h, v in sh.items()))
log("zero share by month (%): " + ", ".join(f"{m}:{v:.1f}" for m, v in zm.items()))
log("spike share by month (%): " + ", ".join(f"{m}:{v:.1f}" for m, v in sm.items()))
zyear = df.groupby(df.time.dt.year).zero.mean() * 100
log("zero share by year (%): " + zyear.round(2).to_string().replace("\n", "; "))
heat = df.pivot_table(index="month", columns="hour", values="zero", aggfunc="mean") * 100
# where max/min hour lands on a typical day
log("hour of daily min (top 5): " + daily.hour_min.value_counts().head(5).to_string().replace("\n", "; "))
log("hour of daily max (top 5): " + daily.hour_max.value_counts().head(5).to_string().replace("\n", "; "))

fig, axes = plt.subplots(1, 2, figsize=(13, 4.6), gridspec_kw={"width_ratios": [1, 1.2]})
ax = axes[0]
hrs = np.arange(24)
ax.bar(hrs - 0.2, zh.reindex(hrs, fill_value=0), 0.38, color=AQUA, label="Price = 0")
ax.bar(hrs + 0.2, sh.reindex(hrs, fill_value=0), 0.38, color=ORANGE, label="Price > 500")
ax.set_xticks(range(0, 24, 3))
ax.set_xlabel("Hour of day (Mountain time)")
ax.set_ylabel("% of hours")
ax.set_title("When do zero-price and spike hours occur?")
ax.legend()
ax = axes[1]
im = ax.imshow(heat.values, aspect="auto", cmap="Blues", origin="upper")
ax.set_yticks(range(len(heat.index)))
ax.set_yticklabels(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][: len(heat.index)])
ax.set_xticks(range(0, 24, 3))
ax.set_xlabel("Hour of day")
ax.set_title("% of hours at price = 0, by month and hour")
ax.grid(False)
cb = fig.colorbar(im, ax=ax)
cb.set_label("% of hours at 0", color=INK2)
save(fig, "05_zero_and_spike_timing.png")

(ROOT / "analysis" / "eda_stats.txt").write_text("\n".join(out_lines) + "\n")
print("\nwrote analysis/eda_stats.txt")
