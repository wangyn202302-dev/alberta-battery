"""Cross-market comparison of the series fetched by fetch_markets.py.

Outputs (data/markets/):
  summary.csv             per-market price statistics + perfect-foresight 2-h battery value
  battery_daily.csv       per-market, per-local-day LP profit (CAD)
  correlations.csv        Alberta power vs gas (daily/monthly) + BC proxy vs Mid-C check
  price_duration.png      price duration curves (CAD/MWh), Canada vs US panels
  battery_value.png       battery value per MW-year by market (CAD)

Currency: USD prices are converted to CAD with the Bank of Canada daily
FXUSDCAD rate (forward-filled over weekends/holidays; for dates after the last
published rate the last value is carried).  Statistics are reported both in
the market's own currency and in CAD; the battery LP runs on CAD prices so the
degradation cost (config.DEGRADATION_PER_MWH, CAD) is comparable.

Battery: src/config.py parameters (10 MW / 20 MWh, eta_c = eta_d = 0.92,
$2/MWh wear), solved day by day with src/battery_lp.solve_day, starting and
ending each local day at SOC_START (50 %).  Only days with a complete set of
hourly prices (23/24/25 h incl. DST days, at most 2 missing hours linearly
interpolated) are solved; annual value = mean daily profit x 365 / POWER_MW.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import config  # noqa: E402
from battery_lp import solve_day  # noqa: E402

M = ROOT / "data" / "markets"

MARKETS = [  # region file, display label, country, kind
    ("alberta", "Alberta (AESO pool)", "CA", "market"),
    ("ontario", "Ontario (IESO HOEP/DA-OZP)", "CA", "market (gappy)"),
    ("bc", "BC proxy (CAISO WEIM BCHA)", "CA", "proxy"),
    ("quebec", "Québec proxy (NYISO HQ bus)", "CA", "proxy"),
    ("quebec_isone_hq", "Québec proxy (ISO-NE HQ Ph.II)", "CA", "proxy"),
    ("ercot", "ERCOT HB_HOUSTON", "US", "market"),
    ("caiso", "CAISO SP15", "US", "market"),
    ("nyiso", "NYISO Zone J (NYC)", "US", "market"),
    ("isone", "ISO-NE Internal Hub", "US", "market"),
    ("miso", "MISO Indiana Hub", "US", "market"),
    ("ontario_nyiso_proxy", "NYISO 'O H' bus (Ontario border)", "US", "proxy"),
]


def load_fx() -> pd.Series:
    c = pd.read_csv(M / "commodities.csv", parse_dates=["date"])
    fx = c[c.series == "USDCAD"].set_index("date")["value"].sort_index()
    idx = pd.date_range("2024-12-25", pd.Timestamp.today().normalize() + pd.Timedelta(days=3))
    return fx.reindex(idx).ffill().bfill()


def load_market(region: str, fx: pd.Series) -> pd.DataFrame | None:
    f = M / f"{region}.csv"
    if not f.exists():
        return None
    d = pd.read_csv(f)
    tz = d["tz"].iloc[0]
    d["utc"] = pd.to_datetime(d["time_utc"], utc=True)
    d["local"] = d["utc"].dt.tz_convert(tz)
    d["day"] = d["local"].dt.tz_localize(None).dt.normalize()
    rate = fx.reindex(d["day"]).to_numpy()
    d["price_cad"] = np.where(d["currency"] == "USD", d["price"] * rate, d["price"])
    return d


def battery_days(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for day, g in d.groupby("day"):
        tz = g["local"].iloc[0].tz
        start = pd.Timestamp(day).tz_localize(tz)
        end = (pd.Timestamp(day) + pd.Timedelta(days=1)).tz_localize(tz, ambiguous=False,
                                                                    nonexistent="shift_forward")
        hours = pd.date_range(start.tz_convert("UTC"), end.tz_convert("UTC"), freq="h", inclusive="left")
        s = g.set_index("utc")["price_cad"].reindex(hours)
        if s.isna().sum() > 2 or s.notna().sum() < 20:
            continue
        p = s.interpolate(limit_direction="both").to_numpy()
        r = solve_day(p, config.SOC_START, config.SOC_START, config)
        if r["success"]:
            rows.append({"day": day.date(), "hours": len(p), "profit_cad": r["profit"],
                         "discharged_mwh": float(np.sum(r["discharge"]))})
    return pd.DataFrame(rows)


def main():
    fx = load_fx()
    summary, daily_all, curves = [], [], {}
    for region, label, country, kind in MARKETS:
        d = load_market(region, fx)
        if d is None or d.empty:
            print("skip", region)
            continue
        cur = d["currency"].iloc[0]
        p, pc = d["price"], d["price_cad"]
        spread = d.groupby("day")["price_cad"].agg(lambda s: s.max() - s.min() if len(s) >= 20 else np.nan)
        b = battery_days(d)
        b.insert(0, "region", region)
        daily_all.append(b)
        n_days = len(b)
        ann = b["profit_cad"].mean() * 365 / config.POWER_MW if n_days else np.nan
        summary.append({
            "region": region, "label": label, "country": country, "kind": kind,
            "node": d["node"].iloc[0], "product": d["product"].iloc[0], "currency": cur,
            "first_utc": d["time_utc"].min(), "last_utc": d["time_utc"].max(), "hours": len(d),
            "mean_local": round(p.mean(), 2), "std_local": round(p.std(), 2),
            "mean_cad": round(pc.mean(), 2), "std_cad": round(pc.std(), 2),
            "pct_negative_hours": round(100 * (p < 0).mean(), 2),
            "p99_cad": round(pc.quantile(0.99), 2), "max_cad": round(pc.max(), 2),
            "avg_daily_spread_cad": round(spread.mean(), 2),
            "battery_days_solved": n_days,
            "battery_cad_per_mw_year": round(ann, 0),
            "battery_cad_per_mw_day": round(b["profit_cad"].mean() / config.POWER_MW, 2) if n_days else np.nan,
            "top10pct_days_share_of_profit": round(
                b["profit_cad"].nlargest(max(1, n_days // 10)).sum() / b["profit_cad"].sum(), 3)
            if n_days else np.nan,
        })
        curves[region] = (label, country, np.sort(pc.to_numpy())[::-1])
        print(f"{label:38s} hours={len(d):6d} mean={pc.mean():7.2f} CAD  "
              f"battery={ann:9.0f} CAD/MW-yr  days={n_days}")
    s = pd.DataFrame(summary).sort_values("battery_cad_per_mw_year", ascending=False)
    s.to_csv(M / "summary.csv", index=False)
    pd.concat(daily_all).to_csv(M / "battery_daily.csv", index=False)
    gas_corr(fx)
    plots(s, curves)


def gas_corr(fx: pd.Series):
    c = pd.read_csv(M / "commodities.csv", parse_dates=["date"])
    ab = load_market("alberta", fx)
    daily = ab.groupby("day")["price"].mean().rename("ab_power_cad")
    hh = c[c.series == "HenryHub_spot"].set_index("date")["value"].rename("henryhub_usd")
    j = pd.concat([daily, hh], axis=1).dropna()
    rows = [{"pair": "Alberta daily avg pool price vs Henry Hub daily spot", "freq": "daily",
             "n": len(j), "pearson": round(j.corr().iloc[0, 1], 3),
             "spearman": round(j.corr("spearman").iloc[0, 1], 3)}]
    # monthly: Alberta gas reference price (AECO-linked, CAD/GJ) + HH monthly average
    mon = daily.resample("MS").mean()
    agas = c[c.series == "AB_gas_ref_monthly"].set_index("date")["value"].rename("ab_gas_ref_cad_gj")
    hhm = hh.resample("MS").mean()
    jm = pd.concat([mon, agas, hhm], axis=1).dropna()
    for col, name in [("ab_gas_ref_cad_gj", "Alberta gas reference price (monthly, AECO-linked)"),
                      ("henryhub_usd", "Henry Hub (monthly avg)")]:
        rows.append({"pair": f"Alberta monthly avg pool price vs {name}", "freq": "monthly",
                     "n": len(jm), "pearson": round(jm[["ab_power_cad", col]].corr().iloc[0, 1], 3),
                     "spearman": round(jm[["ab_power_cad", col]].corr("spearman").iloc[0, 1], 3)})
    # proxy sanity check: BC WEIM price (weekday HE7-22 avg, USD) vs ICE Mid-C on-peak daily index
    bc = load_market("bc", fx)
    ice_f = M / "ice_hubs_daily.csv"
    if bc is not None and ice_f.exists():
        ice = pd.read_csv(ice_f, parse_dates=["delivery_date"])
        midc = ice[ice.hub == "Mid C Peak"].groupby("delivery_date")["wtd_avg_usd_mwh"].mean()
        he = bc["local"].dt.hour + 1
        pk = bc[(he >= 7) & (he <= 22) & (bc["local"].dt.dayofweek < 6)]
        bcpk = pk.groupby("day")["price"].mean().rename("bc_onpeak")
        jj = pd.concat([bcpk, midc.rename("midc")], axis=1).dropna()
        rows.append({"pair": "BC WEIM ELAP on-peak avg (USD) vs ICE Mid-C on-peak index (USD) [proxy check]",
                     "freq": "daily", "n": len(jj), "pearson": round(jj.corr().iloc[0, 1], 3),
                     "spearman": round(jj.corr("spearman").iloc[0, 1], 3)})
    out = pd.DataFrame(rows)
    out.to_csv(M / "correlations.csv", index=False)
    print(out.to_string(index=False))


def plots(s: pd.DataFrame, curves: dict):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    pal = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
    ink, ink2, grid = "#191919", "#666666", "#e6e6e6"
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": grid, "axes.labelcolor": ink2,
                         "xtick.color": ink2, "ytick.color": ink2})

    # --- price duration curves, two panels, shared y-axis (symlog for spikes/negatives)
    groups = {"Canada (markets + proxies)": ["alberta", "ontario", "bc", "quebec"],
              "United States": ["ercot", "caiso", "nyiso", "isone", "miso"]}
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True)
    for ax, (title, regs) in zip(axes, groups.items()):
        for k, r in enumerate([r for r in regs if r in curves]):
            label, _, y = curves[r]
            x = np.linspace(0, 100, len(y))
            ax.plot(x, y, lw=2, color=pal[k], label=label)
        ax.set_yscale("symlog", linthresh=100)
        ax.set_title(title, color=ink, loc="left", fontsize=11)
        ax.set_xlabel("% of hours price is at or above")
        ax.grid(True, color=grid, lw=0.8)
        ax.axhline(0, color=ink2, lw=0.8)
        ax.legend(frameon=False, fontsize=9, loc="upper right")
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    axes[0].set_ylabel("Price, CAD/MWh (symlog: linear within ±100)")
    fig.suptitle("Hourly price duration curves, 2025-01-01 → latest (USD converted at BoC daily rate)",
                 x=0.01, ha="left", color=ink, fontsize=12)
    fig.tight_layout()
    fig.savefig(M / "price_duration.png", dpi=150)
    plt.close(fig)

    # --- battery value bars (single series -> one colour, direct value labels)
    t = s.dropna(subset=["battery_cad_per_mw_year"]).sort_values("battery_cad_per_mw_year")
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(t) + 1.4))
    cols = [pal[0] if k == "market" else "#9cc3ef" for k in t["kind"]]
    bars = ax.barh(t["label"], t["battery_cad_per_mw_year"] / 1000, color=cols, height=0.62)
    for b_, v, n in zip(bars, t["battery_cad_per_mw_year"], t["battery_days_solved"]):
        ax.text(b_.get_width() + 1, b_.get_y() + b_.get_height() / 2,
                f"{v/1000:,.0f}k  ({n} d)", va="center", fontsize=9, color=ink)
    ax.set_xlabel("Perfect-foresight arbitrage value, thousand CAD per MW per year")
    ax.set_title("2-hour battery (10 MW / 20 MWh, 85 % RT): value by market\n"
                 "dark = real wholesale market, light = proxy or gappy series; (n) = days solved",
                 loc="left", color=ink, fontsize=11)
    ax.grid(True, axis="x", color=grid, lw=0.8)
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    fig.tight_layout()
    fig.savefig(M / "battery_value.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
