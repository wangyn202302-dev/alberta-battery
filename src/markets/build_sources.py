"""Write src/markets/sources.json: metadata for every series + the coverage
actually fetched (read from the CSVs in data/markets/).  Run after fetch_markets.py."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
M = ROOT / "data" / "markets"

S = [
    dict(id="alberta", file="data/markets/alberta.csv", name="AESO pool price", region="Alberta, CA",
         unit="CAD/MWh", currency="CAD", frequency="hourly (real-time, settles on 1-min SMP average)",
         source_url="http://ets.aeso.ca/ (project file data/pool_price.csv, see src/fetch_prices.py)",
         licence="AESO public market data; free to use with attribution", key_needed=False,
         status="worked", caveats="Price cap $999.99, floor $0 -> never negative. Repeated DST hour "
                                  "collapsed to one row in the source file."),
    dict(id="ontario", file="data/markets/ontario.csv", name="IESO HOEP -> Day-Ahead Ontario Zonal Price",
         region="Ontario, CA", unit="CAD/MWh", currency="CAD",
         frequency="hourly (HOEP real-time to 2025-04-30; DA OZP afterwards)",
         source_url="https://reports-public.ieso.ca/public/PriceHOEPPredispOR/ and "
                    "https://reports-public.ieso.ca/public/DAHourlyOntarioZonalPrice/",
         licence="IESO public reports; free use with attribution (IESO terms of use)", key_needed=False,
         status="partial",
         caveats="HOEP ended with Market Renewal (MRP) go-live 2025-05-01. The new Ontario Zonal Price "
                 "files are kept on the public site for a rolling ~90 days only, so OZP from May 2025 to "
                 "mid-Sep 2026 is NOT downloadable (historical data request to IESO needed). The fetcher "
                 "caches every daily file, so history accumulates if run regularly (e.g. nightly). "
                 "Retail/most consumers also pay the Global Adjustment, which is not in this price. "
                 "IESO clocks are EST all year."),
    dict(id="ontario_nyiso_proxy", file="data/markets/ontario_nyiso_proxy.csv",
         name="NYISO real-time LBMP at the 'O H' (Ontario Hydro) proxy bus", region="NY side of Ontario border",
         unit="USD/MWh", currency="USD", frequency="hourly", source_url="https://mis.nyiso.com/public/csv/rtlbmp/",
         licence="NYISO public market data", key_needed=False, status="worked (proxy)",
         caveats="US-side price for Ontario<->NY trade, NOT the Ontario price; shown only to give a "
                 "continuous neighbour series through the IESO gap."),
    dict(id="bc", file="data/markets/bc.csv", name="CAISO Western EIM LMP, BC Hydro ELAP (ELAP_BCHA-APND)",
         region="British Columbia, CA (proxy)", unit="USD/MWh", currency="USD",
         frequency="5-min real-time, averaged to hourly",
         source_url="https://oasis.caiso.com/oasisapi/SingleZip?queryname=PRC_INTVL_LMP",
         licence="CAISO OASIS public data; no key; throttled (we pace ~5 s/call)", key_needed=False,
         status="worked (proxy)",
         caveats="BC has no wholesale spot market (BC Hydro is vertically integrated, regulated rates). "
                 "Powerex/BC Hydro participates in the CAISO Western Energy Imbalance Market since 2018; "
                 "the ELAP price is the real-time imbalance price for the BC balancing area — the most "
                 "direct public hourly signal. Only marginal imbalance volumes clear at it. Daily ICE "
                 "Mid-C on-peak index (the main BC export/import hub) is in ice_hubs_daily.csv."),
    dict(id="quebec", file="data/markets/quebec.csv", name="NYISO real-time LBMP at the 'H Q' proxy bus",
         region="Québec, CA (proxy)", unit="USD/MWh", currency="USD", frequency="hourly",
         source_url="https://mis.nyiso.com/public/csv/rtlbmp/", licence="NYISO public market data",
         key_needed=False, status="worked (proxy)",
         caveats="Québec has no wholesale spot market (Hydro-Québec regulated heritage pool). This is the "
                 "price Hydro-Québec exports face at the NY interface; 2026-07-01..07-20 filled from NYISO "
                 "5-min real-time files because the hourly files are missing from the archive."),
    dict(id="quebec_isone_hq", file="data/markets/quebec_isone_hq.csv",
         name="ISO-NE real-time LMP at the HQ Phase II interface (.I.HQ_P1_P2345 5)",
         region="Québec, CA (secondary proxy)", unit="USD/MWh", currency="USD", frequency="hourly",
         source_url="https://www.iso-ne.com/static-transform/csv/histRpts/rt-lmp/",
         licence="ISO-NE public market data (ISO Express terms)", key_needed=False, status="worked (proxy)",
         caveats="Same caveat as the NYISO HQ bus; New England is Hydro-Québec's other big export market."),
    dict(id="ercot", file="data/markets/ercot.csv", name="ERCOT real-time settlement point price, HB_HOUSTON",
         region="Texas, US", unit="USD/MWh", currency="USD", frequency="15-min, averaged to hourly",
         source_url="https://www.ercot.com/misapp/GetReports.do?reportTypeId=13061",
         licence="ERCOT public MIS reports; no key", key_needed=False, status="worked",
         caveats="ERCOT refreshes the current-year file about weekly, so the last few days lag. "
                 "Energy-only market, offer cap $5000/MWh."),
    dict(id="caiso", file="data/markets/caiso.csv", name="CAISO real-time 5-min LMP, TH_SP15_GEN-APND",
         region="California (south), US", unit="USD/MWh", currency="USD",
         frequency="5-min, averaged to hourly",
         source_url="https://oasis.caiso.com/oasisapi/SingleZip?queryname=PRC_INTVL_LMP",
         licence="CAISO OASIS public data; no key; rate-limited", key_needed=False, status="worked",
         caveats="Hourly averaging removes some 5-min volatility, so battery value is a lower bound "
                 "for a 5-min dispatcher."),
    dict(id="nyiso", file="data/markets/nyiso.csv", name="NYISO real-time hourly LBMP, Zone J (N.Y.C.)",
         region="New York City, US", unit="USD/MWh", currency="USD", frequency="hourly",
         source_url="https://mis.nyiso.com/public/csv/rtlbmp/", licence="NYISO public market data",
         key_needed=False, status="worked",
         caveats="2026-07-01..07-20 rebuilt from 5-min real-time files (hourly archive gap)."),
    dict(id="isone", file="data/markets/isone.csv", name="ISO-NE real-time hourly LMP, Internal Hub",
         region="New England, US", unit="USD/MWh", currency="USD", frequency="hourly",
         source_url="https://www.iso-ne.com/static-transform/csv/histRpts/rt-lmp/lmp_rt_final_YYYYMMDD.csv",
         licence="ISO-NE public market data", key_needed=False, status="worked",
         caveats="Daily all-node files (~2.4 MB each, ~1.7 GB for 2 years) are streamed and reduced to "
                 "the hub; ISO-NE's web-services API would need a free ISO Express account."),
    dict(id="miso", file="data/markets/miso.csv", name="MISO real-time ex-post hourly LMP, INDIANA.HUB",
         region="Indiana / MISO, US", unit="USD/MWh", currency="USD", frequency="hourly",
         source_url="https://docs.misoenergy.org/marketreports/YYYYMMDD_rt_lmp_final.csv",
         licence="MISO public market reports", key_needed=False, status="worked",
         caveats="MISO reports use EST all year."),
    dict(id="pjm", file=None, name="PJM Western Hub hourly LMP", region="PJM, US", unit="USD/MWh",
         currency="USD", frequency="hourly", source_url="https://dataminer2.pjm.com/feed/rt_hrl_lmps",
         licence="PJM Data Miner 2 terms", key_needed=True, status="failed (needs free key)",
         caveats="Data Miner 2 API requires a free PJM account subscription key; not used. Daily ICE "
                 "'PJM WH Real Time Peak' bilateral index is available in ice_hubs_daily.csv instead."),
    dict(id="spp", file=None, name="SPP (optional)", region="SPP, US", unit="USD/MWh", currency="USD",
         frequency="5-min", source_url="https://portal.spp.org/", licence="SPP public data",
         key_needed=False, status="not attempted (optional, time)",
         caveats="portal.spp.org file browser publishes RTBM LMP by settlement location without a key; "
                 "add later if wanted."),
    dict(id="ice_hubs_daily", file="data/markets/ice_hubs_daily.csv",
         name="EIA/ICE daily next-day on-peak bilateral power indices",
         region="Mid-C, PJM West, SP15, NP15, Palo Verde, Mass Hub, Indiana Hub", unit="USD/MWh",
         currency="USD", frequency="daily (trading days, on-peak block)",
         source_url="https://www.eia.gov/electricity/wholesale/", licence="EIA public domain (ICE-sourced)",
         key_needed=False, status="worked",
         caveats="Daily on-peak block only (no hourly shape) -> not usable for battery LP; EIA updates "
                 "about every 2 weeks; NP15/Indiana thinly traded."),
    dict(id="commodities", file="data/markets/commodities.csv", name="Oil, gas, FX benchmarks",
         region="North America", unit="see unit column", currency="see currency column",
         frequency="daily (WTI, Brent, Henry Hub, USDCAD); monthly (Alberta WCS, WTI, gas reference)",
         source_url="https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls ; RBRTEd.xls ; "
                    "https://www.eia.gov/dnav/ng/hist_xls/RNGWHHDd.xls ; "
                    "https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json ; "
                    "https://api.economicdata.alberta.ca/data?table=OilPrices / NaturalGasPrices",
         licence="EIA public domain; Bank of Canada terms (free, attribution); Government of Alberta "
                 "Open Government Licence – Alberta", key_needed=False, status="worked / partial",
         caveats="FRED (DCOILWTICO, DCOILBRENTEU, DHHNGSP, DEXCAUS) returned HTTP 403 from this network, "
                 "so the identical EIA source series are used. WCS and AECO are NOT freely available "
                 "daily (proprietary: NGX/CER/Net Energy/Argus); only Alberta-government MONTHLY WCS and "
                 "the monthly Alberta natural-gas reference price (royalty price, AECO-linked, CAD/GJ) are "
                 "used. Alberta series lag ~2 months. EIA daily spot lags ~3-5 days."),
]


def coverage(path: str | None):
    if not path:
        return None
    p = ROOT / path
    if not p.exists():
        return None
    d = pd.read_csv(p)
    col = next(c for c in ("time_utc", "delivery_date", "date") if c in d.columns)
    out = {"first": str(d[col].min()), "last": str(d[col].max()), "rows": int(len(d))}
    if "series" in d.columns:
        out["by_series"] = {s: [str(g["date"].min()), str(g["date"].max()), int(len(g))]
                            for s, g in d.groupby("series")}
    if "hub" in d.columns:
        out["by_hub"] = {s: [str(g["delivery_date"].min()), str(g["delivery_date"].max()), int(len(g))]
                         for s, g in d.groupby("hub")}
    return out


def main():
    for s in S:
        s["coverage_fetched"] = coverage(s["file"])
    doc = {
        "generated_by": "src/markets/build_sources.py",
        "conventions": "Hourly CSVs: time_utc and time_local are hour-BEGINNING; time_local is the market's "
                       "prevailing (DST-aware) wall clock, tz column gives the IANA zone; price in the "
                       "market's own currency per MWh. Sub-hourly data averaged to hourly.",
        "availability_notes": {
            "BC": "No wholesale spot market. Best public proxies: CAISO WEIM BC Hydro ELAP real-time price "
                  "(hourly here) and the ICE Mid-C daily on-peak index (BC's main trading hub).",
            "Quebec": "No wholesale spot market. Proxies: export-interface prices on the buyer side — NYISO "
                      "'H Q' proxy bus and ISO-NE HQ Phase II interface. Hydro-Québec publishes export "
                      "volumes/revenues only in annual/quarterly reports.",
            "Ontario": "HOEP until 2025-04-30; since Market Renewal (2025-05-01) a day-ahead and real-time "
                       "Ontario Zonal Price, but the public report site only keeps ~90 days. Gap must be "
                       "requested from IESO or accumulated by running the fetcher regularly.",
            "PJM": "Needs a free Data Miner 2 API key for hourly LMPs.",
            "WCS/AECO daily": "Not freely available; monthly government series used.",
        },
        "series": S,
    }
    (ROOT / "src" / "markets" / "sources.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False))
    print("wrote src/markets/sources.json")


if __name__ == "__main__":
    main()
