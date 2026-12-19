"""Fetch North American wholesale electricity prices + oil/gas benchmarks.

Usage:  .venv/bin/python src/markets/fetch_markets.py [source ...]
        (no args = all sources; e.g. `... fetch_markets.py ercot commodities`)

Design
------
* One function per source.  Each writes data/markets/<region>.csv with columns
      time_utc, time_local, price, currency, market, node, product, tz
  where time_* is the START of the hour (hour-beginning), time_local is the
  prevailing wall-clock time of the market (DST-aware IANA zone in `tz`),
  price is in the market's own currency per MWh.
* Raw downloads are reduced to tiny per-period extracts cached under
  data/markets/cache/<source>/ .  Completed periods are never re-downloaded,
  so re-running is cheap (idempotent) and the history grows over time — this
  matters for IESO, whose public site keeps only a rolling ~90-day window.
* Every source is wrapped in try/except; one failure never stops the others.
  A machine-readable run log goes to data/markets/fetch_log.json.
* No API keys are used.  Polite pacing (sleep between requests, <=3 threads
  on static file servers, 5 s between CAISO OASIS calls).
"""
from __future__ import annotations

import io
import json
import re
import sys
import time
import traceback
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "markets"
CACHE = OUT / "cache"
START = date(2025, 1, 1)
TODAY = date.today()
SESSION = requests.Session()  # default python-requests UA (EIA's CDN 403s some custom UAs)
LOG: dict = {}


# --------------------------------------------------------------------- helpers
def get(url: str, *, timeout=90, tries=3, pause=2.0, **kw) -> requests.Response:
    last = None
    for k in range(tries):
        try:
            r = SESSION.get(url, timeout=timeout, **kw)
            if r.status_code == 200:
                return r
            last = RuntimeError(f"HTTP {r.status_code} for {url}")
            if r.status_code in (403, 404):
                break
        except requests.RequestException as e:  # network hiccup
            last = e
        time.sleep(pause * (k + 1))
    raise last  # type: ignore[misc]


def cdir(name: str) -> Path:
    p = CACHE / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def finalize(df: pd.DataFrame, tz: str, currency: str, market: str, node: str,
             product: str) -> pd.DataFrame:
    """df has columns time_utc (tz-aware UTC, hour-beginning) and price."""
    df = df.dropna(subset=["price"]).copy()
    df["time_utc"] = pd.to_datetime(df["time_utc"], utc=True).dt.floor("h")
    df = df.groupby("time_utc", as_index=False)["price"].mean()  # sub-hourly -> hourly
    df = df[df["time_utc"] >= pd.Timestamp(START, tz=tz).tz_convert("UTC")]
    df["time_local"] = df["time_utc"].dt.tz_convert(tz).dt.strftime("%Y-%m-%d %H:%M:%S%z")
    df["time_utc"] = df["time_utc"].dt.strftime("%Y-%m-%d %H:%M:%SZ")
    df["price"] = df["price"].round(4)
    df["currency"], df["market"], df["node"], df["product"], df["tz"] = (
        currency, market, node, product, tz)
    return df[["time_utc", "time_local", "price", "currency", "market", "node",
               "product", "tz"]].sort_values("time_utc").reset_index(drop=True)


def write(df: pd.DataFrame, region: str, note: str = "") -> None:
    path = OUT / f"{region}.csv"
    df.to_csv(path, index=False)
    LOG[region] = {"status": "ok" if len(df) else "empty", "rows": int(len(df)),
                   "first": df["time_utc"].min() if len(df) else None,
                   "last": df["time_utc"].max() if len(df) else None, "note": note}
    print(f"  -> {path.relative_to(ROOT)}  rows={len(df)}  "
          f"{LOG[region]['first']} .. {LOG[region]['last']}")


def local_hb_to_utc(dates, hb, tz: str, ambiguous="infer") -> pd.Series:
    """date strings + hour-beginning ints (0..23) in prevailing local time -> UTC."""
    naive = pd.to_datetime(pd.Series(dates).astype(str)) + pd.to_timedelta(np.asarray(hb), unit="h")
    loc = naive.dt.tz_localize(tz, ambiguous=ambiguous, nonexistent="shift_forward")
    return loc.dt.tz_convert("UTC")


