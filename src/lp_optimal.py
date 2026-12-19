"""Perfect-foresight upper bound for the Alberta battery.

Run from the project root:   .venv/bin/python src/lp_optimal.py

1. Load hourly pool prices, put them on a full hourly grid, forward-fill
   gaps of <= 3 hours, and drop days that still have missing hours.
2. Solve each calendar day independently (start and end at SOC_START).
3. Solve all of 2025 as one LP to measure the value of cross-day flexibility.
4. Sanity checks, CSV outputs and figures in results/lp/.
"""
from __future__ import annotations

import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config as cfg                      # noqa: E402
from battery_lp import solve_day          # noqa: E402

OUT = "results/lp"
TOL = 1e-6


# ---------------------------------------------------------------- data
def load_prices() -> tuple[pd.DataFrame, dict]:
    raw = pd.read_csv(cfg.PRICE_FILE, parse_dates=["time"])
    raw = raw.drop_duplicates("time").set_index("time").sort_index()
    grid = pd.date_range(raw.index.min().normalize(),
                         raw.index.max().normalize() + pd.Timedelta(hours=23), freq="h")
    df = raw.reindex(grid)
    n_missing = int(df["price"].isna().sum())
    df["price"] = df["price"].ffill(limit=3)
    # ffill(limit=3) would also fill the first 3 hours of a longer gap; undo that
    isna = raw["price"].reindex(grid).isna()
    run_id = (~isna).cumsum()
    run_len = isna.groupby(run_id).transform("sum")
    df.loc[isna & (run_len > 3), "price"] = np.nan
    n_filled = int((isna & (run_len <= 3)).sum())

    df["date"] = df.index.date
    bad_days = df.groupby("date")["price"].apply(lambda s: s.isna().any())
    dropped = sorted(bad_days[bad_days].index)
    df = df[~df["date"].isin(dropped)]
    info = {"missing_hours": n_missing, "filled_hours": n_filled,
            "dropped_days": dropped, "n_days": df["date"].nunique()}
    return df, info


# ---------------------------------------------------------------- daily LPs
def solve_all_days(df: pd.DataFrame):
    rows, schedules = [], {}
    for date, g in df.groupby("date"):
        r = solve_day(g["price"].to_numpy(), cfg.SOC_START, cfg.SOC_START, cfg)
        if not r["success"]:
            raise RuntimeError(f"LP failed on {date}: {r['status']}")
        e_dis = float(r["discharge"].sum())
        profit = 0.0 if abs(r["profit"]) < 1e-7 else r["profit"]   # drop solver -0.0 noise
        rows.append({"date": pd.Timestamp(date), "profit": profit,
                     "energy_discharged_mwh": e_dis,
                     "cycles": e_dis / cfg.ENERGY_MWH})
        schedules[date] = pd.DataFrame({
            "time": g.index, "price": g["price"].to_numpy(),
            "charge_mw": r["charge"], "discharge_mw": r["discharge"],
            "soc_mwh": r["soc"]})
    return pd.DataFrame(rows), schedules


# ---------------------------------------------------------------- checks
def tiny_example():
    p = np.array([0.0, 100.0, 0.0, 100.0])
    r = solve_day(p, cfg.SOC_START, cfg.SOC_START, cfg)
    # Charge 10 MW in hours 1 and 3 -> 2*10*eta_c stored; all of it comes back
    # out as 20*eta_c*eta_d MWh sold at 100, minus 2 $/MWh wear.
    sold = 2 * cfg.POWER_MW * cfg.ETA_CHARGE * cfg.ETA_DISCHARGE
    expected = (100 - cfg.DEGRADATION_PER_MWH) * sold
    print(f"  tiny example prices {p.tolist()}: LP profit {r['profit']:.3f}, "
          f"hand answer {expected:.3f} -> {'OK' if abs(r['profit']-expected)<1e-4 else 'MISMATCH'}")
    print(f"    charge {np.round(r['charge'],3)}  discharge {np.round(r['discharge'],3)}  "
          f"soc {np.round(r['soc'],3)}")
    return abs(r["profit"] - expected) < 1e-4


