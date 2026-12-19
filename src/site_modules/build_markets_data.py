"""Build data/markets.json for the website's North-America markets section.

Reads data/markets/*.csv (made by src/markets/fetch_markets.py + compare.py) and writes a
small JSON: summary table, price-duration curves, average daily shapes, monthly battery
value, fuel prices vs Alberta power. All prices converted to CAD with Bank of Canada daily FX.

    .venv/bin/python src/site_modules/build_markets_data.py
"""
import json
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MK = os.path.join(ROOT, "data", "markets")
OUT = os.path.join(ROOT, "src", "site_modules", "data", "markets.json")

NAMES = {  # region -> (en, zh)
    "alberta": ("Alberta (AESO)", "阿尔伯塔（AESO）"),
    "miso": ("MISO · Indiana Hub", "MISO · 印第安纳"),
    "nyiso": ("NYISO · New York City", "NYISO · 纽约市"),
    "ontario_nyiso_proxy": ("Ontario proxy (NYISO border bus)", "安大略参考价（纽约边境节点）"),
    "quebec_isone_hq": ("Québec proxy (ISO-NE HQ interface)", "魁北克参考价（新英格兰 HQ 接口）"),
    "isone": ("ISO-NE · Internal Hub", "新英格兰 · 内部枢纽"),
    "quebec": ("Québec proxy (NYISO HQ bus)", "魁北克参考价（纽约 HQ 节点）"),
    "ontario": ("Ontario (IESO, partial)", "安大略（IESO，数据不全）"),
    "ercot": ("ERCOT · Houston", "德州 ERCOT · 休斯顿"),
    "caiso": ("CAISO · SP15", "加州 CAISO · SP15"),
    "bc": ("BC proxy (WEIM BC Hydro node)", "BC 参考价（西部 EIM BC Hydro 节点）"),
}


def fx_series():
    c = pd.read_csv(os.path.join(MK, "commodities.csv"))
    fx = c[c.series == "USDCAD"].set_index("date")["value"]
    fx.index = pd.to_datetime(fx.index)
    return fx.sort_index()


def hourly_cad(region, fx):
    df = pd.read_csv(os.path.join(MK, f"{region}.csv"))
    df["t"] = pd.to_datetime(df["time_utc"].str.replace("Z", ""), utc=True)
    loc = df["time_local"].str.slice(0, 19)
    df["hour"] = loc.str.slice(11, 13).astype(int)
    df["day"] = pd.to_datetime(loc.str.slice(0, 10))
    if (df["currency"] == "USD").any():
        rate = fx.reindex(pd.date_range(fx.index.min(), df["day"].max())).ffill().bfill()
        df["cad"] = df["price"] * rate.reindex(df["day"]).to_numpy()
    else:
        df["cad"] = df["price"]
    return df.dropna(subset=["cad"])


def main():
    fx = fx_series()
    summ = pd.read_csv(os.path.join(MK, "summary.csv"))
    bd = pd.read_csv(os.path.join(MK, "battery_daily.csv"))
    bd["month"] = bd["day"].str.slice(0, 7)
    qs = np.linspace(0, 100, 101)
    regions = []
    for _, r in summ.iterrows():
        reg = r["region"]
        h = hourly_cad(reg, fx)
        dur = np.percentile(h["cad"], 100 - qs)          # descending: share of hours above
        shape = h.groupby("hour")["cad"].mean().reindex(range(24)).round(2).tolist()
        mon = bd[bd.region == reg].groupby("month")["profit_cad"].sum() / 10.0   # per MW
        en, zh = NAMES.get(reg, (r["label"], r["label"]))
        regions.append(dict(
            id=reg, en=en, zh=zh, country=r["country"],
            kind="proxy" if "proxy" in r["kind"] else ("partial" if "gappy" in r["kind"] else "market"),
            node=r["node"], product=r["product"], currency=r["currency"],
            first=r["first_utc"][:10], last=r["last_utc"][:10], hours=int(r["hours"]),
            mean=round(float(r["mean_cad"]), 2), std=round(float(r["std_cad"]), 2),
            neg=round(float(r["pct_negative_hours"]), 2), p99=round(float(r["p99_cad"]), 1),
            max=round(float(r["max_cad"]), 1), spread=round(float(r["avg_daily_spread_cad"]), 1),
            days=int(r["battery_days_solved"]), value=round(float(r["battery_cad_per_mw_year"])),
            per_day=round(float(r["battery_cad_per_mw_day"]), 2), top10=round(float(r["top10pct_days_share_of_profit"]), 3),
            dur=[round(float(x), 1) for x in dur], shape=shape,
            monthly={k: round(float(v)) for k, v in mon.items()},
        ))

    # fuel vs Alberta power (monthly)
    c = pd.read_csv(os.path.join(MK, "commodities.csv"))
    c["month"] = c["date"].str.slice(0, 7)
    fuel = {}
    for s in ["WTI_spot", "Brent_spot", "HenryHub_spot", "WCS_monthly_AB", "WTI_monthly_AB", "AB_gas_ref_monthly"]:
        m = c[c.series == s].groupby("month")["value"].mean()
        fuel[s] = {k: round(float(v), 2) for k, v in m.items()}
    ab = hourly_cad("alberta", fx)
    ab["month"] = ab["day"].dt.strftime("%Y-%m")
    fuel["AB_pool"] = {k: round(float(v), 2) for k, v in ab.groupby("month")["cad"].mean().items()}
    # daily scatter Alberta pool vs Henry Hub
    hh = c[c.series == "HenryHub_spot"].set_index("date")["value"]
    abd = ab.groupby(ab["day"].dt.strftime("%Y-%m-%d"))["cad"].mean()
    j = pd.concat([abd.rename("ab"), hh.rename("hh")], axis=1, join="inner").dropna()
    x, y = j["hh"].to_numpy(), j["ab"].to_numpy()
    b1, b0 = np.polyfit(x, y, 1)
    r = float(np.corrcoef(x, y)[0, 1])
    corr = pd.read_csv(os.path.join(MK, "correlations.csv")).to_dict("records")
    out = dict(
        regions=regions, q=qs.round(0).tolist(), fuel=fuel,
        scatter=dict(hh=[round(float(v), 3) for v in x], ab=[round(float(v), 1) for v in y],
                     b0=round(float(b0), 2), b1=round(float(b1), 2), r=round(r, 3), n=int(len(x))),
        correlations=corr,
        battery=dict(P=10, E=20, eta=0.92, wear=2),
        built=pd.Timestamp.now().strftime("%Y-%m-%d"),
    )
    with open(OUT, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(f"markets.json: {len(regions)} regions, {os.path.getsize(OUT)/1024:.0f} KB, HH r={r:.3f} n={len(x)}")


if __name__ == "__main__":
    main()