def fixed_hb_to_utc(dates, hb, utc_offset_h: int) -> pd.Series:
    """date + hour-beginning in a FIXED standard-time clock (e.g. EST all year)."""
    naive = pd.to_datetime(pd.Series(dates).astype(str)) + pd.to_timedelta(np.asarray(hb), unit="h")
    return (naive - pd.Timedelta(hours=utc_offset_h)).dt.tz_localize("UTC")


def days(start=START, end=None):
    end = end or TODAY
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def is_settled(d: date, lag_days: int = 7) -> bool:
    """Cache extracts only once data are unlikely to be revised."""
    return (TODAY - d).days > lag_days


# --------------------------------------------------------------------- Alberta
def fetch_alberta():
    """AESO pool price, already in the project (data/pool_price.csv, hour-beginning MPT)."""
    d = pd.read_csv(ROOT / "data" / "pool_price.csv", parse_dates=["time"])
    tz = "America/Edmonton"
    # file has 23 h on spring-forward day and one row for the repeated fall hour
    utc = d["time"].dt.tz_localize(tz, ambiguous=True, nonexistent="shift_forward").dt.tz_convert("UTC")
    df = pd.DataFrame({"time_utc": utc, "price": d["price"]})
    write(finalize(df, tz, "CAD", "AESO", "Pool price (system)", "RT hourly"),
          "alberta", "existing project file data/pool_price.csv")


# --------------------------------------------------------------------- Ontario
IESO = "https://reports-public.ieso.ca/public"


def fetch_ontario():
    """HOEP (Jan 1 - Apr 30 2025, market ended at Market Renewal go-live May 1 2025)
    + Day-Ahead Ontario Zonal Price (OZP, from May 2025) — but the IESO public
    site only keeps a rolling ~90 days of daily OZP files, so earlier OZP is not
    obtainable without a historical data request; the cache accumulates from now on.
    IESO reports use EST all year (no DST), hour-ending 1..24."""
    cd = cdir("ieso")
    parts = []
    # --- HOEP 2025 yearly CSV
    f = cd / "hoep_2025.csv"
    if not f.exists():
        r = get(f"{IESO}/PriceHOEPPredispOR/PUB_PriceHOEPPredispOR_2025.csv")
        h = pd.read_csv(io.StringIO(r.text), skiprows=3)
        h[["Date", "Hour", "HOEP"]].to_csv(f, index=False)
    h = pd.read_csv(f)
    parts.append(pd.DataFrame({"time_utc": fixed_hb_to_utc(h["Date"], h["Hour"] - 1, -5),
                               "price": h["HOEP"], "src": "HOEP"}))
    # --- DA OZP daily XML files currently listed
    listing = get(f"{IESO}/DAHourlyOntarioZonalPrice/").text
    names = sorted(set(re.findall(r"PUB_DAHourlyOntarioZonalPrice_(\d{8})\.xml", listing)))
    for ymd in names:
        cf = cd / f"ozp_da_{ymd}.csv"
        if cf.exists():
            continue
        try:
            x = get(f"{IESO}/DAHourlyOntarioZonalPrice/PUB_DAHourlyOntarioZonalPrice_{ymd}.xml").text
        except Exception as e:  # noqa: BLE001
            print("   ozp miss", ymd, e)
            continue
        hrs = re.findall(r"<PricingHour>(\d+)</PricingHour>\s*<ZonalPrice>([-\d.]+)</ZonalPrice>", x)
        pd.DataFrame(hrs, columns=["hour", "price"]).assign(date=ymd).to_csv(cf, index=False)
        time.sleep(0.3)
    oz = [pd.read_csv(p, dtype={"date": str}) for p in sorted(cd.glob("ozp_da_*.csv"))]
    if oz:
        o = pd.concat(oz)
        parts.append(pd.DataFrame({"time_utc": fixed_hb_to_utc(o["date"], o["hour"] - 1, -5),
                                   "price": o["price"].astype(float), "src": "OZP-DA"}))
    df = pd.concat(parts, ignore_index=True)
    out = finalize(df, "America/Toronto", "CAD", "IESO", "HOEP->Ontario Zonal Price",
                   "RT HOEP until 2025-04-30; DA OZP after")
    write(out, "ontario", "HOEP to 2025-04-30 + DA OZP for the rolling ~90-day IESO window; "
                          "GAP 2025-05-01..(first listed OZP day)")