def sanity_checks(daily, schedules):
    print("\nSanity checks")
    ok_tiny = tiny_example()
    sch = pd.concat(schedules.values(), ignore_index=True)
    soc_ok = (sch["soc_mwh"].min() >= cfg.SOC_MIN - TOL) and (sch["soc_mwh"].max() <= cfg.SOC_MAX + TOL)
    print(f"  SOC range {sch['soc_mwh'].min():.4f} .. {sch['soc_mwh'].max():.4f} MWh "
          f"(bounds {cfg.SOC_MIN}..{cfg.SOC_MAX}) -> {'OK' if soc_ok else 'VIOLATION'}")
    end_err = max(abs(s['soc_mwh'].iloc[-1] - cfg.SOC_START) for s in schedules.values())
    print(f"  max |end-of-day SOC - SOC_START| = {end_err:.2e}")
    neg = int((daily["profit"] < -TOL).sum())
    print(f"  days with negative profit: {neg} (min daily profit {daily['profit'].min():.2f})")
    simult = float(np.minimum(sch["charge_mw"], sch["discharge_mw"]).max())
    print(f"  max simultaneous charge&discharge: {simult:.2e} MW")
    w_c = np.average(sch["price"], weights=sch["charge_mw"])
    w_d = np.average(sch["price"], weights=sch["discharge_mw"])
    # where do charging MWh fall in each day's price ranking?
    sch["date"] = sch["time"].dt.date
    sch["pct_rank"] = sch.groupby("date")["price"].rank(pct=True)
    share_low = sch.loc[sch["pct_rank"] <= 0.5, "charge_mw"].sum() / sch["charge_mw"].sum()
    print(f"  avg price when charging {w_c:.2f} vs discharging {w_d:.2f} vs overall {sch['price'].mean():.2f} $/MWh")
    print(f"  share of charged MWh in the cheaper half of each day's hours: {share_low:.1%}")
    return ok_tiny and soc_ok and neg == 0


