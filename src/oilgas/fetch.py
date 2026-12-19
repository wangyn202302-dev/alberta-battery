"""Alberta oil & gas data: fetch and store.

Daily (global benchmarks, from the U.S. EIA open-data API):
    WTI   Cushing spot, US$/bbl         series RWTC
    HH    Henry Hub spot, US$/MMBtu     series RNGWHHD
Daily FX (Bank of Canada Valet):        FXUSDCAD  (CAD per USD)
Monthly (Alberta Economic Dashboard, Government of Alberta):
    WCS, WTI monthly average, US$/bbl
    Alberta natural gas price, C$/GJ

    .venv/bin/python src/oilgas/fetch.py          # refresh everything (full history each time; small)

EIA key: EIA_API_KEY in the environment, else the first line of secrets/eia_api_key.txt
(gitignored), else the public DEMO_KEY (shared and often exhausted). If EIA fails, the old
daily.csv is kept and the monthly part still runs.
Files: data/oilgas/{daily.csv, monthly.csv}
"""
import json
import os
import sys
import time
import urllib.request
from urllib.parse import quote

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "data", "oilgas")
UA = {"User-Agent": "chinookforecast/1.0 (+https://chinookforecast.github.io)"}
EIA = "https://api.eia.gov/v2"
EIA_SERIES = {"wti": ("petroleum/pri/spt", "RWTC"), "hh": ("natural-gas/pri/fut", "RNGWHHD")}
AB_API = "https://api.economicdata.alberta.ca/data?table={table}&Type={typ}"


def get_json(url, tries=3):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r)
        except Exception as e:                       # noqa: BLE001 — retry any network error
            if k == tries - 1:
                raise
            print(f"  retry {url[:60]}…: {e}")
            time.sleep(5 * (k + 1))


def eia_key():
    if os.environ.get("EIA_API_KEY"):
        return os.environ["EIA_API_KEY"].strip()
    f = os.path.join(ROOT, "secrets", "eia_api_key.txt")
    if os.path.exists(f):
        with open(f) as fh:
            k = fh.readline().strip()
            if k:
                return k
    return "DEMO_KEY"


def eia_daily(route, series):
    key = eia_key()
    rows, offset = [], 0
    while True:
        q = (f"frequency=daily&{quote('data[0]')}=value&{quote('facets[series][]')}={series}"
             f"&{quote('sort[0][column]')}=period&{quote('sort[0][direction]')}=asc"
             f"&offset={offset}&length=5000&api_key={key}")
        d = get_json(f"{EIA}/{route}/data/?{q}")["response"]
        rows += d["data"]
        offset += len(d["data"])
        time.sleep(1)
        if not d["data"] or offset >= int(d["total"]):
            break
    s = pd.Series({r["period"]: float(r["value"]) for r in rows if r["value"] not in (None, "")}, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def boc_fx():
    d = get_json("https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?start_date=2017-01-01")
    s = pd.Series({o["d"]: float(o["FXUSDCAD"]["v"]) for o in d["observations"] if o.get("FXUSDCAD")}, dtype=float)
    s.index = pd.to_datetime(s.index)
    # Before 2017 the Valet series is the old noon rate; fetch it so the history is long enough.
    old = get_json("https://www.bankofcanada.ca/valet/observations/IEXE0101/json?end_date=2017-04-28")
    s0 = pd.Series({o["d"]: float(o["IEXE0101"]["v"]) for o in old["observations"] if o.get("IEXE0101")}, dtype=float)
    s0.index = pd.to_datetime(s0.index)
    return pd.concat([s0[s0.index < s.index.min()], s]).sort_index()


def alberta_monthly():
    out = {}
    for table, typ, cols in (("OilPrices", "WCS;WTI", {"WCS": "wcs", "WTI": "wti_m"}),
                             ("NaturalGasPrices", "NatGas", {"NatGas": "ab_gas"})):
        for r in get_json(AB_API.format(table=table, typ=typ)):
            t = (r.get("Type ") or r.get("Type") or "").strip()
            if t in cols and r["Value"] is not None:
                out.setdefault(cols[t], {})[r["Date"][:7]] = float(r["Value"])
    df = pd.DataFrame(out).sort_index()
    df.index.name = "month"
    return df


def main():
    os.makedirs(OUT, exist_ok=True)
    t0 = time.time()
    fx = boc_fx()
    fdaily = os.path.join(OUT, "daily.csv")
    try:
        daily = pd.DataFrame({k: eia_daily(*v) for k, v in EIA_SERIES.items()})
        daily["usdcad"] = fx.reindex(daily.index.union(fx.index)).ffill().reindex(daily.index)
        daily.index.name = "date"
        daily.to_csv(fdaily, float_format="%.4f")
    except Exception as e:                           # noqa: BLE001
        print(f"oilgas: EIA fetch failed ({e}); keeping the previous daily.csv")
        if not os.path.exists(fdaily):
            daily = pd.DataFrame(columns=["wti", "hh", "usdcad"], index=pd.DatetimeIndex([], name="date"))
        else:
            daily = pd.read_csv(fdaily, index_col="date", parse_dates=True)
    monthly = alberta_monthly()
    m_fx = fx.groupby(fx.index.strftime("%Y-%m")).mean()
    m_hh = daily["hh"].groupby(daily.index.strftime("%Y-%m")).mean()
    monthly["usdcad"] = m_fx.reindex(monthly.index)
    monthly["hh_m"] = m_hh.reindex(monthly.index)
    monthly.to_csv(os.path.join(OUT, "monthly.csv"), float_format="%.4f")
    last = {c: (str(daily[c].dropna().index.max().date()) if daily[c].notna().any() else None) for c in ("wti", "hh", "usdcad")}
    lm = {c: monthly[c].dropna().index.max() for c in ("wcs", "ab_gas")}
    print(f"oilgas: daily {len(daily)} rows, last {last}; monthly {len(monthly)} rows, last {lm}; {time.time() - t0:.0f}s")


if __name__ == "__main__":
    sys.exit(main())