# --------------------------------------------------------------------- ERCOT
def fetch_ercot(node="HB_HOUSTON"):
    """ERCOT report 13061 'Historical RTM Load Zone and Hub Prices' (yearly xlsx, 15-min SPP).
    The current-year file is refreshed about weekly by ERCOT."""
    cd = cdir("ercot")
    docs = get("https://www.ercot.com/misapp/servlets/IceDocListJsonWS?reportTypeId=13061").json()
    docs = [d["Document"] for d in docs["ListDocsByRptTypeRes"]["DocumentList"]]
    frames = []
    for yr in range(START.year, TODAY.year + 1):
        doc = next((d for d in docs if d["FriendlyName"] == f"RTMLZHBSPP_{yr}"), None)
        if doc is None:
            print("   ercot: no file for", yr)
            continue
        cf = cd / f"{node}_{yr}_{doc['DocID']}.csv"   # DocID changes when ERCOT refreshes
        if not cf.exists():
            for old in cd.glob(f"{node}_{yr}_*.csv"):
                old.unlink()
            print(f"   ercot: downloading {doc['ConstructedName']} ({int(doc['ContentSize'])/1e6:.0f} MB)")
            r = get(f"https://www.ercot.com/misdownload/servlets/mirDownload?doclookupId={doc['DocID']}",
                    timeout=300)
            z = zipfile.ZipFile(io.BytesIO(r.content))
            xl = pd.read_excel(z.open(z.namelist()[0]), sheet_name=None)
            sub = []
            for _, s in xl.items():
                s = s[s["Settlement Point"] == node] if "Settlement Point" in s else \
                    s[s["Settlement Point Name"] == node]
                sub.append(s)
            pd.concat(sub).to_csv(cf, index=False)
        frames.append(pd.read_csv(cf))
    e = pd.concat(frames, ignore_index=True)
    price_col = [c for c in e.columns if "Price" in c][0]
    # Delivery Hour = hour ending 1..24 CPT; interval 1..4; repeated hour flag for DST fall-back
    hb = e["Delivery Hour"].astype(int) - 1
    naive = pd.to_datetime(e["Delivery Date"]) + pd.to_timedelta(hb, unit="h") \
        + pd.to_timedelta((e["Delivery Interval"].astype(int) - 1) * 15, unit="min")
    amb = ~(e["Repeated Hour Flag"].astype(str).str.upper() == "Y")  # first occurrence = DST
    utc = naive.dt.tz_localize("America/Chicago", ambiguous=amb.values,
                               nonexistent="shift_forward").dt.tz_convert("UTC")
    df = pd.DataFrame({"time_utc": utc, "price": e[price_col].astype(float)})
    write(finalize(df, "America/Chicago", "USD", "ERCOT", node, "RT SPP (15-min avg to hourly)"),
          "ercot")


# --------------------------------------------------------------------- CAISO (+ BC Hydro WEIM)
OASIS = "https://oasis.caiso.com/oasisapi/SingleZip"
CAISO_NODES = {"TH_SP15_GEN-APND": "caiso", "ELAP_BCHA-APND": "bc"}