# ---------------------------------------------------------------- figures
def plot_monthly(daily):
    m = daily.set_index("date")["profit"].resample("MS").sum()
    fig, ax = plt.subplots(figsize=(11, 4.5))
    colors = ["#3b6ea5" if d.year == 2025 else "#d08c2f" for d in m.index]
    ax.bar(m.index.strftime("%Y-%m"), m.values / 1000, color=colors)
    ax.set_ylabel("Profit (thousand CAD)")
    ax.set_title("Perfect-foresight daily LP: monthly profit, 10 MW / 20 MWh battery\n"
                 "(blue = 2025, orange = 2026 YTD; 2026-12 has only 8 days; months with dropped days slightly understated)")
    ax.tick_params(axis="x", rotation=60)
    ax.grid(axis="y", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(f"{OUT}/monthly_profit.png", dpi=150)
    plt.close(fig)


def plot_day(s: pd.DataFrame, title: str, fname: str):
    h = np.arange(len(s))
    fig, axes = plt.subplots(3, 1, figsize=(9, 7.5), sharex=True)
    axes[0].step(h, s["price"], where="post", color="#333")
    axes[0].set_ylabel("Price ($/MWh)")
    axes[1].bar(h + 0.5, -s["charge_mw"], width=0.8, color="#3b6ea5", label="charge")
    axes[1].bar(h + 0.5, s["discharge_mw"], width=0.8, color="#c0504d", label="discharge")
    axes[1].axhline(0, color="#999", lw=0.8)
    axes[1].set_ylabel("Power (MW)\n(- charge, + discharge)")
    axes[1].legend(loc="upper left", frameon=False)
    soc = np.concatenate([[cfg.SOC_START], s["soc_mwh"].to_numpy()])
    axes[2].plot(np.arange(len(soc)), soc, marker="o", ms=3, color="#2e7d32")
    axes[2].set_ylim(cfg.SOC_MIN - 0.5, cfg.SOC_MAX + 0.5)
    axes[2].set_ylabel("State of charge (MWh)")
    axes[2].set_xlabel("Hour of day")
    axes[2].set_xticks(range(0, 25, 3))
    for ax in axes:
        ax.grid(alpha=0.3)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_title(title)
    fig.tight_layout()
    fig.savefig(f"{OUT}/{fname}", dpi=150)
    plt.close(fig)


# ---------------------------------------------------------------- main
def main():
    os.makedirs(OUT, exist_ok=True)
    df, info = load_prices()
    print(f"Data: {info['missing_hours']} missing hours, {info['filled_hours']} forward-filled "
          f"(gaps <= 3 h), {len(info['dropped_days'])} days dropped, {info['n_days']} days kept")
    print("  dropped days:", ", ".join(str(d) for d in info["dropped_days"]))

    daily, schedules = solve_all_days(df)
    daily.to_csv(f"{OUT}/daily_profit.csv", index=False, float_format="%.4f")

    ok = sanity_checks(daily, schedules)
    print(f"  ALL CHECKS {'PASSED' if ok else 'FAILED'}")

    # pick interesting days
    d25 = daily[daily["date"].dt.year == 2025]
    med = d25["profit"].median()
    typical = d25.iloc[(d25["profit"] - med).abs().argmin()]["date"].date()
    spike = daily.loc[daily["profit"].idxmax(), "date"].date()
    worst = daily.loc[daily["profit"].idxmin(), "date"].date()
    d26 = daily[daily["date"].dt.year == 2026]
    spike26 = d26.loc[d26["profit"].idxmax(), "date"].date()
    picks = {"typical_2025_median": typical, "spike_max_profit": spike,
             "lowest_profit": worst, "spike_2026_max": spike26}
    samp = []
    for label, d in picks.items():
        s = schedules[d].copy()
        s.insert(0, "label", label)
        samp.append(s)
    pd.concat(samp).to_csv(f"{OUT}/dispatch_sample.csv", index=False, float_format="%.4f")
    prof = daily.set_index("date")["profit"]
    plot_day(schedules[typical], f"Typical day {typical} (profit {prof[pd.Timestamp(typical)]:,.0f} CAD)",
             "day_typical.png")
    plot_day(schedules[spike], f"Spike day {spike} (profit {prof[pd.Timestamp(spike)]:,.0f} CAD)",
             "day_spike.png")
    plot_monthly(daily)

    # ---- yearly summaries
    print("\nResults")
    for yr in (2025, 2026):
        y = daily[daily["date"].dt.year == yr]
        tot = y["profit"].sum()
        ann = tot / len(y) * 365
        top10 = y["profit"].nlargest(10).sum() / tot
        print(f"  {yr}: {len(y)} days, total {tot:,.0f} CAD, per MW {tot/cfg.POWER_MW:,.0f}, "
              f"annualised per MW-yr {ann/cfg.POWER_MW:,.0f}; top-10-day share {top10:.1%}; "
              f"avg cycles/day {y['cycles'].mean():.2f}")
    m = daily.set_index("date")["profit"].resample("MS").sum()
    print("  best months:", ", ".join(f"{i:%Y-%m} {v:,.0f}" for i, v in m.nlargest(3).items()))
    full = m[m.index < daily["date"].max().to_period("M").to_timestamp()]  # last month is partial
    print("  worst full months:", ", ".join(f"{i:%Y-%m} {v:,.0f}" for i, v in full.nsmallest(3).items()))
    print(f"  partial last month {m.index[-1]:%Y-%m}: {m.iloc[-1]:,.0f}")
    print("  picked days:", picks)

    # ---- one LP for all of 2025 (kept days concatenated)
    p25 = df.loc[df.index.year == 2025, "price"].to_numpy()
    r = solve_day(p25, cfg.SOC_START, cfg.SOC_START, cfg)
    daily_sum = d25["profit"].sum()
    print(f"\n2025 full-year LP ({len(p25)} h, status {r['status']}): {r['profit']:,.0f} CAD "
          f"vs sum of daily LPs {daily_sum:,.0f} CAD -> +{r['profit']-daily_sum:,.0f} "
          f"({r['profit']/daily_sum-1:.1%}); discharged {r['discharge'].sum():,.0f} MWh "
          f"vs {d25['energy_discharged_mwh'].sum():,.0f} MWh")
    pd.DataFrame({"time": df.index[df.index.year == 2025], "price": p25,
                  "charge_mw": r["charge"], "discharge_mw": r["discharge"],
                  "soc_mwh": r["soc"]}).to_csv(f"{OUT}/year2025_dispatch.csv", index=False,
                                               float_format="%.4f")


if __name__ == "__main__":
    main()