def fetch_caiso():
    """CAISO OASIS PRC_INTVL_LMP (real-time 5-min) for SP15 trading hub and the
    BC Hydro / Powerex Western EIM load-aggregation point (ELAP_BCHA) — the only
    public, sub-hourly market price for British Columbia.  7-day chunks,
    5 s between calls (OASIS throttles aggressive clients)."""
    cd = cdir("caiso")
    d = START
    while d <= TODAY:
        e = min(d + timedelta(days=7), TODAY + timedelta(days=1))
        cf = cd / f"rtm_{d:%Y%m%d}_{e:%Y%m%d}.csv"
        complete = is_settled(e - timedelta(days=1), 3)
        if not cf.exists() or not complete:
            url = (f"{OASIS}?queryname=PRC_INTVL_LMP&market_run_id=RTM&version=3&resultformat=6"
                   f"&startdatetime={d:%Y%m%d}T08:00-0000&enddatetime={e:%Y%m%d}T08:00-0000"
                   f"&node={','.join(CAISO_NODES)}")
            try:
                r = get(url, timeout=180, pause=10)
                z = zipfile.ZipFile(io.BytesIO(r.content))
                name = z.namelist()[0]
                if name.endswith(".xml"):  # OASIS returns an XML error message inside the zip
                    raise RuntimeError(z.read(name)[:300])
                x = pd.read_csv(z.open(name))
                x = x[x["LMP_TYPE"] == "LMP"][["INTERVALSTARTTIME_GMT", "NODE", "VALUE"]]
                if complete:
                    x.to_csv(cf, index=False)
                else:
                    x.to_csv(cd / "rtm_latest.csv", index=False)
                print(f"   caiso {d}..{e} rows={len(x)}")
            except Exception as ex:  # noqa: BLE001
                print("   caiso chunk failed", d, ex)
            time.sleep(5.5)
        d = e
    parts = [pd.read_csv(p) for p in sorted(cd.glob("rtm_2*.csv"))]
    if (cd / "rtm_latest.csv").exists():
        parts.append(pd.read_csv(cd / "rtm_latest.csv"))
    x = pd.concat(parts).drop_duplicates(["INTERVALSTARTTIME_GMT", "NODE"])
    for node, region in CAISO_NODES.items():
        s = x[x["NODE"] == node]
        df = pd.DataFrame({"time_utc": pd.to_datetime(s["INTERVALSTARTTIME_GMT"], utc=True),
                           "price": s["VALUE"].astype(float)})
        if region == "caiso":
            write(finalize(df, "America/Los_Angeles", "USD", "CAISO", node,
                           "RT 5-min LMP avg to hourly"), "caiso")
        else:
            write(finalize(df, "America/Vancouver", "USD", "CAISO WEIM (BC Hydro/Powerex BAA)",
                           node, "RT 5-min WEIM LMP avg to hourly"), "bc",
                  "proxy: BC has no wholesale spot market; WEIM imbalance price at BC Hydro ELAP")


# --------------------------------------------------------------------- NYISO (+ Québec proxy)
def fetch_nyiso():
    """NYISO real-time hourly zonal LBMP (monthly zip archives).  Zone J = N.Y.C.;
    'H Q' = Hydro-Québec proxy generator bus (price NYISO pays/charges at the
    HQ interface) -> Québec proxy.  Time stamps are hour-beginning EPT (DST)."""
    cd = cdir("nyiso")
    m = date(START.year, START.month, 1)
    while m <= TODAY:
        cf = cd / f"rtlbmp_{m:%Y%m}.csv"
        nxt = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        done = is_settled(nxt - timedelta(days=1), 2)
        if not cf.exists() or not done:
            try:
                r = get(f"https://mis.nyiso.com/public/csv/rtlbmp/{m:%Y%m%d}rtlbmp_zone_csv.zip")
                z = zipfile.ZipFile(io.BytesIO(r.content))
                got = {n[:8] for n in z.namelist()}
                frames = [pd.read_csv(z.open(n)) for n in sorted(z.namelist())]
                # monthly zips are sometimes incomplete -> fill missing days from daily CSVs
                dd, missing = m, []
                while dd < nxt and dd <= TODAY:
                    if f"{dd:%Y%m%d}" not in got:
                        try:
                            frames.append(pd.read_csv(io.StringIO(get(
                                f"https://mis.nyiso.com/public/csv/rtlbmp/{dd:%Y%m%d}rtlbmp_zone.csv",
                                tries=1).text)))
                            time.sleep(0.3)
                        except Exception:  # noqa: BLE001
                            missing.append(f"{dd:%m/%d/%Y}")
                    dd += timedelta(days=1)
                if missing:  # last resort: 5-min real-time zonal LBMP, averaged to hourly
                    try:
                        z5 = zipfile.ZipFile(io.BytesIO(get(
                            f"https://mis.nyiso.com/public/csv/realtime/{m:%Y%m%d}realtime_zone_csv.zip").content))
                        f5 = pd.concat([pd.read_csv(z5.open(n)) for n in sorted(z5.namelist())])
                        f5 = f5[f5["Time Stamp"].str[:10].isin(missing)].copy()
                        ts = pd.to_datetime(f5["Time Stamp"], format="%m/%d/%Y %H:%M:%S")
                        # 5-min stamps are interval-ending; shift back 5 min then floor to hour
                        f5["Time Stamp"] = (ts - pd.Timedelta(minutes=5)).dt.floor("h").dt.strftime("%m/%d/%Y %H:%M")
                        f5 = f5.groupby(["Time Stamp", "Name"], as_index=False, sort=False).agg(
                            {"PTID": "first", "LBMP ($/MWHr)": "mean"})
                        frames.append(f5)
                        print(f"   nyiso {m:%Y-%m}: filled {len(missing)} days from 5-min realtime")
                    except Exception as ex2:  # noqa: BLE001
                        print("   nyiso days missing", missing, ex2)
                x = pd.concat(frames)
                x = x[x["Name"].isin(["N.Y.C.", "H Q", "O H"])]
                x.iloc[:, :4].to_csv(cf, index=False)
                print(f"   nyiso {m:%Y-%m} rows={len(x)}")
            except Exception as ex:  # noqa: BLE001
                print("   nyiso month failed", m, ex)
            time.sleep(1)
        m = nxt
    x = pd.concat([pd.read_csv(p) for p in sorted(cd.glob("rtlbmp_*.csv"))])
    for zone, region, market, note in [
            ("N.Y.C.", "nyiso", "NYISO", ""),
            ("H Q", "quebec", "NYISO proxy bus 'H Q'",
             "proxy: Québec has no wholesale spot market; NYISO price at the Hydro-Québec interface"),
            ("O H", "ontario_nyiso_proxy", "NYISO proxy bus 'O H'",
             "US-side price at the Ontario interface; NOT the Ontario price, only fills the IESO gap shape")]:
        s = x[x["Name"] == zone].copy()
        s["ts"] = pd.to_datetime(s["Time Stamp"], format="%m/%d/%Y %H:%M")
        utc = s["ts"].dt.tz_localize("America/New_York", ambiguous="infer",
                                     nonexistent="shift_forward").dt.tz_convert("UTC") \
            if s["ts"].is_monotonic_increasing else \
            s["ts"].dt.tz_localize("America/New_York", ambiguous="NaT",
                                   nonexistent="shift_forward").dt.tz_convert("UTC")
        df = pd.DataFrame({"time_utc": utc, "price": s["LBMP ($/MWHr)"].astype(float)}).dropna()
        write(finalize(df, "America/New_York", "USD", market, zone, "RT hourly LBMP"), region, note)


# --------------------------------------------------------------------- ISO-NE
def _isone_day(d: date, cd: Path):
    cf = cd / f"{d:%Y%m%d}.csv"
    if cf.exists():
        return
    for kind in ("final", "prelim"):
        url = f"https://www.iso-ne.com/static-transform/csv/histRpts/rt-lmp/lmp_rt_{kind}_{d:%Y%m%d}.csv"
        try:
            r = get(url, timeout=120, tries=2)
        except Exception:  # noqa: BLE001
            continue
        rows = [ln for ln in r.text.splitlines()
                if ln.startswith('"D"') and (',"4000",' in ln or '.I.HQ_P1_P2345' in ln)]
        x = pd.read_csv(io.StringIO("\n".join(rows)), header=None,
                        names=["D", "date", "he", "loc_id", "loc", "type", "lmp", "e", "c", "l"],
                        dtype={"he": str})
        x["kind"] = kind
        if kind == "final" or not is_settled(d, 10):
            if kind == "final":
                x[["date", "he", "loc", "lmp", "kind"]].to_csv(cf, index=False)
            else:
                x[["date", "he", "loc", "lmp", "kind"]].to_csv(cd / f"prelim_{d:%Y%m%d}.csv", index=False)
        return
    print("   isone missing", d)


def fetch_isone():
    """ISO-NE real-time hourly LMP (daily CSVs, ~2.4 MB each, all nodes; we keep
    only the Internal Hub (.H.INTERNAL_HUB, id 4000) and the Hydro-Québec Phase II
    interface (.I.HQ_P1_P2345 5)).  Hour-ending in EPT, '02X' = repeated DST hour."""
    cd = cdir("isone")
    todo = [d for d in days(end=TODAY - timedelta(days=1)) if not (cd / f"{d:%Y%m%d}.csv").exists()]
    for p in cd.glob("prelim_*.csv"):
        p.unlink()
    print(f"   isone: {len(todo)} days to download")
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda d: _isone_day(d, cd), todo))
    x = pd.concat([pd.read_csv(p, dtype={"he": str}) for p in sorted(cd.glob("*.csv"))])
    x["he_s"] = x["he"].astype(str)
    rep = x["he_s"].str.endswith("X")
    hb = x["he_s"].str.replace("X", "", regex=False).astype(int) - 1
    naive = pd.to_datetime(x["date"], format="%m/%d/%Y") + pd.to_timedelta(hb, unit="h")
    amb = (~rep).values  # repeated 'X' hour is the standard-time occurrence
    x["time_utc"] = naive.dt.tz_localize("America/New_York", ambiguous=amb,
                                         nonexistent="shift_forward").dt.tz_convert("UTC")
    for loc, region, note in [(".H.INTERNAL_HUB", "isone", ""),
                              (".I.HQ_P1_P2345 5", "quebec_isone_hq",
                               "ISO-NE price at the Hydro-Québec Phase II interface (secondary Québec proxy)")]:
        s = x[x["loc"] == loc]
        df = pd.DataFrame({"time_utc": s["time_utc"], "price": s["lmp"].astype(float)})
        write(finalize(df, "America/New_York", "USD", "ISO-NE", loc, "RT hourly LMP"), region, note)


# --------------------------------------------------------------------- MISO
def _miso_day(d: date, cd: Path):
    cf = cd / f"{d:%Y%m%d}.csv"
    if cf.exists():
        return
    for suffix in ("rt_lmp_final", "rt_lmp_prelim"):
        try:
            r = get(f"https://docs.misoenergy.org/marketreports/{d:%Y%m%d}_{suffix}.csv",
                    tries=2, headers={"Accept-Encoding": "gzip"})
        except Exception:  # noqa: BLE001
            continue
        line = next((ln for ln in r.text.splitlines() if ln.startswith("INDIANA.HUB,Hub,LMP")), None)
        if line is None:
            continue
        vals = [float(v) for v in line.split(",")[3:27]]
        out = pd.DataFrame({"date": d.isoformat(), "he": range(1, len(vals) + 1), "lmp": vals})
        if suffix.endswith("final"):
            out.to_csv(cf, index=False)
        else:
            out.to_csv(cd / f"prelim_{d:%Y%m%d}.csv", index=False)
        return
    print("   miso missing", d)


def fetch_miso():
    """MISO real-time ex-post hourly LMP, final market reports (daily CSV, gzip),
    INDIANA.HUB.  MISO reports use EST all year, hour-ending."""
    cd = cdir("miso")
    for p in cd.glob("prelim_*.csv"):
        p.unlink()
    todo = [d for d in days(end=TODAY - timedelta(days=1)) if not (cd / f"{d:%Y%m%d}.csv").exists()]
    print(f"   miso: {len(todo)} days to download")
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda d: _miso_day(d, cd), todo))
    x = pd.concat([pd.read_csv(p) for p in sorted(cd.glob("*.csv"))]).drop_duplicates(["date", "he"])
    df = pd.DataFrame({"time_utc": fixed_hb_to_utc(x["date"], x["he"] - 1, -5), "price": x["lmp"]})
    write(finalize(df, "America/Indiana/Indianapolis", "USD", "MISO", "INDIANA.HUB",
                   "RT ex-post hourly LMP"), "miso")


# --------------------------------------------------------------------- PJM
def fetch_pjm():
    """PJM hourly LMPs are only served through Data Miner 2 (api.pjm.com), which
    requires a (free) subscription key.  Without a key we fall back to EIA's
    daily ICE 'PJM WH Real Time Peak' bilateral index (see ice_hubs_daily.csv)."""
    LOG["pjm"] = {"status": "needs_free_key",
                  "note": "Data Miner 2 requires a free PJM account API key; daily ICE PJM West "
                          "on-peak index available in ice_hubs_daily.csv"}
    print("  pjm: skipped (Data Miner 2 needs a free key) — daily ICE index only")


# --------------------------------------------------------------------- EIA ICE daily hubs (Mid-C etc.)
def fetch_ice_hubs():
    """EIA 'Wholesale Electricity and Natural Gas Market Data' — daily ICE next-day
    on-peak bilateral indices: Mid-C (BC proxy), PJM West, SP15, NP15, Palo Verde,
    Mass Hub, Indiana Hub.  Updated by EIA roughly every two weeks."""
    cd = cdir("eia_ice")
    base = "https://www.eia.gov/electricity/wholesale/xls/"
    frames = []
    for yr in range(START.year, TODAY.year + 1):
        cf = cd / f"ice_electric_{yr}.xlsx"
        final = yr < TODAY.year
        if not cf.exists() or not final:
            url = base + (f"archive/ice_electric-{yr}final.xlsx" if final else f"ice_electric-{yr}.xlsx")
            try:
                cf.write_bytes(get(url).content)
            except Exception as ex:  # noqa: BLE001
                print("   eia ice failed", yr, ex)
                if not cf.exists():
                    continue
        frames.append(pd.read_excel(cf))
    x = pd.concat(frames, ignore_index=True)
    x.columns = [re.sub(r"\s+", " ", c).strip() for c in x.columns]
    out = pd.DataFrame({
        "delivery_date": pd.to_datetime(x["Delivery start date"]).dt.date,
        "trade_date": pd.to_datetime(x["Trade date"]).dt.date,
        "hub": x["Price hub"], "wtd_avg_usd_mwh": pd.to_numeric(x["Wtd avg price $/MWh"], errors="coerce"),
        "high": pd.to_numeric(x["High price $/MWh"], errors="coerce"),
        "low": pd.to_numeric(x["Low price $/MWh"], errors="coerce"),
        "volume_mwh": pd.to_numeric(x["Daily volume MWh"].astype(str).str.replace(",", ""), errors="coerce"),
    }).sort_values(["hub", "delivery_date"])
    out["currency"], out["product"] = "USD", "ICE next-day on-peak (HE7-22 weekdays) bilateral index"
    out.to_csv(OUT / "ice_hubs_daily.csv", index=False)
    LOG["ice_hubs_daily"] = {"status": "ok", "rows": int(len(out)),
                             "first": str(out["delivery_date"].min()),
                             "last": str(out["delivery_date"].max()),
                             "hubs": sorted(out["hub"].unique().tolist())}
    print(f"  -> data/markets/ice_hubs_daily.csv rows={len(out)} "
          f"{out['delivery_date'].min()}..{out['delivery_date'].max()}")


# --------------------------------------------------------------------- commodities + FX
def _eia_xls(code: str, cd: Path, sub: str) -> pd.DataFrame:
    cf = cd / f"{code}.xls"
    if not cf.exists() or (time.time() - cf.stat().st_mtime) > 86400:
        cf.write_bytes(get(f"https://www.eia.gov/dnav/{sub}/hist_xls/{code}.xls").content)
    x = pd.read_excel(cf, sheet_name="Data 1", skiprows=2, engine="xlrd")
    x.columns = ["date", "value"]
    x["date"] = pd.to_datetime(x["date"])
    return x[x["date"] >= pd.Timestamp(START)]


def fetch_commodities():
    """WTI, Brent, Henry Hub daily spot (EIA, no key; same underlying series as FRED
    DCOILWTICO/DCOILBRENTEU/DHHNGSP — FRED returned HTTP 403 from this network),
    USD/CAD daily (Bank of Canada Valet API, no key), and Alberta WCS / WTI /
    natural-gas reference price (monthly, Government of Alberta economic dashboard API)."""
    cd = cdir("commodities")
    rows = []
    specs = [("RWTCd", "pet", "WTI_spot", "USD/bbl", "EIA RWTC (Cushing WTI spot FOB)"),
             ("RBRTEd", "pet", "Brent_spot", "USD/bbl", "EIA RBRTE (Europe Brent spot FOB)"),
             ("RNGWHHDd", "ng", "HenryHub_spot", "USD/MMBtu", "EIA RNGWHHD (Henry Hub spot)")]
    for code, sub, name, unit, src in specs:
        try:
            x = _eia_xls(code, cd, sub)
            rows.append(pd.DataFrame({"date": x["date"].dt.date, "series": name, "value": x["value"],
                                      "unit": unit, "currency": "USD", "frequency": "daily",
                                      "source": src}))
        except Exception as ex:  # noqa: BLE001
            print("   eia failed", code, ex)
    try:
        t = get(f"https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?start_date={START}").json()
        fx = pd.DataFrame([{"date": o["d"], "value": float(o["FXUSDCAD"]["v"])} for o in t["observations"]])
        rows.append(fx.assign(series="USDCAD", unit="CAD per USD", currency="CAD", frequency="daily",
                              source="Bank of Canada Valet FXUSDCAD"))
    except Exception as ex:  # noqa: BLE001
        print("   boc failed", ex)
    try:
        oil = get("https://api.economicdata.alberta.ca/data?table=OilPrices&Type=WCS;WTI").json()
        gas = get("https://api.economicdata.alberta.ca/data?table=NaturalGasPrices&Type=NatGas").json()
        for rec in oil + gas:
            if rec["Date"] < f"{START}" or rec.get("Value") is None:
                continue
            typ = rec.get("Type ", rec.get("Type")).strip()
            name = {"WCS": "WCS_monthly_AB", "WTI": "WTI_monthly_AB", "NatGas": "AB_gas_ref_monthly"}[typ]
            rows.append(pd.DataFrame([{
                "date": rec["Date"][:10], "series": name, "value": rec["Value"], "unit": rec["Unit"],
                "currency": "CAD" if "CDN" in rec["Unit"] else "USD", "frequency": "monthly",
                "source": "Government of Alberta Economic Dashboard API"}]))
    except Exception as ex:  # noqa: BLE001
        print("   alberta dashboard failed", ex)
    out = pd.concat(rows, ignore_index=True)
    out["date"] = pd.to_datetime(out["date"]).dt.date
    out = out.dropna(subset=["value"]).sort_values(["series", "date"])
    out.to_csv(OUT / "commodities.csv", index=False)
    LOG["commodities"] = {"status": "ok", "rows": int(len(out)), "series": {
        s: [str(g["date"].min()), str(g["date"].max()), int(len(g))] for s, g in out.groupby("series")}}
    print("  -> data/markets/commodities.csv", LOG["commodities"]["series"])


# --------------------------------------------------------------------- main
SOURCES = {"alberta": fetch_alberta, "commodities": fetch_commodities, "ice": fetch_ice_hubs,
           "ontario": fetch_ontario, "ercot": fetch_ercot, "nyiso": fetch_nyiso,
           "miso": fetch_miso, "isone": fetch_isone, "caiso": fetch_caiso, "pjm": fetch_pjm}


def main(argv):
    OUT.mkdir(parents=True, exist_ok=True)
    logf = OUT / "fetch_log.json"
    if logf.exists():
        LOG.update(json.loads(logf.read_text()))
    for name in (argv or list(SOURCES)):
        print(f"[{datetime.now():%H:%M:%S}] {name}")
        try:
            SOURCES[name]()
        except Exception as ex:  # noqa: BLE001
            traceback.print_exc()
            LOG[name] = {"status": "failed", "error": repr(ex)[:400],
                         "when": datetime.now().isoformat(timespec="seconds")}
        logf.write_text(json.dumps(LOG, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[1:])
